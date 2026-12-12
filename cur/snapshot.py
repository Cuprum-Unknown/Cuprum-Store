"""Check CUR sources, migrate v1, or build v2 snapshot files."""

import argparse
from collections import defaultdict
import hashlib
from pathlib import Path
import subprocess
import sys
import zipfile

import check_index
import entry
import source

V2 = Path("cur/v2")
PACKAGES = V2 / "packages"
CATALOG = V2 / "catalog.json"


def version_order(release):
    return tuple(map(int, release["package"]["version"].split(".")))


def bounded_json(document, path):
    encoded = source.json_bytes(document)
    if len(encoded) > source.LIMIT:
        raise ValueError(f"{path} exceeds 2 MiB")
    return encoded


def package_files(records):
    grouped = defaultdict(list)
    for key, release in records.releases.items():
        ident, _ = key
        if key in records.markers:
            release = {**release, "publication": {**release["publication"], "revoked_at": records.markers[key]}}
        grouped[ident].append(release)
    for ident, releases in sorted(grouped.items()):
        releases.sort(key=version_order, reverse=True)
        active = next((r for r in releases if "revoked_at" not in r["publication"]), None)
        metadata = (active or releases[0])["package"]
        path = PACKAGES / f"{ident.removeprefix('cur:')}.json"
        payload = bounded_json({"schema_version": 2, "id": ident, "releases": releases}, path)
        yield path, payload, {
            "id": ident, "name": metadata["name"], "category": metadata["category"],
            "latest_version": metadata["version"] if active is not None else None,
            "sha256": hashlib.sha256(payload).hexdigest(),
        }


def catalog_bytes(files, revision):
    if not entry.matches(revision, r"[0-9a-f]{40}"):
        raise ValueError("revision must be a 40-digit lowercase Git commit ID")
    return bounded_json({"schema_version": 2, "revision": revision, "packages": [line[2] for line in files]}, CATALOG)


def verify_package_commit(output, revision, files):
    raw = subprocess.check_output(["git", "-C", output, "ls-tree", "--full-tree", "-rz",
                                   revision, "--", PACKAGES.as_posix()])
    expected = {f"100644 blob {source.blob(data)}\t{path.as_posix()}".encode() for path, data, _ in files}
    if set(raw.split(b"\0")[:-1]) != expected:
        raise ValueError(f"package commit {revision} does not match generated files")


def write(output, path, content):
    target = output / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def check(root, legacy, records, files, base, verify_new, committed):
    if (root / V2).exists() or (root / V2).is_symlink():
        raise ValueError(f"{V2} is generated on cur-v2, not part of the source tree")
    catalog_bytes(files, "0" * 40)
    if committed:
        expected = {source.V1.as_posix(): source.blob(legacy), **records.blobs}
        if source.git_tree(root, "HEAD") != expected:
            raise ValueError("working sources differ from the committed Git tree")
    if base is not None:
        new_releases = source.compare_base(root, base, legacy, records)
        if verify_new and new_releases:
            check_index.check_artifacts({}, new_releases, include_new_revoked=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Store source root")
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check")
    check_parser.add_argument("--base", help="Git base revision for append-only validation")
    check_parser.add_argument("--verify-new-artifacts", action="store_true")
    check_parser.add_argument("--committed", action="store_true", help="also compare with raw HEAD blobs")
    commands.add_parser("migrate").add_argument("output", type=Path)
    commands.add_parser("packages").add_argument("output", type=Path)
    catalog = commands.add_parser("catalog")
    catalog.add_argument("output", type=Path)
    catalog.add_argument("revision", help="commit containing the generated package files")
    args = parser.parse_args()
    if args.command == "check" and args.verify_new_artifacts and not args.base:
        parser.error("--verify-new-artifacts requires --base")
    try:
        run(args)
    except (OSError, ValueError, RecursionError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        sys.exit(f"CUR snapshot: {error}")


def run(args):
    source.directory(args.root / "cur")
    legacy = source.read_file(args.root / source.V1)
    if args.command == "migrate":
        source.migrate(legacy, args.output)
        return
    records = source.read_sources(args.root)
    source.assert_migration(legacy, records)
    files = list(package_files(records))
    if args.command == "check":
        check(args.root, legacy, records, files, args.base, args.verify_new_artifacts, args.committed)
    elif args.command == "packages":
        catalog_bytes(files, "0" * 40)
        for path, content, _ in files:
            write(args.output, path, content)
    else:
        content = catalog_bytes(files, args.revision)
        verify_package_commit(args.output, args.revision, files)
        write(args.output, CATALOG, content)


if __name__ == "__main__":
    main()
