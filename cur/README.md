# Cuprum User Repo (CUR v3)

Cuprum uses a single unified **CUR v3 declarative recipe** pipeline for official packages, local recipes (`cur:local/`), and read-only third-party CUR repositories (`cur:<repo>/`).

> **Security invariant:** CUR never compiles binaries and never executes recipe scripts. Every recipe declares verified sources (with SHA-256) and deterministic file-level `[[install]]` rules.

## Official Repository Layout

- Source recipes live under `cur/packages/<namespace>/<name>/<version>[-<revision>].toml` (or `.json`).
- Revocations add a sibling `<version>[-<revision>].revoked.json` containing only `{ "revoked_at": "2026-12-26T00:00:00Z" }`.
- The **Publish CUR v3 snapshot** workflow builds the immutable `cur-v3` branch serving `cur/v3/catalog.json` and `cur/v3/packages/<namespace>/<name>.json`.
- Legacy `cur/index.json` (v1) is frozen and unused by CUR v3 clients.

## Submitting an Official Package

1. Author a CUR v3 `.toml` recipe following [recipe-v3.md](recipe-v3.md) and [curbuild.example.toml](curbuild.example.toml):
   - Choose a stable `package.id` (`cur:<namespace>/<name>`), `version` (`major.minor.patch`), `revision` (`pkgrel >= 1`), `kind` (`mod`, `patch`, `fork`, `assets`, `localization`, `metapack`), `upstream`, and `license`.
   - Point `[[sources]]` at authorized public HTTPS release URLs (or `manual` sources for browser-gated hosts like Nexus Mods) with exact lowercase 64-char `sha256` digests.
   - Declare `[[install]]` rules for `plugins`, `patchers`, `config` (`policy = "preserve"`), `sprites`, or `lang` (omit `sources` and `install` for `metapack`).
   - Include `[publication]` with UTC `published_at`.
2. Validate your recipe and the repository tree with Python 3.11+ (stdlib only):

   ```sh
   python cur/recipe.py check cur/packages/<ns>/<name>/<version>.toml
   python cur/snapshot.py check
   python -m unittest discover -s cur
   ```

3. Open a pull request adding only the new recipe file (or revocation marker). Never edit or delete previously published records. Before submitting, read the [repository policies](POLICIES.md) ([简体中文](POLICIES.zh-CN.md)).

## Local Recipes & Third-Party Repositories

- **Test locally:** set `package.id = "cur:local/<namespace>/<name>"`, omit `[publication]`, validate with `python cur/recipe.py check my-mod.toml --local`, and load it in Cuprum (**Browse Mods → CUR → Load Local Recipe**).
- **Host a third-party CUR v3 repo:** isolate all IDs under `cur:<repo>/<namespace>/<name>` (`<repo>` cannot be `official` or `local`) and build static `catalog.json` + `packages/<ns>/<name>.json` with:

  ```sh
  python cur/snapshot.py check --source recipes --repo friends
  python cur/snapshot.py build recipes dist --repo friends --revision "<40-hex-sha>"
  ```

See the full [CUR v3 specification](recipe-v3.md), [example recipe](curbuild.example.toml), [release workflow template](templates/prepare-release.yml), and [developer skill](https://github.com/Cuprum-Unknown/Cuprum-Skills).
