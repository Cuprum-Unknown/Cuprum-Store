#!/usr/bin/env python3
"""Validate immutable CUR v3 recipe trees and build static catalog.json + package shards."""

from __future__ import annotations

import argparse
from collections import defaultdict
import copy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess

import recipe as cur_recipe

OFFICIAL_SOURCE = Path("cur/packages")
OFFICIAL_OUT = Path("cur/v3")


@dataclass
class Records:
    recipes: dict[tuple[str, str], dict]
    markers: dict[tuple[str, str], str]
    blobs: dict[str, str]


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def git_blob_sha(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data, usedforsecurity=False).hexdigest()


def _real_dir(path: Path) -> Path:
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"not a real directory: {path}")
    return path


def read_recipe_tree(
    source_root: Path,
    *,
    repo_id: str | None = None,
    blob_base: Path | None = None,
) -> Records:
    """Read <source_root>/<ns>/<name>/<version-key>.{toml,json} and optional .revoked.json markers."""
    if repo_id is not None and not cur_recipe.valid_repo_id(repo_id):
        raise ValueError(f"invalid CUR repo_id: {repo_id!r}")
    root = _real_dir(source_root)
    records = Records({}, {}, {})

    for ns_dir in sorted(root.iterdir()):
        if not cur_recipe.valid_segment(ns_dir.name):
            raise ValueError(f"invalid namespace directory: {ns_dir}")
        for pkg_dir in sorted(_real_dir(ns_dir).iterdir()):
            if not cur_recipe.valid_segment(pkg_dir.name):
                raise ValueError(f"invalid package directory: {pkg_dir}")
            expected_id = (
                f"cur:{ns_dir.name}/{pkg_dir.name}"
                if repo_id is None
                else f"cur:{repo_id}/{ns_dir.name}/{pkg_dir.name}"
            )
            for item in sorted(_real_dir(pkg_dir).iterdir()):
                name = item.name
                rel_key = item.relative_to(blob_base or root).as_posix()
                if name.endswith(".revoked.json"):
                    vkey = name.removesuffix(".revoked.json")
                    if cur_recipe.parse_version_key(vkey) is None:
                        raise ValueError(f"invalid version key in marker path: {item}")
                    raw = cur_recipe.read_regular_file(item)
                    marker = json.loads(raw.decode("utf-8"), object_pairs_hook=cur_recipe.unique_json_pairs)
                    if not isinstance(marker, dict) or set(marker) != {"revoked_at"}:
                        raise ValueError(f"revocation marker must contain only revoked_at: {item}")
                    cur_recipe.parse_rfc3339(marker["revoked_at"])
                    records.markers[(expected_id, vkey)] = marker["revoked_at"]
                    records.blobs[rel_key] = git_blob_sha(raw)
                elif name.endswith((".toml", ".json")):
                    vkey = item.stem
                    if cur_recipe.parse_version_key(vkey) is None:
                        raise ValueError(f"invalid version key in recipe path: {item}")
                    rec, raw = cur_recipe.load_recipe_file(item)
                    pkg = rec["package"]
                    actual_vkey = cur_recipe.format_version_key(pkg["version"], pkg["revision"])
                    if pkg["id"] != expected_id or actual_vkey != vkey:
                        raise ValueError(
                            f"{item}: recipe identity {pkg['id']}@{actual_vkey} does not match path {expected_id}@{vkey}"
                        )
                    if "publication" in rec and "revoked_at" in rec["publication"]:
                        raise ValueError(f"{item}: revoked_at belongs in a separate {vkey}.revoked.json marker")
                    key = (expected_id, vkey)
                    if key in records.recipes:
                        raise ValueError(f"duplicate recipe for {expected_id}@{vkey} (both .toml and .json present)")
                    records.recipes[key] = rec
                    records.blobs[rel_key] = git_blob_sha(raw)
                else:
                    raise ValueError(f"unexpected file in CUR v3 source tree: {item}")

    for key, revoked_at in records.markers.items():
        if key not in records.recipes:
            raise ValueError(f"revocation marker has no recipe: {key}")
        pub = records.recipes[key].get("publication")
        if pub is not None:
            if cur_recipe.parse_rfc3339(revoked_at) < cur_recipe.parse_rfc3339(pub["published_at"]):
                raise ValueError(f"revocation predates publication: {key}")

    return records


