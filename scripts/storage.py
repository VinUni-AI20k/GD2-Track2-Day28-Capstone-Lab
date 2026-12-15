"""Sign S3 bucket operations with SigV4, without requiring a host AWS CLI."""
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from urllib.request import Request, urlopen
from xml.etree import ElementTree

HOST = "127.0.0.1:28103"
BUCKETS = {"lake", "artifacts", "langfuse"}


def request(password, method, path):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    date = stamp[:8]
    scope = f"{date}/us-east-1/s3/aws4_request"
    digest = sha256(b"").hexdigest()
    names = "host;x-amz-content-sha256;x-amz-date"
    headers = {"host": HOST, "x-amz-content-sha256": digest, "x-amz-date": stamp}
    canonical = "\n".join([method, path, "", "".join(f"{k}:{v}\n" for k, v in headers.items()), names, digest])
    message = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{sha256(canonical.encode()).hexdigest()}"
    key = ("AWS4" + password).encode()
    for item in scope.split("/"):
        key = hmac.digest(key, item.encode(), "sha256")
    signature = hmac.digest(key, message.encode(), "sha256").hex()
    headers["Authorization"] = (f"AWS4-HMAC-SHA256 Credential=day28admin/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    req = Request(f"http://{HOST}{path}", headers=headers, method=method)
    with urlopen(req, timeout=15) as res:
        return res.read()


def buckets(password, create=False):
    xml = ElementTree.fromstring(request(password, "GET", "/"))
    found = {entry.text for entry in xml.findall(".//{*}Bucket/{*}Name")}
    if create and BUCKETS - found:
        for name in sorted(BUCKETS - found):
            request(password, "PUT", f"/{name}")
        return buckets(password)
    if not BUCKETS <= found:
        raise RuntimeError("Missing S3 buckets")
    return sorted(found)
