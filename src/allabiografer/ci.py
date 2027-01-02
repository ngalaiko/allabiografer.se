"""Gate production on checks and serialize writers across Spindle and GitHub Actions."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

from allabiografer.graph import Graph
from allabiografer.store import BucketStore

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def current_master(sha):
    head = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", os.environ["TANGLED_REPO_URL"], "refs/heads/master"], text=True
    )
    if head.split()[0] != sha:
        sys.exit("Master advanced; refusing to run a stale job")


def lookup(store, key):
    try:
        return store.client.get_object(Bucket=store.bucket, Key=key)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        return None


@contextmanager
def exclusive(store, job):
    group = "newsletter" if job == "newsletter" else "production"
    key = f"ci/{group}.lock"
    owner = os.environ["TANGLED_PIPELINE_ID"].encode()
    while True:
        condition = {"IfNoneMatch": "*"}
        if existing := lookup(store, key):
            existing["Body"].close()
            # Allow the lock holder's runner timeout plus one minute for termination.
            timeout = 60 if existing.get("Metadata", {}).get("job") == "prune" else 15
            if datetime.now(UTC) - existing["LastModified"] < timedelta(minutes=timeout + 1):
                time.sleep(15)
                continue
            condition = {"IfMatch": existing["ETag"]}
        try:
            lock = store.client.put_object(Bucket=store.bucket, Key=key, Body=owner, Metadata={"job": job}, **condition)
            break
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
    try:
        yield
    finally:
        store.client.delete_object(Bucket=store.bucket, Key=key, IfMatch=lock["ETag"])


def release_id(store, sha, now):
    """The newest attempt must have published a programme for the current update window."""
    local = now.astimezone(STOCKHOLM)
    due = local.replace(hour=0, minute=13, second=0, microsecond=0)
    if local < due:
        due -= timedelta(days=1)
    records = Graph(store=store).records("UpdateAction")
    latest = max((action for _, action in records), key=lambda action: action["startTime"], default=None)
    if not latest or datetime.fromisoformat(latest["startTime"]) < due:
        sys.exit("Daily programme update has not started; refusing to deploy stale listings")
    if latest.get("actionStatus") != "https://schema.org/CompletedActionStatus" or "@id" not in latest.get(
        "result", {}
    ):
        sys.exit("Latest update did not finish with a programme; refusing to deploy")
    return f"{sha}:{latest['endTime']}:{latest['result']['@id']}".encode()


def main(job):
    store = BucketStore.from_environment()
    sha = os.environ["TANGLED_SHA"]
    current_master(sha)
    marker = "ci/checked-master"
    if job == "checked":
        store.client.put_object(Bucket=store.bucket, Key=marker, Body=sha.encode())
        return
    check = lookup(store, marker)
    if not check or check["Body"].read() != sha.encode():
        sys.exit("Master has not passed CI")
    with exclusive(store, job):
        current_master(sha)
        if job == "deploy":
            release = release_id(store, sha, datetime.now(UTC))
            if os.environ["TANGLED_PIPELINE_KIND"] == "schedule":
                deployed = lookup(store, "ci/deployed")
                if deployed and deployed["Body"].read() == release:
                    print("This programme and revision are already live")
                    return
        subprocess.run(["bash", "scripts/ci/production.sh", job], check=True)
        if job == "deploy":
            store.client.put_object(Bucket=store.bucket, Key="ci/deployed", Body=release)


if __name__ == "__main__":
    main(sys.argv[1])
