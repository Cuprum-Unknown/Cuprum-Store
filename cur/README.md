# Cuprum User Repo

The desktop CUR page reads `cur/index.json`. For the initial smoke test, the index contains only CuprumBridge and the previous GitHub catalogue in `manifest.json` is empty. CuprumBridge uses its existing release ZIP with the two DLLs in the `CuprumBridge/` directory.

1. Keep a [cuprum.toml](cuprum.example.toml) in the package project. Choose a stable namespace and package name using lowercase letters, digits and hyphens. Use a new numeric `major.minor.patch` version for each release. Include a source URL and redistribution license. For a fork, record an upstream CUR ID or HTTPS source URL in `fork_of` and document upstream credit and redistribution terms in the project.
2. Build the DLL in your own environment or CI. Put the finished DLL and resources under `BepInEx/plugins/` in the ZIP. An embedded root `cuprum.toml` is optional. Place attribution and license files at the root. The first client supports plugin payloads, including Harmony patches.
3. Host the exact ZIP on a public GitHub Release and generate its index entry with Python 3.11+.

   ```sh
   python cur/entry.py cuprum.toml inventory-fix.zip \
     https://github.com/alice/inventory-fix/releases/download/v1.0.0/inventory-fix.zip \
     2026-12-08T00:00:00Z
   ```

4. Propose the resulting JSON entry in `cur/index.json` through a pull request. Reviewers check the source, attribution, redistribution rights, metadata, artifact hash and archive contents. Submit metadata in Git and keep ZIPs on the release host. Before submitting, read the [repository policies](POLICIES.md) ([简体中文](POLICIES.zh-CN.md)).

Dependencies support bare names, exact `@version` pins and comparison ranges such as `cur:namespace/package>=1.2.0,<2.0.0`. Dependency names can also be `cuprum` or `cuprum-bridge-protocol`. Provided aliases are still exact `cur:namespace/package@version` strings, and conflicts identify real packages by their unversioned CUR IDs. A fork may declare an upstream identity as both a provided alias and a conflict. The user selects the fork explicitly. Changing maintainers does not change the package ID.

Published bytes and index metadata are immutable for a package version. To withdraw a release, keep the record and add an RFC 3339 `revoked_at` timestamp under `publication`. Revoked versions disappear from candidate selection. Existing profiles retain their installed versions and remain under the user's control.

See [Manifest v1](manifest-v1.md), [developer skill](https://github.com/Cuprum-Unknown/Cuprum-Skills)
and [release preparation workflow](templates/prepare-release.yml).
Run `python -m unittest discover -s cur` from the repository root.

Install the standalone developer skill with `npx skills add Cuprum-Unknown/Cuprum-Skills --skill cur-developer`.
