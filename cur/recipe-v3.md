# CUR v3 Declarative Recipes and Static Repositories

CUR v3 is the unified declarative, script-free file-assembly format used across the official Cuprum User Repository (`cur-v3`), local recipes (`cur:local/`), and read-only third-party CUR repositories (`cur:<repo>/`).

> **Security invariant:** CUR v3 never compiles binaries and never executes recipe scripts. Recipes only declare verified source artifacts, dependency/conflict relations, and deterministic file-level placement rules.

---

## 1. Package Identity and Revisions

### Package IDs

| Scope | Format | Where allowed |
| --- | --- | --- |
| Official CUR | `cur:<namespace>/<name>` | Official CUR catalog |
| Local recipe | `cur:local/<namespace>/<name>` | Local `.toml` / `.json` recipe files loaded directly by the user |
| Third-party CUR repo | `cur:<repo>/<namespace>/<name>` | Third-party v3 repo registered under `<repo>` (`<repo>` cannot be `official` or `local`) |

Every segment (`<repo>`, `<namespace>`, `<name>`) must be 1–48 lowercase ASCII letters, digits, or hyphens (`[a-z0-9-]`), starting and ending with a letter or digit.

Third-party repositories are strictly isolated to their own `cur:<repo>/...` prefix and cannot publish or spoof `cur:<namespace>/<name>` official IDs or `cur:cuprum/cuprumbridge`.

### Versions and Packaging Revisions (`pkgrel`)

- `package.version` is the upstream three-part numeric version (`major.minor.patch`, no leading zeros, e.g. `1.4.0`).
- `package.revision` (optional, default `1`, must be `>= 1`) is the packaging revision (`pkgrel`).
- Canonical version key:
  - `revision == 1` → `"1.4.0"`
  - `revision >= 2` → `"1.4.0-2"`
- Ordering compares `(major, minor, patch, revision)`, so `1.4.0-2 > 1.4.0`.
- Published version keys are **immutable**. Use a `revision` bump (`1.4.0` → `1.4.0-2`) when fixing recipe rules, metadata, or dependencies without changing the upstream release; bump `version` for new upstream releases.

---

## 2. Recipe Schema (`schema_version = 3`)

Recipes can be authored in TOML (see [curbuild.example.toml](curbuild.example.toml)) or JSON (at most 2 MiB; unknown fields are rejected).

### `[package]`

| Field | Required | Rules |
| --- | --- | --- |
| `id` | Yes | Valid CUR ID matching the repository or `cur:local/` scope |
| `version` | Yes | Three numeric segments without leading zeros (`major.minor.patch`) |
| `revision` | No | Integer `>= 1` (default `1`) |
| `kind` | Yes | One of `mod`, `patch`, `fork`, `assets`, `localization`, `metapack` |
| `name` | Yes | 1–128 UTF-8 bytes, no leading/trailing whitespace or control characters |
| `upstream` | Yes | Clean public `https://` project/homepage URL (no credentials, port, query, fragment, or IP/private host) |
| `license` | Yes | 1–128 UTF-8 bytes, no leading/trailing whitespace or control characters |
| `summary` | No | Short one-line description (`<= 200` UTF-8 bytes) |
| `description` | No | Markdown description (`<= 16 KiB`) |
| `tags` | No | Up to 16 unique lowercase tags (`1..=32` `[a-z0-9-]`) |
| `fork_of` | Only for `fork` | Upstream CUR ID (not self) or clean public `https://` URL |

### `[relations]`

All lists are optional, unique, and capped at 64 entries.

