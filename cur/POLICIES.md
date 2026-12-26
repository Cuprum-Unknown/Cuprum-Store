# CUR repository policies

CUR is a community-maintained mod index. These rules help players make informed choices and contributors understand what can be accepted. They apply to packages as well as descriptions, preview images and external resources submitted with them.

## 1. User and system safety

Do not submit malicious code, unauthorized system operations, or unauthorized collection or transmission of personal information. Do not modify or delete user files outside the scope of the game and mod management without a legitimate purpose and informed user consent.

Ordinary software bugs are not in themselves malicious, but defects that may cause serious harm can still justify rejection or withdrawal.

## 2. Sensitive content (NSFW)

Sexually explicit content is not permitted. For mature themes such as gore or violence that go beyond the original game's usual presentation, disclose the type and severity of the content and any applicable age or content restrictions in your PR.

A content warning does not automatically qualify a package for acceptance. Maintainers review the actual content. Do not circumvent this rule through descriptions, preview images or external links.

## 3. Third-party content and disclaimer

CUR provides an index and file hash verification. It does not guarantee a third-party mod's functionality, safety, compatibility, completeness (such as whether all resources are included), or continued download availability. SHA-256 verification only confirms that the downloaded file matches the recorded digest; it does not constitute a comprehensive security audit.

Mods are supplied and maintained by their own authors. Inclusion does not imply endorsement by Cuprum.

## 4. Redistribution, sources and attribution

Contributors must have permission to distribute submitted content and comply with upstream licensing and attribution requirements. Accurately identify the source of forks and patches.

For CUR v3 declarative recipes:

- **No unauthorized rehosting:** Point `https` sources at the upstream author's authorized public release URLs. Do not rehost third-party mods without explicit license or permission.
- **No Nexus bypasses:** Direct Nexus CDN links (`*.nexus-cdn.com`, `cf-files.nexusmods.com`, `files.nexusmods.com`) and any attempt to bypass authentication, Premium limits, download pages, rate limits or advertisements are strictly prohibited. When a recipe references a file hosted on Nexus Mods or another browser-gated site, use a `manual` source pointing to the official public web page with an exact `sha256` digest so users download the file themselves.
- **No scripts or hidden binaries:** Recipes are strictly declarative file-level assembly rules. Never disguise executables or DLLs inside non-code targets (`config`, `sprites`, `lang`). Declare `patchers` only when a preloader patcher is genuinely required and clearly documented.

## 5. Immutable releases

Do not replace an artifact or rewrite index metadata for an existing package ID and version (or `version-revision`). Publish a new version for upstream updates, or bump `package.revision` (`pkgrel`, e.g. `1.0.0` → `1.0.0-2`) in CUR v3 when only recipe assembly rules or metadata change. Withdrawal adds a separate marker; it does not modify an existing record.

### Release an update

Say Inventory Fix 1.0.0 is already registered and you discover a bug. Publish 1.0.1 with your fix and submit a new entry. In CUR v3, if the upstream archive did not change and you only need to fix an install rule or dependency, publish `revision = 2` (`1.0.0-2`) instead of altering `1.0.0`. Never replace an already published file or rewrite its metadata: other players may still use that release, and Cuprum verifies it by its SHA-256 hash.

### Withdraw a broken version

If 1.0.0 (or `1.0.0-2`) has a serious problem, add a sibling `1.0.0.revoked.json` (or `1.0.0-2.revoked.json`) containing only `{ "revoked_at": "2026-12-09T00:00:00Z" }` (an RFC 3339 timestamp no earlier than publication) and submit a PR. Never delete the record.

Withdrawal removes the version from new installation candidates; it doesn't forcibly uninstall an existing package. Players retain control of their profiles.

## 6. Third-party CUR repositories

Cuprum allows users to add read-only third-party CUR v3 repositories under their own namespace (`cur:<repo>/<namespace>/<name>`). Third-party repositories are operated independently and are not reviewed, maintained or endorsed by Cuprum. They must not attempt to impersonate official CUR packages (`cur:<namespace>/<name>`).

## 7. Review and withdrawal

Maintainers may reject submissions that violate these policies or withdraw indexed versions with serious security, copyright or other policy issues. Report security or privacy issues privately through the project's contact channel; do not disclose sensitive information in public issues or PRs.
