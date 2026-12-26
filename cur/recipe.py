#!/usr/bin/env python3
"""Validate and normalize CUR v3 declarative recipes (.toml or .json)."""

from __future__ import annotations

import argparse
from datetime import datetime
import ipaddress
import json
from pathlib import Path
import re
import stat
import sys
import tomllib
from urllib.parse import urlsplit

LIMIT = 2 * 1024 * 1024
MAX_DESCRIPTION_BYTES = 16 * 1024
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_SOURCES = 16
MAX_INSTALL_RULES = 64
MAX_TAGS = 16
MAX_RELATIONS = 64
MAX_PATTERNS_PER_RULE = 32
MAX_PATTERN_BYTES = 256

BRIDGE_ID = "cur:cuprum/cuprumbridge"
PREFIX = "cur:"
THUNDERSTORE_PREFIX = "thunderstore:"

PACKAGE_KINDS = frozenset({"mod", "patch", "fork", "assets", "localization", "metapack"})
SOURCE_KINDS = frozenset({"archive", "file"})
ARCHIVE_FORMATS = frozenset({"zip", "7z", "rar"})
INSTALL_TARGETS = frozenset({"plugins", "patchers", "config", "sprites", "lang"})
CONFLICT_POLICIES = frozenset({"error", "replace"})
CONFIG_POLICIES = frozenset({"preserve"})

TIER1_HOSTS = frozenset({
    "github.com",
    "raw.githubusercontent.com",
    "thunderstore.io",
    "old.thunderstore.io",
    "gcdn.thunderstore.io",
    "cdn.thunderstore.io",
    "ccdn.thunderstore.io",
    "gitlab.com",
    "codeberg.org",
})

BLOCKED_HOST_SUFFIXES = (
    "nexus-cdn.com",
    "cf-files.nexusmods.com",
    "files.nexusmods.com",
    "supporter-files.nexus-cdn.com",
)

TARGET_BY_KIND = {
    "mod": frozenset({"plugins", "patchers", "config"}),
    "patch": frozenset({"plugins", "patchers", "config"}),
    "fork": frozenset({"plugins", "patchers", "config"}),
    "assets": frozenset({"plugins", "sprites", "config"}),
    "localization": frozenset({"lang"}),
    "metapack": frozenset(),
}

SEGMENT_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
TAG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")
SOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
LOWER_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
LOWER_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
REVISION_RE = re.compile(r"^[1-9][0-9]*$")
TS_PART_RE = re.compile(r"^[A-Za-z0-9_]+$")

RESERVED_WIN_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})

RECIPE_KEYS = frozenset({"schema_version", "package", "relations", "sources", "install", "publication"})
PACKAGE_KEYS = frozenset({
    "id", "version", "revision", "kind", "name", "upstream", "license",
    "summary", "description", "tags", "fork_of",
})
RELATIONS_KEYS = frozenset({"depends", "optdepends", "provides", "conflicts", "replaces"})
OPTDEPEND_KEYS = frozenset({"requirement", "reason"})
SOURCE_KEYS = frozenset({"id", "kind", "format", "filename", "origin", "sha256", "size_bytes"})
ORIGIN_HTTPS_KEYS = frozenset({"type", "url"})
ORIGIN_MANUAL_KEYS = frozenset({"type", "page_url", "filename_hint", "note"})
INSTALL_KEYS = frozenset({
    "from", "strip_prefix", "include", "exclude", "target", "directory",
    "into", "rename", "on_conflict", "policy", "optional",
})
PUBLICATION_KEYS = frozenset({"published_at", "revoked_at"})


def _is_int(value: object) -> bool:
    return type(value) is int


def _check_keys(obj: dict, allowed: frozenset[str], context: str) -> None:
    if not isinstance(obj, dict):
        raise ValueError(f"{context} must be a table/object")
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ValueError(f"unknown field(s) in {context}: {', '.join(unknown)}")