| Field | Format | Notes |
| --- | --- | --- |
| `depends` | Requirement strings | Supports CUR IDs (2- or 3-segment), `thunderstore:<Owner>-<Name>`, `bepinex`, `cuprum`, and `cuprum-bridge-protocol`. Ranges use `=`, `<`, `<=`, `>`, `>=` separated by commas; exact pins use `@1.2.3` (or `@1.2.3-2` for a specific CUR revision). Required (non-empty) for `metapack`. |
| `optdepends` | `{ requirement, reason }` | Optional packages shown as checkboxes during installation preview (`reason <= 200` bytes). |
| `provides` | Exact `cur:...@<version>` | Declares upstream compatibility; non-official packages cannot provide `cur:cuprum/cuprumbridge`. |
| `conflicts` | Requirement strings | Supports bare IDs or version ranges for CUR and `thunderstore:<Owner>-<Name>` packages (cannot target self or virtual host capabilities). |
| `replaces` | Bare package IDs | CUR IDs or `thunderstore:<Owner>-<Name>` that this package explicitly replaces on user confirmation. |

### `[[sources]]`

Omitted (must be empty) for `metapack`; 1–16 entries for all other package kinds.

| Field | Required | Rules |
| --- | --- | --- |
| `id` | Yes | Unique within the recipe (`1..=32` `[a-z0-9_-]`, starting with `[a-z0-9]`) |
| `kind` | Yes | `archive` or `file` |
| `format` | `archive` only | `zip`, `7z`, or `rar` |
| `filename` | `file` only | Safe single filename (no path separators or reserved names) |
| `sha256` | Yes | 64-character lowercase hexadecimal SHA-256 digest of the downloaded/supplied file |
| `size_bytes` | No | Expected byte length (`1 ..= 1 GiB`) |
| `origin` | Yes | Either `{ type = "https", url = "..." }` or `{ type = "manual", page_url = "...", filename_hint = "...", note = "..." }` |

#### Download Host Trust Tiers

- **Tier 1 (built-in allowlist, no extra host warning):**
  - `github.com` (may redirect to `release-assets.githubusercontent.com`)
  - `raw.githubusercontent.com`
  - `thunderstore.io`, `old.thunderstore.io`, `gcdn.thunderstore.io`, `cdn.thunderstore.io`, `ccdn.thunderstore.io`
  - `gitlab.com`
  - `codeberg.org`
- **Tier 2 (public external HTTPS hosts):**
  - Permitted for `origin.type = "https"` with **explicit per-transaction host confirmation** in Cuprum's Task Center.
  - Strict rules: clean HTTPS without credentials/port/query/fragment, **same-host redirects only** (max 3 hops), and runtime DNS verification blocking private, loopback, link-local, CGNAT, and non-public IP addresses.
- **Hard-blocked hosts:**
  - IP literals, `localhost`, `*.localhost`, `*.local`, `*.internal`, single-label hosts.
  - Nexus CDN / direct-file hosts (`*.nexus-cdn.com`, `cf-files.nexusmods.com`, `files.nexusmods.com`, `supporter-files.nexus-cdn.com`) are strictly forbidden in `https` sources.
- **`manual` source mode (browser / Nexus Mods / paywalled / manual files):**
  - Declare `origin = { type = "manual", page_url = "https://...", filename_hint = "...", note = "..." }` with the exact `sha256`.
  - Cuprum opens `page_url` in the user's browser, lets the user pick their downloaded local file, and verifies its SHA-256 before assembling.

### `[[install]]`

Omitted (must be empty) for `metapack`; 1–64 declarative file-level rules for all other kinds. Rules execute in declaration order.

| Field | Required | Rules |
| --- | --- | --- |
| `from` | Yes | Must match a declared `sources[].id` |
| `target` | Yes | `plugins`, `patchers`, `config`, `sprites`, or `lang` |
| `strip_prefix` | No | Relative POSIX directory prefix stripped before matching (files outside this prefix are skipped) |
| `include` | No | Up to 32 safe glob patterns (empty matches all files under `strip_prefix`) |
| `exclude` | No | Up to 32 safe glob patterns subtracted from `include` |
| `directory` | No | Single-segment folder name under `BepInEx/plugins/<directory>/` (`plugins` target only; all `plugins` rules specifying `directory` must agree) |
| `into` | No | Relative destination subdirectory inside the target (`lang` forbids `into`) |
| `rename` | No | Safe single filename; requires the rule to match **exactly 1 file** |
| `on_conflict` | No | `error` (default) or `replace` when a later rule writes the same destination path as an earlier rule |
| `policy` | No | `preserve` (`config` target only): preserves user-edited config files on upgrade and writes updated upstream defaults alongside as `<file>.cur-new` |
| `optional` | No | Boolean (default `false`): if `true`, matching 0 files does not fail assembly |

