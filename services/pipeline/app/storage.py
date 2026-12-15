"""Delta tables and small JSON objects share the same local/S3 lake root."""
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import pyarrow as pa
import pyarrow.fs as fs
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError


class Lake:
    def __init__(self, uri=None):
        self.uri = (uri or os.getenv("LAKE_URI", "s3://lake")).rstrip("/")
        self.options = {}
        if self.uri.startswith("s3://"):
            endpoint = os.getenv("AWS_ENDPOINT_URL", "http://minio:9000")
            access = os.getenv("AWS_ACCESS_KEY_ID", "day28_minio")
            secret = os.environ["AWS_SECRET_ACCESS_KEY"]
            self.options = {"AWS_ENDPOINT_URL": endpoint, "AWS_ACCESS_KEY_ID": access,
                            "AWS_SECRET_ACCESS_KEY": secret, "AWS_REGION": "us-east-1",
                            "AWS_ALLOW_HTTP": "true", "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
                            "AWS_VIRTUAL_HOSTED_STYLE_REQUEST": "false"}
            address = urlsplit(endpoint)
            self.fs = fs.S3FileSystem(access_key=access, secret_key=secret,
                                     endpoint_override=address.netloc, scheme=address.scheme,
                                     region="us-east-1", force_virtual_addressing=False)
            self.root = self.uri[5:]
        else:
            self.uri = str(Path(self.uri).resolve())
            self.root = self.uri
            self.fs = fs.LocalFileSystem()
            Path(self.root).mkdir(parents=True, exist_ok=True)

    def table(self, name, version=None):
        try:
            return DeltaTable(f"{self.uri}/{name}", version=version, storage_options=self.options)
        except TableNotFoundError:
            return None

    def version(self, name):
        table = self.table(name)
        return None if table is None else table.version()

    def read(self, name, version=None):
        table = self.table(name, version)
        if table is None:
            raise RuntimeError(f"Missing Delta table: {name}")
        # DataFusion scan avoids the deprecated PyArrow reader engine.
        return pa.RecordBatchReader.from_stream(table.scan()).read_all()

    def write(self, name, data, append=False):
        if not append and self.version(name) is not None:
            old = self.read(name)
            # Tables are small in this lab. Compare values, independent of file/row order.
            key = lambda row: json.dumps(row, sort_keys=True, default=str)
            if sorted(old.to_pylist(), key=key) == sorted(data.to_pylist(), key=key):
                return False
        write_deltalake(f"{self.uri}/{name}", data, mode="append" if append else "overwrite",
                       storage_options=self.options)
        return True

    def get(self, name):
        path = f"{self.root}/{name}"
        if self.fs.get_file_info(path).type == fs.FileType.NotFound:
            return None
        with self.fs.open_input_file(path) as stream:
            return json.loads(stream.read())

    def put(self, name, value):
        path = f"{self.root}/{name}"
        data = json.dumps(value, ensure_ascii=False, default=str).encode()
        if isinstance(self.fs, fs.LocalFileSystem):
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
            temporary.write_bytes(data)
            temporary.replace(target)
        else:
            # An S3 PUT is atomic for readers; no local checkpoint is involved.
            with self.fs.open_output_stream(path) as stream:
                stream.write(data)

    def children(self, prefix):
        path = f"{self.root}/{prefix}"
        return self.fs.get_file_info(fs.FileSelector(path, recursive=False, allow_not_found=True))

    def lineage(self, limit):
        events = []
        for day in sorted(self.children("lineage"), key=lambda item: item.path, reverse=True):
            if day.type != fs.FileType.Directory:
                continue
            relative = day.path[len(self.root) + 1:]
            # Inverted timestamps make the first object the newest within each day.
            for item in sorted(self.children(relative), key=lambda item: item.path):
                if item.path.endswith(".json"):
                    events.append(self.get(item.path[len(self.root) + 1:]))
                    if len(events) == limit:
                        return events
        return events


def arrow(rows, fields):
    return pa.Table.from_pylist(rows, schema=pa.schema(fields))
