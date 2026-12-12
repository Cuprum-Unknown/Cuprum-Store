"""Validate an index and enforce immutability relative to its base."""
import argparse
import datetime
import json
import hashlib
import tempfile
import urllib.request
from urllib.parse import urlsplit
import re
from pathlib import Path
import entry


def load(path):
    raw = path.read_bytes()
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("index exceeds 2 MiB")
    doc = json.loads(raw)
    if set(doc) != {"schema_version", "releases"} or type(doc["schema_version"]) is not int or doc["schema_version"] != 1 or not isinstance(doc["releases"], list):
        raise ValueError("invalid index")
    result = {}
    for release in doc["releases"]:
        key = validate_release(release)
        if key in result:
            raise ValueError(f"duplicate release {key}")
        result[key] = release
    return result


def validate_release(release):
    if not isinstance(release, dict) or set(release) != {"package", "publication"}:
        raise ValueError("invalid release")
    package = entry.package_metadata({"package": release["package"]})
    pub = release["publication"]
    if not isinstance(pub, dict) or not {"artifact", "sha256", "published_at"} <= pub.keys() <= {"artifact", "sha256", "published_at", "revoked_at"}:
        raise ValueError("invalid publication")
    url = entry.https(pub["artifact"])
    if url.hostname != "github.com" or not re.fullmatch(r"/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+/releases/download/[^/]+/[^/]+\.[zZ][iI][pP]", url.path):
        raise ValueError("invalid artifact")
    if not entry.matches(pub["sha256"], r"[0-9a-f]{64}"):
        raise ValueError("invalid hash")
    published = timestamp(pub["published_at"])
    if "revoked_at" in pub and timestamp(pub["revoked_at"]) < published:
        raise ValueError("invalid revocation")
    return package["id"], package["version"]


def timestamp(value):
    if not entry.matches(value, r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})"):
        raise ValueError("invalid timestamp")
    return datetime.datetime.fromisoformat(value)


def check_base(base, current):
    for key, old in base.items():
        new = current.get(key)
        if new == old:
            continue
        if new is None or "revoked_at" in old["publication"] or "revoked_at" not in new["publication"]:
            raise ValueError(f"immutable release changed: {key}")
        stripped = {**new, "publication": {k: v for k, v in new["publication"].items() if k != "revoked_at"}}
        if stripped != old:
            raise ValueError(f"immutable release changed: {key}")


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != "https" or url.hostname != "release-assets.githubusercontent.com"
                or url.username is not None or url.password is not None or url.port is not None):
            raise ValueError("unsafe artifact redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_artifacts(base, current, *, include_new_revoked=False):
    opener = urllib.request.build_opener(ReleaseRedirect())
    for key, release in current.items():
        if key in base or (not include_new_revoked and "revoked_at" in release["publication"]):
            continue
        publication = release["publication"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artifact.zip"
            digest = hashlib.sha256()
            total = 0
            with opener.open(publication["artifact"], timeout=30) as response, path.open("wb") as target:
                while chunk := response.read(65536):
                    total += len(chunk)
                    if total > entry.BYTE_LIMIT:
                        raise ValueError("artifact exceeds 1 GiB")
                    digest.update(chunk)
                    target.write(chunk)
            if digest.hexdigest() != publication["sha256"]:
                raise ValueError(f"artifact hash mismatch: {key}")
            entry.inspect_zip(path, release["package"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--verify-new-artifacts", action="store_true")
    args = parser.parse_args()
    current = load(args.index)
    if args.base:
        base = load(args.base)
        check_base(base, current)
        if args.verify_new_artifacts:
            check_artifacts(base, current)
    elif args.verify_new_artifacts:
        parser.error("--verify-new-artifacts requires --base")
