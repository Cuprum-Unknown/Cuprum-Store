"""Read and validate immutable CUR release and revocation source records."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import stat
import subprocess

import check_index
import entry

LIMIT = 2 * 1024 * 1024
V1 = Path("cur/index.json")
SOURCE = Path("cur/packages")


@dataclass
class Records:
    releases: dict
    markers: dict
    blobs: dict


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def unique_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON field {key!r}")
        value[key] = item
    return value


def read_file(path):
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o111:
        raise ValueError(f"not a regular non-executable source file: {path}")
    with path.open("rb") as file:
        data = file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError(f"source file exceeds 2 MiB: {path}")
    return data


def directory(path):
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"not a real directory: {path}")
    return path


def blob(data):
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data, usedforsecurity=False).hexdigest()


def marker_path(ident, version):
    return entry.record_path(ident, version).with_suffix(".revoked.json")


def decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)


def migrated_v1(raw):
    doc = decode(raw)
    if (not isinstance(doc, dict) or set(doc) != {"schema_version", "releases"}
            or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
            or not isinstance(doc["releases"], list)):
        raise ValueError("invalid v1 index")
    releases, markers = {}, {}
    for release in doc["releases"]:
        key = check_index.validate_release(release)
        if key in releases:
            raise ValueError(f"duplicate v1 release: {key}")
        publication = release["publication"]
        if "revoked_at" in publication:
            markers[key] = publication.pop("revoked_at")
        releases[key] = release
    return releases, markers


def walk(root):
    try:
        packages = directory(root / SOURCE)
    except FileNotFoundError:
        return
    for namespace in sorted(packages.iterdir()):
        if not entry.matches(namespace.name, entry.PART):
            raise ValueError(f"invalid CUR namespace path: {namespace}")
        for package in sorted(directory(namespace).iterdir()):
            if not entry.matches(package.name, entry.PART):
                raise ValueError(f"invalid CUR package path: {package}")
            yield from sorted(directory(package).iterdir())


def read_record(root, path, records):
    relative = path.relative_to(root)
    filename = path.name
    if filename.endswith(".revoked.json"):
        is_marker, version = True, filename.removesuffix(".revoked.json")
    elif filename.endswith(".json"):
        is_marker, version = False, filename.removesuffix(".json")
    else:
        raise ValueError(f"invalid CUR source path: {relative}")
    if not entry.version(version):
        raise ValueError(f"invalid version in CUR source path: {relative}")
    ident = f"cur:{path.parent.parent.name}/{path.parent.name}"
    key = ident, version
    raw = read_file(path)
    try:
        value = decode(raw)
        if is_marker:
            if not isinstance(value, dict) or set(value) != {"revoked_at"}:
                raise ValueError("revocation marker must contain only revoked_at")
            check_index.timestamp(value["revoked_at"])
            records.markers[key] = value["revoked_at"]
        else:
            if check_index.validate_release(value) != key:
                raise ValueError("release ID or version does not match source path")
            if "revoked_at" in value["publication"]:
                raise ValueError("revoked_at belongs in a separate marker")
            records.releases[key] = value
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{relative}: {error}") from error
    records.blobs[relative.as_posix()] = blob(raw)


def read_sources(root):
    directory(root / "cur")
    records = Records({}, {}, {})
    for path in walk(root):
        read_record(root, path, records)
    for key, revoked in records.markers.items():
        if key not in records.releases:
            raise ValueError(f"revocation has no release: {key}")
        published = records.releases[key]["publication"]["published_at"]
        if check_index.timestamp(revoked) < check_index.timestamp(published):
            raise ValueError(f"revocation predates publication: {key}")
    return records


def assert_migration(legacy, records, *, exact=False):
    releases, markers = migrated_v1(legacy)
    for key, release in releases.items():
        if records.releases.get(key) != release:
            raise ValueError(f"v1 release not migrated exactly: {key}")
    for key, revoked in markers.items():
        if records.markers.get(key) != revoked:
            raise ValueError(f"v1 revocation not migrated exactly: {key}")
    if exact and (records.releases.keys() != releases.keys() or records.markers.keys() != markers.keys()):
        raise ValueError("the migration must contain exactly the v1 releases and markers")


def migrate(legacy, output):
    releases, markers = migrated_v1(legacy)
    files = {entry.record_path(*key): release for key, release in releases.items()}
    files.update({marker_path(*key): {"revoked_at": time} for key, time in markers.items()})
    for path in sorted(files):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(json_bytes(files[path]))


def git_tree(root, ref):
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args])

    revision = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    raw = git("ls-tree", "--full-tree", "-rz", revision, "--", V1.as_posix(), SOURCE.as_posix())
    table = {}
    for item in raw.decode("utf-8").split("\0"):
        if item:
            attrs, path = item.split("\t", 1)
            mode, kind, sha = attrs.split()
            if mode != "100644" or kind != "blob":
                raise ValueError(f"invalid Git source file mode: {path}")
            table[path] = sha
    return table


def compare_base(root, base, legacy, records):
    table = git_tree(root, base)
    if table.pop(V1.as_posix(), None) != blob(legacy):
        raise ValueError("v1 index is frozen; restore cur/index.json from base")
    if not table:
        assert_migration(legacy, records, exact=True)
        return {}
    for path, digest in table.items():
        if records.blobs.get(path) != digest:
            raise ValueError(f"immutable CUR source changed or removed: {path}")
    return {key: release for key, release in records.releases.items()
            if entry.record_path(*key).as_posix() not in table}
