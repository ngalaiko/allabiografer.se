"""Gate production on checks and serialize writers across Spindle microVMs."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from botocore.exceptions import ClientError

from allabiografer.store import BucketStore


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
def exclusive(store, group):
    key = f"ci/{group}.lock"
    owner = os.environ["TANGLED_PIPELINE_ID"].encode()
    while True:
        condition = {"IfNoneMatch": "*"}
        if existing := lookup(store, key):
            existing["Body"].close()
            # Hosted jobs terminate after 15 minutes, even if they cannot run finally.
            if datetime.now(UTC) - existing["LastModified"] < timedelta(minutes=16):
                time.sleep(15)
                continue
            condition = {"IfMatch": existing["ETag"]}
        try:
            lock = store.client.put_object(Bucket=store.bucket, Key=key, Body=owner, **condition)
            break
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
    try:
        yield
    finally:
        store.client.delete_object(Bucket=store.bucket, Key=key, IfMatch=lock["ETag"])


def main(job):
    store = BucketStore.from_environment()
    sha = os.environ["TANGLED_SHA"]
    current_master(sha)
    marker = "ci/checked-master"
    if job == "checked":
        store.client.put_object(Bucket=store.bucket, Key=marker, Body=sha.encode())
        return
    while True:
        check = lookup(store, marker)
        if check and check["Body"].read() == sha.encode():
            break
        if os.environ["TANGLED_PIPELINE_KIND"] != "push":
            sys.exit("Master has not passed CI")
        time.sleep(10)
    with exclusive(store, "newsletter" if job == "newsletter" else "production"):
        current_master(sha)
        subprocess.run(["bash", "scripts/ci/production.sh", job], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