def valid_segment(value: object) -> bool:
    return isinstance(value, str) and bool(SEGMENT_RE.fullmatch(value))


def valid_repo_id(value: object) -> bool:
    return valid_segment(value) and value not in ("official", "local")


def valid_official_id(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return False
    parts = value[len(PREFIX):].split("/")
    return len(parts) == 2 and all(valid_segment(p) for p in parts)


def is_local_id(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return False
    parts = value[len(PREFIX):].split("/")
    return len(parts) == 3 and parts[0] == "local" and valid_segment(parts[1]) and valid_segment(parts[2])


def valid_id(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return False
    parts = value[len(PREFIX):].split("/")
    if len(parts) == 2:
        return all(valid_segment(p) for p in parts)
    if len(parts) == 3:
        repo, ns, name = parts
        return valid_segment(repo) and repo != "official" and valid_segment(ns) and valid_segment(name)
    return False


def split_ns_name(repo_id: str | None, ident: str) -> tuple[str, str] | None:
    if not isinstance(ident, str) or not ident.startswith(PREFIX):
        return None
    parts = ident[len(PREFIX):].split("/")
    if repo_id is None and len(parts) == 2 and all(valid_segment(p) for p in parts):
        return parts[0], parts[1]
    if (
        repo_id is not None
        and len(parts) == 3
        and parts[0] == repo_id
        and valid_segment(parts[1])
        and valid_segment(parts[2])
    ):
        return parts[1], parts[2]
    return None


def parse_numeric_version(value: object) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = VERSION_RE.fullmatch(value)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def parse_version_key(value: object) -> tuple[int, int, int, int] | None:
    if not isinstance(value, str):
        return None
    if "-" in value:
        base, rev = value.split("-", 1)
        if not REVISION_RE.fullmatch(rev):
            return None
        revision = int(rev)
        if revision < 2:
            return None
    else:
        base, revision = value, 1
    upstream = parse_numeric_version(base)
    if upstream is None:
        return None
    return (*upstream, revision)


def format_version_key(version: str, revision: int) -> str:
    return version if revision <= 1 else f"{version}-{revision}"


def valid_text(value: object, max_bytes: int) -> bool:
    if not isinstance(value, str):
        return False
    if not value or value != value.strip():
        return False
    if len(value.encode("utf-8")) > max_bytes:
        return False
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def valid_description(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if len(value.encode("utf-8")) > MAX_DESCRIPTION_BYTES:
        return False
    for ch in value:
        code = ord(ch)
        if (code < 0x20 or code == 0x7F) and ch not in ("\n", "\r", "\t"):
            return False
    return True


def is_safe_component(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 255:
        return False
    if value in (".", ".."):
        return False
    if value.endswith((" ", ".")):
        return False
    if any(ch in value for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")):
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return False
    stem = value.split(".", 1)[0].lower()
    return stem not in RESERVED_WIN_NAMES


def valid_rel_dir(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 256:
        return False
    if value.startswith("/") or value.endswith("/") or "\\" in value:
        return False
    return all(is_safe_component(seg) for seg in value.split("/"))


def valid_glob_pattern(pattern: object) -> bool:
    if not isinstance(pattern, str) or not pattern or len(pattern.encode("utf-8")) > MAX_PATTERN_BYTES:
        return False
    if pattern.startswith("/") or pattern.endswith("/") or "\\" in pattern:
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch in "?[]{}" for ch in pattern):
        return False
    prev_doublestar = False
    for segment in pattern.split("/"):
        if not segment or segment in (".", ".."):
            return False
        if segment == "**":
            if prev_doublestar:
                return False
            prev_doublestar = True
            continue
        prev_doublestar = False
        if "**" in segment:
            return False
    return True


def _clean_https(raw: object):
    if not isinstance(raw, str) or not raw or any(ch.isspace() for ch in raw):
        return None
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.port is not None or parts.query or parts.fragment:
        return None
    if "?" in raw or "#" in raw:
        return None
    return parts


def _is_non_public_host(host: str) -> bool:
    trimmed = host.rstrip(".").lower()
    if (
        not trimmed
        or trimmed == "localhost"
        or trimmed.endswith((".localhost", ".local", ".internal"))
        or "." not in trimmed
    ):
        return True
    bare = trimmed[1:-1] if trimmed.startswith("[") and trimmed.endswith("]") else trimmed
    try:
        ipaddress.ip_address(bare)
        return True
    except ValueError:
        return False


def _is_blocked_host(host: str) -> bool:
    lower = host.lower()
    if _is_non_public_host(lower):
        return True
    return any(lower == suffix or lower.endswith(f".{suffix}") for suffix in BLOCKED_HOST_SUFFIXES)


def classify_https_source(raw: object) -> str | None:
    parts = _clean_https(raw)
    if parts is None or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if _is_blocked_host(host):
        return "blocked"
    if host in TIER1_HOSTS:
        return "tier1"
    return "tier2"


def valid_public_page_url(raw: object) -> bool:
    parts = _clean_https(raw)
    if parts is None or not parts.hostname:
        return False
    return not _is_non_public_host(parts.hostname.lower())


def valid_thunderstore_package(name: str) -> bool:
    if not name.startswith(THUNDERSTORE_PREFIX):
        return False
    pkg = name[len(THUNDERSTORE_PREFIX):]
    parts = pkg.split("-")
    return len(parts) == 2 and all(bool(TS_PART_RE.fullmatch(p)) for p in parts)


def parse_dependency(raw: object) -> tuple[str, bool, bool] | None:
    """Return (package_name, is_host_virtual, is_thunderstore) or None."""
    if not isinstance(raw, str) or not raw:
        return None
    idx = len(raw)
    for marker in ("@", "=", "<", ">"):
        pos = raw.find(marker)
        if pos != -1 and pos < idx:
            idx = pos
    name, suffix = raw[:idx], raw[idx:]
    is_ts = valid_thunderstore_package(name)
    is_host = name in ("cuprum", "cuprum-bridge-protocol", "bepinex")
    if not valid_id(name) and not is_ts and not is_host:
        return None
    if not suffix:
        return name, is_host, is_ts
    if suffix.startswith("@"):
        ver = suffix[1:]
        if is_host or is_ts:
            if parse_numeric_version(ver) is None:
                return None
        elif parse_version_key(ver) is None:
            return None
        return name, is_host, is_ts
    for clause in suffix.split(","):
        matched = False
        for op in (">=", "<=", ">", "<", "="):
            if clause.startswith(op):
                if parse_numeric_version(clause[len(op):]) is None:
                    return None
                matched = True
                break
        if not matched:
            return None
    return name, is_host, is_ts


def parse_exact_cur(raw: object) -> tuple[str, str] | None:
    if not isinstance(raw, str) or "@" not in raw:
        return None
    ident, version = raw.split("@", 1)
    if valid_id(ident) and parse_numeric_version(version) is not None:
        return ident, version
    return None


def parse_rfc3339(value: object) -> datetime:
    if not isinstance(value, str) or ("T" not in value and "t" not in value):
        raise ValueError(f"invalid RFC 3339 timestamp: {value!r}")
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError(f"RFC 3339 timestamp missing timezone: {value!r}")
    return parsed


def _validate_unique_str_list(values: object, field: str, pred) -> list[str]:
    if not isinstance(values, list) or len(values) > MAX_RELATIONS:
        raise ValueError(f"{field} must be a list of at most {MAX_RELATIONS} entries")
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if not isinstance(item, str) or not pred(item) or item in seen:
            raise ValueError(f"invalid or duplicate entry in {field}: {item!r}")
        seen.add(item)
        result.append(item)
    return result


def validate_recipe(doc: dict, *, local_only: bool = False) -> dict:
    """Validate and return a canonicalized CUR v3 recipe dictionary."""
    _check_keys(doc, RECIPE_KEYS, "recipe")
    schema_version = doc.get("schema_version", 3)
    if not _is_int(schema_version) or schema_version != 3:
        raise ValueError(f"unsupported CUR recipe schema_version: {schema_version!r}")

    if "package" not in doc:
        raise ValueError("recipe missing [package] section")
    pkg = doc["package"]
    _check_keys(pkg, PACKAGE_KEYS, "package")

    ident = pkg.get("id")
    if not valid_id(ident):
        raise ValueError(f"invalid CUR package.id: {ident!r}")
    if local_only and not is_local_id(ident):
        raise ValueError(f"local recipe package.id must use cur:local/<ns>/<name>, got {ident!r}")

    version = pkg.get("version")
    if parse_numeric_version(version) is None:
        raise ValueError(f"invalid CUR package.version: {version!r}")
    revision = pkg.get("revision", 1)
    if not _is_int(revision) or revision < 1:
        raise ValueError(f"package.revision must be an integer >= 1, got {revision!r}")

    kind = pkg.get("kind")
    if not isinstance(kind, str) or kind not in PACKAGE_KINDS:
        raise ValueError(f"invalid package.kind: {kind!r}")

    name = pkg.get("name")
    license_text = pkg.get("license")
    if not valid_text(name, 128) or not valid_text(license_text, 128):
        raise ValueError("invalid package.name or package.license")

    upstream = pkg.get("upstream")
    if not valid_public_page_url(upstream):
        raise ValueError(f"invalid package.upstream URL: {upstream!r}")

    summary = pkg.get("summary")
    if summary is not None and not valid_text(summary, 200):
        raise ValueError("invalid package.summary")

    description = pkg.get("description")
    if description is not None and not valid_description(description):
        raise ValueError("invalid package.description")

    tags_raw = pkg.get("tags", [])
    if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS:
        raise ValueError(f"package.tags must contain at most {MAX_TAGS} entries")
    seen_tags: set[str] = set()
    tags: list[str] = []
    for tag in tags_raw:
        if not isinstance(tag, str) or not TAG_RE.fullmatch(tag) or tag in seen_tags:
            raise ValueError(f"invalid or duplicate tag: {tag!r}")
        seen_tags.add(tag)
        tags.append(tag)

    fork_of = pkg.get("fork_of")
    if fork_of is not None:
        ok = (valid_id(fork_of) and fork_of != ident) or valid_public_page_url(fork_of)
        if not ok:
            raise ValueError(f"invalid package.fork_of: {fork_of!r}")
    if kind == "fork" and fork_of is None:
        raise ValueError("fork package must specify package.fork_of")

    rel_raw = doc.get("relations", {})
    _check_keys(rel_raw, RELATIONS_KEYS, "relations")
    non_official = not valid_official_id(ident)

    depends = _validate_unique_str_list(
        rel_raw.get("depends", []), "relations.depends", lambda v: parse_dependency(v) is not None
    )
    opt_raw = rel_raw.get("optdepends", [])
    if not isinstance(opt_raw, list) or len(opt_raw) > MAX_RELATIONS:
        raise ValueError(f"relations.optdepends must have at most {MAX_RELATIONS} entries")
    seen_opt: set[str] = set()
    optdepends: list[dict[str, str]] = []
    for item in opt_raw:
        _check_keys(item, OPTDEPEND_KEYS, "relations.optdepends[]")
        req, reason = item.get("requirement"), item.get("reason")
        if parse_dependency(req) is None or not valid_text(reason, 200) or req in seen_opt:
            raise ValueError(f"invalid or duplicate optdepend: {req!r}")
        seen_opt.add(req)
        optdepends.append({"requirement": req, "reason": reason})

    def _valid_provide(val: str) -> bool:
        parsed = parse_exact_cur(val)
        if parsed is None:
            return False
        provided_id, _ = parsed
        return provided_id != ident and not (non_official and provided_id == BRIDGE_ID)

    provides = _validate_unique_str_list(rel_raw.get("provides", []), "relations.provides", _valid_provide)

    def _valid_conflict(val: str) -> bool:
        parsed = parse_dependency(val)
        if parsed is None:
            return False
        pkg_name, is_host, _ = parsed
        return not is_host and pkg_name != ident

    conflicts = _validate_unique_str_list(rel_raw.get("conflicts", []), "relations.conflicts", _valid_conflict)

    replaces = _validate_unique_str_list(
        rel_raw.get("replaces", []),
        "relations.replaces",
        lambda val: (valid_id(val) or valid_thunderstore_package(val)) and val != ident,
    )
    if kind == "metapack" and not depends:
        raise ValueError("metapack must declare at least one entry in relations.depends")

    sources_raw = doc.get("sources", [])
    if not isinstance(sources_raw, list):
        raise ValueError("sources must be a list")
    sources: list[dict] = []
    source_ids: set[str] = set()
    if kind == "metapack":
        if sources_raw:
            raise ValueError("metapack must not declare sources")
    else:
        if not sources_raw or len(sources_raw) > MAX_SOURCES:
            raise ValueError(f"recipe must declare between 1 and {MAX_SOURCES} sources")
        for idx, src in enumerate(sources_raw, 1):
            _check_keys(src, SOURCE_KEYS, f"sources[{idx}]")
            sid = src.get("id")
            if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid) or sid in source_ids:
                raise ValueError(f"invalid or duplicate source id: {sid!r}")
            source_ids.add(sid)

            sha = src.get("sha256")
            if not isinstance(sha, str) or not LOWER_HEX64_RE.fullmatch(sha):
                raise ValueError(f"source {sid!r} must have a 64-char lowercase hex sha256")

            size_bytes = src.get("size_bytes")
            if size_bytes is not None:
                if not _is_int(size_bytes) or size_bytes <= 0 or size_bytes > MAX_ARCHIVE_BYTES:
                    raise ValueError(f"source {sid!r} size_bytes out of range")

            skind = src.get("kind")
            if skind not in SOURCE_KINDS:
                raise ValueError(f"source {sid!r} has invalid kind: {skind!r}")
            fmt = src.get("format")
            fname = src.get("filename")
            if skind == "archive":
                if fmt not in ARCHIVE_FORMATS or fname is not None:
                    raise ValueError(f"archive source {sid!r} must specify format (zip/7z/rar) and omit filename")
            else:
                if fmt is not None or not is_safe_component(fname):
                    raise ValueError(f"file source {sid!r} must omit format and specify a safe filename")

            origin = src.get("origin")
            if not isinstance(origin, dict):
                raise ValueError(f"source {sid!r} missing origin object")
            otype = origin.get("type")
            if otype == "https":
                _check_keys(origin, ORIGIN_HTTPS_KEYS, f"sources[{idx}].origin")
                url = origin.get("url")
                trust = classify_https_source(url)
                if trust is None:
                    raise ValueError(f"source {sid!r} has invalid HTTPS url: {url!r}")
                if trust == "blocked":
                    raise ValueError(f"source {sid!r} uses a prohibited download host: {url!r}")
                norm_origin = {"type": "https", "url": url}
            elif otype == "manual":
                _check_keys(origin, ORIGIN_MANUAL_KEYS, f"sources[{idx}].origin")
                page_url = origin.get("page_url")
                hint = origin.get("filename_hint")
                note = origin.get("note")
                if not valid_public_page_url(page_url):
                    raise ValueError(f"manual source {sid!r} has invalid page_url: {page_url!r}")
                if not is_safe_component(hint):
                    raise ValueError(f"manual source {sid!r} has unsafe filename_hint: {hint!r}")
                if note is not None and not valid_text(note, 256):
                    raise ValueError(f"manual source {sid!r} has invalid note")
                norm_origin = {"type": "manual", "page_url": page_url, "filename_hint": hint}
                if note is not None:
                    norm_origin["note"] = note
            else:
                raise ValueError(f"source {sid!r} has invalid origin.type: {otype!r}")

            norm_src: dict = {"id": sid, "kind": skind, "origin": norm_origin, "sha256": sha}
            if fmt is not None:
                norm_src["format"] = fmt
            if fname is not None:
                norm_src["filename"] = fname
            if size_bytes is not None:
                norm_src["size_bytes"] = size_bytes
            sources.append(norm_src)

    install_raw = doc.get("install", [])
    if not isinstance(install_raw, list):
        raise ValueError("install must be a list")
    install_rules: list[dict] = []
    if kind == "metapack":
        if install_raw:
            raise ValueError("metapack must not declare install rules")
    else:
        if not install_raw or len(install_raw) > MAX_INSTALL_RULES:
            raise ValueError(f"recipe must declare between 1 and {MAX_INSTALL_RULES} install rules")
        plugin_dir: str | None = None
        for idx, rule in enumerate(install_raw, 1):
            _check_keys(rule, INSTALL_KEYS, f"install[{idx}]")
            src_ref = rule.get("from")
            if src_ref not in source_ids:
                raise ValueError(f"install[{idx}] references unknown source {src_ref!r}")
            target = rule.get("target")
            if target not in INSTALL_TARGETS or target not in TARGET_BY_KIND[kind]:
                raise ValueError(f"install[{idx}] target {target!r} is not allowed for kind {kind!r}")

            strip_prefix = rule.get("strip_prefix")
            if strip_prefix is not None and not valid_rel_dir(strip_prefix):
                raise ValueError(f"install[{idx}] has unsafe strip_prefix: {strip_prefix!r}")

            include = rule.get("include", [])
            exclude = rule.get("exclude", [])
            if (
                not isinstance(include, list)
                or not isinstance(exclude, list)
                or len(include) > MAX_PATTERNS_PER_RULE
                or len(exclude) > MAX_PATTERNS_PER_RULE
                or not all(valid_glob_pattern(p) for p in include)
                or not all(valid_glob_pattern(p) for p in exclude)
            ):
                raise ValueError(f"install[{idx}] has invalid include/exclude glob patterns")

            into = rule.get("into")
            if into is not None:
                if target == "lang":
                    raise ValueError(f"install[{idx}] lang target forbids nested 'into' path")
                if not valid_rel_dir(into):
                    raise ValueError(f"install[{idx}] has unsafe into path: {into!r}")

            rename = rule.get("rename")
            if rename is not None and not is_safe_component(rename):
                raise ValueError(f"install[{idx}] has unsafe rename: {rename!r}")

            directory = rule.get("directory")
            if directory is not None:
                if target != "plugins":
                    raise ValueError(f"install[{idx}] directory override is only supported on plugins target")
                if not is_safe_component(directory):
                    raise ValueError(f"install[{idx}] has unsafe plugins directory: {directory!r}")
                if plugin_dir is not None and plugin_dir != directory:
                    raise ValueError("conflicting plugins directory overrides across install rules")
                plugin_dir = directory

            on_conflict = rule.get("on_conflict", "error")
            if on_conflict not in CONFLICT_POLICIES:
                raise ValueError(f"install[{idx}] has invalid on_conflict: {on_conflict!r}")

            policy = rule.get("policy")
            if policy is not None:
                if target != "config" or policy not in CONFIG_POLICIES:
                    raise ValueError(f"install[{idx}] policy is only valid as 'preserve' on config target")

            optional = rule.get("optional", False)
            if type(optional) is not bool:
                raise ValueError(f"install[{idx}] optional must be a boolean")

            norm_rule: dict = {"from": src_ref, "target": target}
            if strip_prefix is not None:
                norm_rule["strip_prefix"] = strip_prefix
            if include:
                norm_rule["include"] = list(include)
            if exclude:
                norm_rule["exclude"] = list(exclude)
            if directory is not None:
                norm_rule["directory"] = directory
            if into is not None:
                norm_rule["into"] = into
            if rename is not None:
                norm_rule["rename"] = rename
            if on_conflict != "error":
                norm_rule["on_conflict"] = on_conflict
            if policy is not None:
                norm_rule["policy"] = policy
            if optional:
                norm_rule["optional"] = True
            install_rules.append(norm_rule)

    pub_raw = doc.get("publication")
    publication: dict | None = None
    if pub_raw is not None:
        if local_only:
            raise ValueError("local recipe must not include a [publication] block")
        _check_keys(pub_raw, PUBLICATION_KEYS, "publication")
        pub_at = pub_raw.get("published_at")
        pub_dt = parse_rfc3339(pub_at)
        publication = {"published_at": pub_at}
        rev_at = pub_raw.get("revoked_at")
        if rev_at is not None:
            rev_dt = parse_rfc3339(rev_at)
            if rev_dt < pub_dt:
                raise ValueError("publication.revoked_at precedes published_at")
            publication["revoked_at"] = rev_at

    norm_pkg: dict = {
        "id": ident,
        "version": version,
        "revision": revision,
        "kind": kind,
        "name": name,
        "upstream": upstream,
        "license": license_text,
    }
    if summary is not None:
        norm_pkg["summary"] = summary
    if description is not None:
        norm_pkg["description"] = description
    if tags:
        norm_pkg["tags"] = tags
    if fork_of is not None:
        norm_pkg["fork_of"] = fork_of

    result: dict = {
        "schema_version": 3,
        "package": norm_pkg,
        "relations": {
            "depends": depends,
            "optdepends": optdepends,
            "provides": provides,
            "conflicts": conflicts,
            "replaces": replaces,
        },
        "sources": sources,
        "install": install_rules,
    }
    if publication is not None:
        result["publication"] = publication
    return result


def unique_json_pairs(pairs):
    obj = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = val
    return obj


def read_regular_file(path: Path) -> bytes:
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o111:
        raise ValueError(f"not a regular non-executable file: {path}")
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError(f"file exceeds 2 MiB: {path}")
    return raw


def load_recipe_file(path: Path, *, local_only: bool = False) -> tuple[dict, bytes]:
    raw = read_regular_file(path)
    suffix = path.suffix.lower()
    if suffix == ".toml":
        doc = tomllib.loads(raw.decode("utf-8"))
    elif suffix == ".json":
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_pairs)
    else:
        raise ValueError(f"recipe must be a .toml or .json file: {path}")
    return validate_recipe(doc, local_only=local_only), raw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate or convert CUR v3 declarative recipes.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Validate a CUR v3 .toml or .json recipe")
    p_check.add_argument("recipe", type=Path)
    p_check.add_argument("--local", action="store_true", help="Enforce cur:local/<ns>/<name> and forbid [publication]")

    p_json = sub.add_parser("to-json", help="Validate and print canonical CUR v3 JSON")
    p_json.add_argument("recipe", type=Path)
    p_json.add_argument("--local", action="store_true")

    args = parser.parse_args(argv)
    rec, _ = load_recipe_file(args.recipe, local_only=args.local)
    pkg = rec["package"]
    vkey = format_version_key(pkg["version"], pkg["revision"])
    if args.command == "to-json":
        sys.stdout.write(json.dumps(rec, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    else:
        external = sorted({
            urlsplit(s["origin"]["url"]).hostname.lower()
            for s in rec["sources"]
            if s["origin"]["type"] == "https" and classify_https_source(s["origin"]["url"]) == "tier2"
        })
        manual = [s["id"] for s in rec["sources"] if s["origin"]["type"] == "manual"]
        print(f"OK {pkg['id']}@{vkey} ({pkg['kind']}, {len(rec['sources'])} source(s), {len(rec['install'])} rule(s))")
        if external:
            print(f"  Tier 2 external hosts (require user confirmation): {', '.join(external)}")
        if manual:
            print(f"  Manual sources (user-supplied local files): {', '.join(manual)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