def package_shards(records: Records, *, repo_id: str | None = None, prefix: Path = Path()):
    """Yield (relative_path, shard_bytes, catalog_summary_row) sorted by package id."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for key, rec in records.recipes.items():
        entry = copy.deepcopy(rec)
        if key in records.markers:
            pub = entry.setdefault("publication", {"published_at": records.markers[key]})
            pub["revoked_at"] = records.markers[key]
        grouped[key[0]].append(entry)

    for ident in sorted(grouped):
        ns_name = cur_recipe.split_ns_name(repo_id, ident)
        if ns_name is None:
            raise ValueError(f"package ID {ident!r} does not match repo_id {repo_id!r}")
        ns, name = ns_name
        ordered = sorted(
            grouped[ident],
            key=lambda r: (
                *cur_recipe.parse_numeric_version(r["package"]["version"]),
                r["package"]["revision"],
            ),
            reverse=True,
        )
        shard = {"schema_version": 3, "id": ident, "recipes": ordered}
        data = json_bytes(shard)
        if len(data) > cur_recipe.LIMIT:
            raise ValueError(f"packages/{ns}/{name}.json exceeds 2 MiB")

        active = [r for r in ordered if "revoked_at" not in r.get("publication", {})]
        display = active[0] if active else ordered[0]
        latest_version = (
            cur_recipe.format_version_key(active[0]["package"]["version"], active[0]["package"]["revision"])
            if active
            else None
        )
        row: dict = {
            "id": ident,
            "name": display["package"]["name"],
            "kind": display["package"]["kind"],
            "latest_version": latest_version,
            "tags": display["package"].get("tags", []),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        if "summary" in display["package"]:
            row["summary"] = display["package"]["summary"]

        yield prefix / "packages" / ns / f"{name}.json", data, row


def catalog_bytes(shards: list, revision: str) -> bytes:
    if not isinstance(revision, str) or not cur_recipe.LOWER_HEX40_RE.fullmatch(revision):
        raise ValueError("revision must be a 40-character lowercase hex Git commit ID")
    doc = {
        "schema_version": 3,
        "revision": revision,
        "packages": [row for _, _, row in shards],
    }
    data = json_bytes(doc)
    if len(data) > cur_recipe.LIMIT:
        raise ValueError("catalog.json exceeds 2 MiB")
    return data


def _git_tree(repo_root: Path, ref: str, subtree: str) -> dict[str, str]:
    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", "-C", str(repo_root), *args])

    rev = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    raw = git("ls-tree", "--full-tree", "-rz", rev, "--", subtree)
    table: dict[str, str] = {}
    for item in raw.decode("utf-8").split("\0"):
        if not item:
            continue
        attrs, path = item.split("\t", 1)
        mode, kind, sha = attrs.split()
        if mode != "100644" or kind != "blob":
            raise ValueError(f"invalid Git source file mode: {path}")
        table[path] = sha
    return table


def compare_base(repo_root: Path, base_ref: str, records: Records, subtree: Path = OFFICIAL_SOURCE) -> None:
    """Verify previously committed CUR v3 recipe/marker files were not modified or removed."""
    table = _git_tree(repo_root, base_ref, subtree.as_posix())
    for path, digest in table.items():
        if records.blobs.get(path) != digest:
            raise ValueError(f"immutable CUR source changed or removed: {path}")


def verify_package_commit(output_root: Path, revision: str, shards: list, packages_dir: Path) -> None:
    expected = {path.as_posix(): git_blob_sha(data) for path, data, _ in shards}
    actual = _git_tree(output_root, revision, packages_dir.as_posix())
    if actual != expected:
        raise ValueError(f"{packages_dir} at {revision} does not match generated files")


def write_packages(output_root: Path, shards: list, packages_dir: Path) -> None:
    target_dir = output_root / packages_dir
    if target_dir.exists():
        shutil.rmtree(target_dir)
    for rel_path, data, _ in shards:
        target = output_root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def build_snapshot(
    source_root: Path,
    output_root: Path,
    revision: str,
    *,
    repo_id: str | None = None,
    prefix: Path = Path(),
) -> int:
    records = read_recipe_tree(source_root, repo_id=repo_id)
    shards = list(package_shards(records, repo_id=repo_id, prefix=prefix))
    catalog = catalog_bytes(shards, revision)
    write_packages(output_root, shards, prefix / "packages")
    cat_path = output_root / prefix / "catalog.json"
    cat_path.parent.mkdir(parents=True, exist_ok=True)
    cat_path.write_bytes(catalog)
    return len(shards)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and publish CUR v3 static snapshots.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Validate CUR v3 recipes and generated outputs")
    p_check.add_argument("--source", type=Path, default=OFFICIAL_SOURCE)
    p_check.add_argument("--repo", default=None, help="Third-party repo ID (omit for official cur:<ns>/<name>)")
    p_check.add_argument("--base", default=None, help="Git base commit to check immutability against")

    p_pkg = sub.add_parser("packages", help="Write package shards into a publish tree")
    p_pkg.add_argument("output_root", type=Path)
    p_pkg.add_argument("--source", type=Path, default=OFFICIAL_SOURCE)
    p_pkg.add_argument("--repo", default=None)

    p_cat = sub.add_parser("catalog", help="Write catalog.json pinned to a package commit SHA")
    p_cat.add_argument("output_root", type=Path)
    p_cat.add_argument("revision", help="40-character lowercase hex commit SHA of the packages commit")
    p_cat.add_argument("--source", type=Path, default=OFFICIAL_SOURCE)
    p_cat.add_argument("--repo", default=None)

    p_build = sub.add_parser("build", help="One-shot static build for third-party CUR v3 repositories")
    p_build.add_argument("source_root", type=Path)
    p_build.add_argument("output_root", type=Path)
    p_build.add_argument("--revision", required=True, help="40-character lowercase hex commit SHA")
    p_build.add_argument("--repo", default=None)

    args = parser.parse_args(argv)
    repo_root = Path.cwd()

    if args.command == "check":
        source_path = args.source if args.source.is_absolute() else (repo_root / args.source)
        blob_base = repo_root if args.base else None
        records = read_recipe_tree(source_path, repo_id=args.repo, blob_base=blob_base)
        prefix = OFFICIAL_OUT if args.repo is None else Path()
        shards = list(package_shards(records, repo_id=args.repo, prefix=prefix))
        catalog_bytes(shards, "0" * 40)
        if args.base:
            compare_base(repo_root, args.base, records, source_path.relative_to(repo_root))
        print(f"OK {len(shards)} package(s), {len(records.recipes)} recipe(s), {len(records.markers)} marker(s)")
    elif args.command == "packages":
        prefix = OFFICIAL_OUT if args.repo is None else Path()
        records = read_recipe_tree(args.source, repo_id=args.repo)
        shards = list(package_shards(records, repo_id=args.repo, prefix=prefix))
        write_packages(args.output_root, shards, prefix / "packages")
        print(f"Wrote {len(shards)} package shard(s) under {args.output_root / prefix / 'packages'}")
    elif args.command == "catalog":
        prefix = OFFICIAL_OUT if args.repo is None else Path()
        records = read_recipe_tree(args.source, repo_id=args.repo)
        shards = list(package_shards(records, repo_id=args.repo, prefix=prefix))
        verify_package_commit(args.output_root, args.revision, shards, prefix / "packages")
        cat_path = args.output_root / prefix / "catalog.json"
        cat_path.parent.mkdir(parents=True, exist_ok=True)
        cat_path.write_bytes(catalog_bytes(shards, args.revision))
        print(f"Wrote {cat_path}")
    else:
        count = build_snapshot(args.source_root, args.output_root, args.revision, repo_id=args.repo)
        print(f"Built CUR v3 snapshot: {count} package(s) in {args.output_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
