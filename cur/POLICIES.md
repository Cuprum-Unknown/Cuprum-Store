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

## 4. Redistribution and attribution

Contributors must have permission to distribute submitted content and comply with upstream licensing and attribution requirements. Accurately identify the source of forks and patches.

## 5. Immutable releases

Do not replace the ZIP or rewrite index metadata for an existing package ID and version. Publish a new version for fixes, updates and metadata corrections. Withdrawal adds a separate marker; it does not modify an existing record.

### Release an update

Say Inventory Fix 1.0.0 is already registered and you discover a bug. Publish 1.0.1 with your fix and submit a new entry. Don't replace the 1.0.0 ZIP or rewrite its metadata: other players may still use that version, and Cuprum verifies it by its hash.

### Withdraw a broken version

If 1.0.0 has a serious problem, add a sibling `1.0.0.revoked.json` containing only `{ "revoked_at": "2026-12-09T00:00:00Z" }` (an RFC 3339 timestamp no earlier than publication) and submit a PR. Never delete the record.

Withdrawal removes the version from new installation candidates; it doesn't forcibly uninstall an existing plugin. Players retain control of their profiles.

## 6. Review and withdrawal

Maintainers may reject submissions that violate these policies or withdraw indexed versions with serious security, copyright or other policy issues. Report security or privacy issues privately through the project's contact channel; do not disclose sensitive information in public issues or PRs.
