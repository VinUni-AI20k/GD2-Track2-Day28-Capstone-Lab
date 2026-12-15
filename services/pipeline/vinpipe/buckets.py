import os
import sys
import time

from pyarrow import fs as pafs

BUCKETS = ["lake", "artifacts", "langfuse"]


def main():
    s3 = pafs.S3FileSystem(
        access_key=os.environ["MINIO_ROOT_USER"],
        secret_key=os.environ["MINIO_ROOT_PASSWORD"],
        endpoint_override=os.environ.get("MINIO_ENDPOINT", "minio:9000"),
        scheme="http",
        region="us-east-1",
        allow_bucket_creation=True,
    )
    for attempt in range(30):
        try:
            existing = {i.path for i in s3.get_file_info(pafs.FileSelector("/"))}
            break
        except OSError as exc:
            print(f"chờ S3 ({attempt}): {exc}", file=sys.stderr)
            time.sleep(2)
    else:
        return 1
    for bucket in BUCKETS:
        if bucket in existing:
            print(f"bucket {bucket}: đã có")
        else:
            s3.create_dir(bucket)
            print(f"bucket {bucket}: tạo mới")
    return 0


if __name__ == "__main__":
    sys.exit(main())
