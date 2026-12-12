"""Emit a CUR index entry from a project manifest and a built ZIP."""

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import tomllib
from urllib.parse import urlsplit
import zipfile
import unicodedata


PART = r"[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?"
ID = rf"cur:{PART}/{PART}"
VERSION = r"(?:0|[1-9][0-9]{0,9})(?:\.(?:0|[1-9][0-9]{0,9})){2}"
BUILTIN_DEPENDENCIES = {"cuprum", "cuprum-bridge-protocol"}
DOCS = {"cuprum.toml", "README.md", "LICENSE", "LICENSE.txt"}
BYTE_LIMIT = 1024**3
BRIDGE_ID = "cur:cuprum/cuprumbridge"
LEGACY_BRIDGE_FILES = {
    "CuprumBridge/CuprumBridge.Plugin.dll",
    "CuprumBridge/CuprumBridge.Core.dll",
}


def version(value):
    return isinstance(value, str) and re.fullmatch(VERSION, value) and all(
        int(part) <= 2**32 - 1 for part in value.split(".")
    )


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def record_path(ident, number):
    if not matches(ident, ID) or not version(number):
        raise ValueError("Invalid CUR identity or version")
    return Path("cur/packages") / ident.removeprefix("cur:") / f"{number}.json"


def exact(value):
    if not isinstance(value, str):
        return False
    ident, _, number = value.partition("@")
    return matches(ident, ID) and version(number)


def comparison_clause(value):
    match = re.fullmatch(r"(?:<=|>=|[<>=])(.+)", value)
    return match is not None and version(match[1])


def dependency(value):
    if not isinstance(value, str):
        return False
    name, *suffix = re.split(r"(?=[@<>=])", value, maxsplit=1)
    if not (name in BUILTIN_DEPENDENCIES or matches(name, ID)):
        return False
    if not suffix:
        return True
    requirement = suffix[0]
    if requirement.startswith("@"):
        return version(requirement[1:])
    return all(comparison_clause(clause) for clause in requirement.split(","))


def text(value):
    return (
        isinstance(value, str)
        and 0 < len(value.encode("utf-8")) <= 128
        and value.strip() == value
        and value.isprintable()
    )


def https(value):
    if not isinstance(value, str) or value.strip() != value or not value.isprintable():
        raise ValueError("Expected an HTTPS URL")
    url = urlsplit(value)
    if (
        len(value.encode("utf-8")) > 2048
        or url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.port is not None
        or url.query
        or url.fragment
        or "\\" in value
    ):
        raise ValueError("Expected an HTTPS URL without credentials, port, query or fragment")
    return url


def list_field(container, name, validate):
    items = container.get(name, [])
    if (
        not isinstance(items, list)
        or len(items) > 64
        or not all(validate(item) for item in items)
        or len(set(items)) != len(items)
    ):
        raise ValueError(f"Invalid {name}")


def package_metadata(document):
    required = {"id", "version", "name", "category", "source", "license"}
    optional = {"dependencies", "relations", "fork_of", "description"}
    package = document.get("package")
    if (
        set(document) != {"package"}
        or not isinstance(package, dict)
        or not required <= package.keys() <= required | optional
    ):
        raise ValueError("Invalid [package] table")
    ident = package["id"]
    if not matches(ident, ID) or not version(package["version"]):
        raise ValueError("Invalid CUR identity or version")
    if not text(package["name"]) or not text(package["license"]):
        raise ValueError("Invalid package name or license")
    description = package.get("description", "")
    if not isinstance(description, str) or len(description.encode("utf-8")) > 16 * 1024 or any(
        unicodedata.category(c) == "Cc" and c not in "\n\r\t" for c in description
    ):
        raise ValueError("Invalid description (maximum 16 KiB UTF-8)")
    https(package["source"])
    if package["category"] not in ("mod", "patch", "fork"):
        raise ValueError("Invalid package category")
    if "fork_of" in package or package["category"] == "fork":
        upstream = package.get("fork_of")
        if upstream == ident:
            raise ValueError("Invalid fork_of")
        if not matches(upstream, ID):
            https(upstream)
    list_field(package, "dependencies", dependency)
    relations = package.get("relations", {})
    if not isinstance(relations, dict) or relations.keys() - {"provides", "conflicts"}:
        raise ValueError("Invalid [package.relations] table")
    list_field(relations, "provides", lambda item: exact(item) and item.split("@")[0] != ident)
    list_field(relations, "conflicts", lambda item: matches(item, ID) and item != ident)
    return package


def inspect_zip(path, package):
    if path.suffix.lower() != ".zip" or path.stat().st_size > BYTE_LIMIT:
        raise ValueError("Expected a ZIP under 1 GiB")
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        files = [item for item in members if not item.is_dir()]
        if (
            len(members) > 4096
            or sum(item.file_size for item in files) > 2 * BYTE_LIMIT
            or any(item.file_size > BYTE_LIMIT // 2 for item in files)
        ):
            raise ValueError("ZIP exceeds payload limits")
        seen = set()
        plugin = False
        legacy_bridge = (
            package["id"] == BRIDGE_ID
            and {item.filename for item in files} - DOCS == LEGACY_BRIDGE_FILES
        )
        for item in files:
            name = item.filename
            parts = name.split("/")
            mode = (item.external_attr >> 16) & 0o170000
            if (
                mode not in (0, 0o100000)
                or any(part in ("", ".", "..") for part in parts)
                or any(char in name for char in '\\:<>?"|*')
                or name.casefold() in seen
            ):
                raise ValueError(f"Invalid or duplicate ZIP member {name}")
            seen.add(name.casefold())
            if name in DOCS:
                if name == "cuprum.toml":
                    if item.file_size > 65536 or tomllib.loads(archive.read(item).decode()) != {"package": package}:
                        raise ValueError("Embedded cuprum.toml differs from the project manifest")
                continue
            if not legacy_bridge and (parts[:2] != ["BepInEx", "plugins"] or len(parts) < 3):
                raise ValueError(f"Unsupported ZIP member {name}")
            plugin |= name.lower().endswith(".dll")
        if not plugin:
            raise ValueError("ZIP must contain a plugin DLL")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("zip", type=Path)
    parser.add_argument("artifact")
    parser.add_argument("published_at")
    parser.add_argument("--output-root", type=Path,
                        help="write the new record below this Store root instead of stdout")
    args = parser.parse_args()
    try:
        with args.manifest.open("rb") as manifest:
            package = package_metadata(tomllib.load(manifest))
        url = https(args.artifact)
        if url.hostname != "github.com" or not re.fullmatch(
            r"/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+/releases/download/[^/]+/[^/]+\.[zZ][iI][pP]",
            url.path,
        ):
            raise ValueError("Expected a public GitHub Release asset URL ending in .zip")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", args.published_at):
            raise ValueError("Expected a UTC publication date like 2026-12-08T00:00:00Z")
        datetime.datetime.fromisoformat(args.published_at)
        inspect_zip(args.zip, package)
        with args.zip.open("rb") as artifact:
            sha256 = hashlib.file_digest(artifact, "sha256").hexdigest()
        data = json.dumps({
            "package": package,
            "publication": {
                "artifact": args.artifact,
                "sha256": sha256,
                "published_at": args.published_at,
            },
        }, ensure_ascii=False, indent=2) + "\n"
        if args.output_root is None:
            sys.stdout.write(data)
        else:
            output = args.output_root / record_path(package["id"], package["version"])
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as target:
                target.write(data)
            print(output)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        sys.exit(f"CUR entry: {error}")


if __name__ == "__main__":
    main()