#### Safe Glob Subset

Patterns in `include` / `exclude` use POSIX `/` separators and support only:

- `**` as an entire path segment (matches zero or more segments)
- `*` within a segment (matches zero or more non-`/` characters)

Leading/trailing `/`, `\`, `.`, `..`, empty segments, consecutive `**/**`, partial `a**b`, `?`, `[...]`, `{a,b}`, and control characters are rejected.

#### Allowed Target Domains per `package.kind`

| `package.kind` | Allowed `install[].target` values | Assembly & Security Checks |
| --- | --- | --- |
| `mod`, `patch`, `fork` | `plugins`, `patchers`, `config` | DLLs checked for valid PE (`MZ`) header |
| `assets` | `plugins`, `sprites`, `config` | Executables/DLLs blocked in non-code targets (`config`, `sprites`, `lang`) |
| `localization` | `lang` | Top-level JSON translation files only (no `into` nesting, no executables) |
| `metapack` | *(none)* | Pure dependency bundle (`sources` and `install` must be empty) |

---

## 3. Local Recipes (`cur:local/`)

Mod authors and power users can test or share a standalone `.toml` or `.json` recipe directly in Cuprum (**Browse Mods → CUR → Load Local Recipe**):

- `package.id` must use the reserved local scope: `cur:local/<namespace>/<name>`.
- Omit `[publication]`.
- Validate locally before testing:

```sh
python3 cur/recipe.py check my-recipe.toml --local
```

---

## 4. Static CUR v3 Repositories (Official & Third-Party)

A read-only CUR v3 repository serves static UTF-8 JSON over clean HTTPS:

- `<base>/catalog.json` (`<= 2 MiB`):
  - `schema_version`: `3`
  - `revision`: 40-character lowercase hex revision (e.g. Git commit SHA)
  - `packages`: array sorted by `id`, each containing:
    - `id`, `name`, `kind`, `latest_version` (highest unrevoked canonical version key or `null`), optional `summary`, `tags`, and `sha256` (raw bytes SHA-256 of the package shard)
- `<base>/packages/<namespace>/<name>.json` (`<= 2 MiB`):
  - `schema_version`: `3`
  - `id`: matching package ID
  - `recipes`: array of validated v3 `Recipe` objects sorted from highest to lowest `(major, minor, patch, revision)`

Users register a third-party repository in Cuprum under **Settings → Services → Third-party CUR Sources** by providing a unique `repo_id` (not `official` or `local`) and the HTTPS `catalog.json` URL.

### Building a v3 Repository Snapshot

Organize recipe source files as:

```text
recipes/
  <namespace>/
    <name>/
      1.0.0.toml          # or 1.0.0.json
      1.0.0-2.toml        # revision 2
      1.0.0.revoked.json  # optional: { "revoked_at": "2026-12-20T00:00:00Z" }
```

Validate and build static outputs with `cur/snapshot.py` (Python 3.11+, stdlib only):

```sh
# Validate a third-party repo whose package IDs are cur:friends/<ns>/<name>
python3 cur/snapshot.py check --source recipes --repo friends

# Generate packages/<ns>/<name>.json and catalog.json into dist/
python3 cur/snapshot.py build recipes dist --repo friends --revision "$(git rev-parse HEAD)"
```

For the official `Cuprum-Store` repository (`cur/packages/` -> `cur-v3` branch `cur/v3/catalog.json` + `cur/v3/packages/<ns>/<name>.json`), omit `--repo` and run `python3 cur/snapshot.py check`.
