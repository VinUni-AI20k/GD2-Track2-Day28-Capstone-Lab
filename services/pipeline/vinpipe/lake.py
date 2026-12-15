import json
import os
from functools import lru_cache

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from pyarrow import fs as pafs

BUCKET = os.environ.get("LAKE_BUCKET", "lake")
ENDPOINT = os.environ.get("MINIO_ENDPOINT", "minio:9000")


def storage_options():
    return {
        "AWS_ENDPOINT_URL": f"http://{ENDPOINT}",
        "AWS_ACCESS_KEY_ID": os.environ["MINIO_ROOT_USER"],
        "AWS_SECRET_ACCESS_KEY": os.environ["MINIO_ROOT_PASSWORD"],
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
    }


def uri(path):
    return f"s3://{BUCKET}/{path}"


def exists(path):
    return DeltaTable.is_deltatable(uri(path), storage_options=storage_options())


def table(path, version=None):
    return DeltaTable(uri(path), version=version, storage_options=storage_options())


def version(path):
    return table(path).version() if exists(path) else None


def read(path, version=None, schema=None):
    if not exists(path):
        return schema.empty_table() if schema is not None else None
    return table(path, version).to_pyarrow_table()


def write(path, data: pa.Table, mode):
    write_deltalake(uri(path), data, mode=mode, schema_mode="overwrite" if mode == "overwrite" else None,
                    storage_options=storage_options())
    return table(path).version()


@lru_cache(maxsize=1)
def s3():
    return pafs.S3FileSystem(
        access_key=os.environ["MINIO_ROOT_USER"],
        secret_key=os.environ["MINIO_ROOT_PASSWORD"],
        endpoint_override=ENDPOINT,
        scheme="http",
        region="us-east-1",
    )


def put_json(path, obj):
    with s3().open_output_stream(f"{BUCKET}/{path}") as out:
        out.write(json.dumps(obj, ensure_ascii=False, indent=2, default=str).encode())


def get_json(path):
    try:
        with s3().open_input_stream(f"{BUCKET}/{path}") as inp:
            return json.loads(inp.read().decode())
    except FileNotFoundError:
        return None
    except OSError as exc:
        if "NoSuchKey" in str(exc) or "not found" in str(exc).lower():
            return None
        raise


def list_files(prefix):
    selector = pafs.FileSelector(f"{BUCKET}/{prefix}", recursive=True, allow_not_found=True)
    return sorted(i.path[len(BUCKET) + 1:] for i in s3().get_file_info(selector) if i.type == pafs.FileType.File)
