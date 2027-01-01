"""Serialize Spindle jobs across VMs using R2's atomic create-if-absent."""

import os
import subprocess
import sys
import time

from botocore.exceptions import ClientError

from allabiografer.store import BucketStore


def main(group: str, *command: str) -> int:
    store = BucketStore.from_environment()
    lock = {"Bucket": store.bucket, "Key": f"ci/{group}.lock"}
    owner = os.environ["TANGLED_PIPELINE_ID"].encode()
    while True:
        try:
            store.client.put_object(**lock, Body=owner, IfNoneMatch="*")
            break
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            print(f"Waiting for {lock['Key']}", flush=True)
            time.sleep(30)
    try:
        head = subprocess.check_output(
            ["git", "ls-remote", "--exit-code", os.environ["TANGLED_REPO_URL"], "refs/heads/master"], text=True
        )
        if head.split()[0] != os.environ["TANGLED_SHA"]:
            sys.exit("Master advanced; refusing to run a stale job")
        return subprocess.call(command)
    finally:
        store.client.delete_object(**lock)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
