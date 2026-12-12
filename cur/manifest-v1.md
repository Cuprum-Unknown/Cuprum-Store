# CUR v1 manifest reference

Root `cuprum.toml` contains only `[package]` and optional `[package.relations]`.
Unknown fields are rejected. Required strings:

| Field | Rule |
| --- | --- |
| id | `cur:namespace/name`; each part 1–48 lowercase ASCII letters/digits, internal hyphens allowed. |
| version | Three decimal u32 components, no leading zeros, prefixes, prerelease or build suffix. |
| name, license | Nonempty trimmed strings, at most 128 UTF-8 bytes; no controls. |
| category | mod, patch or fork. |
| source | HTTPS source URL, without credentials, explicit non-default port, query or fragment. |
| fork_of | Optional except for fork; upstream CUR ID distinct from own ID, or HTTPS source URL. |
| description | Optional CommonMark text, at most 16 KiB UTF-8, no control characters except CR/LF/tab. |

Use headings, lists, emphasis, quotations, code, HTTPS links and Markdown images.
Raw HTML is literal text, not active markup; scripts and CSS are not supported.
Images currently load only on click from raw.githubusercontent.com as PNG, at most 2 MiB and 2048×2048 pixels; a full 64-file cache refuses new entries. Other images retain their alt text.
Descriptions are untrusted display metadata, not installation instructions.
Omit description for old packages; schema_version remains 1.

Dependencies are strings. A dependency name is a CUR ID, `cuprum`, or
`cuprum-bridge-protocol`. A bare name accepts any version, and `name@version`
requires that exact version. A comparison range appends one or more clauses such
as `cur:namespace/name>=1.2.0,<2.0.0`. The operators are `=`, `<`, `<=`, `>`,
and `>=`; commas mean AND. Versions follow the same numeric rules as `version`
above. Whitespace, `^`, `~`, `||`, and mixing `@version` with comparisons are
not supported. Contradictory ranges are valid syntax but satisfy no version.

Provides remain exact `cur:namespace/name@version` strings. Conflicts remain
unversioned actual CUR IDs. Each array has at most 64 distinct entries. A
package may not provide or conflict with itself. Explicit installation always
selects the real identity; only enabled or explicitly requested providers can
satisfy aliases. A fork has a separate identity and may provide and conflict
with its upstream; there is no automatic fork substitution.

The index object contains schema_version (1) and releases (array). Each release
has package (the manifest table) and publication (artifact, sha256, published_at,
optional revoked_at). Artifact is an HTTPS public GitHub Release ZIP URL.
SHA-256 is 64 lowercase hexadecimal digits. Timestamps are RFC 3339; entry.py
accepts UTC timestamps with second precision. Revocation cannot predate publication.
The pair (id, version) is unique and immutable. The v1 index is now frozen. New releases and withdrawals use [v2 source records](snapshot-v2.md); this does not change the project manifest.

ZIP: BepInEx/plugins/ with at least one DLL, optional root cuprum.toml matching
the source manifest, README.md, LICENSE or LICENSE.txt. No config defaults,
patchers, scripts outside the supported layout, symlinks or traversal.
ZIP ≤1 GiB, ≤4096 members, ≤2 GiB total expanded, ≤512 MiB per file.
The legacy two-DLL CuprumBridge layout is reserved for that package.
No local CUR manifest installation, Lua CLI or developer mode.

Compatibility direction: updated clients read old v1 indexes. Older clients
with strict unknown-field rejection cannot read entries containing description,
and exact-CUR-only clients cannot read the new dependency expressions. Do not
use `cur/index.json` to register new versions.
PR CI validates base immutability and fetches new public ZIPs to verify hash
and supported layout; reviewers must still assess licensing and code safety.

For moderation and submission requirements, see the [repository policies](POLICIES.md) ([简体中文](POLICIES.zh-CN.md)).
