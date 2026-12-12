# CUR v2 snapshots

## Source and admission

Keep project `cuprum.toml` and generate the same `package` + `publication`
JSON as before. Add it at `cur/packages/<namespace>/<name>/<version>.json`.
A release file must not contain `revoked_at`. To withdraw it, add
`<version>.revoked.json` alongside it with exactly one `revoked_at` field.
The timestamp must not predate publication. Neither file can be changed or
removed once merged. Paths must exactly match the ID and version in the
record. Symlinks and executable source files are not allowed.

`cur/index.json` remains byte-for-byte frozen. The one-time migration copies
every v1 release field, except that any `publication.revoked_at` moves to a
separate marker. PR CI checks the exact initial migration or compares source
paths and bytes with the base commit after migration. It fetches and validates
only new ZIPs, not legacy migrated packages or versions with a new revocation
marker. A new release with its own marker still requires ZIP verification.

From the Store root (Python 3.11+):

```sh
python -m unittest discover -s cur
python cur/snapshot.py check
python cur/snapshot.py check --base <base-commit> --verify-new-artifacts
```

`check` is read-only. Maintainers can reproduce migration into an empty
directory with `python cur/snapshot.py migrate <output-root>`; keep the
original v1 index. Submissions only change source records, not generated files.

## Generated branch

`cur-v2` serves `cur/v2/catalog.json`: `schema_version: 2`, `revision` (the
40-character lowercase SHA of an immutable commit), and `packages` sorted
by ID. Each entry gives `id`, `name`, `category`, `latest_version` (numeric
highest unrevoked version or null), and `sha256` (hex digest of the package
file bytes). Display name and category come from the highest active version,
or the highest version including revoked releases if none are active.

At `revision`, `cur/v2/packages/<namespace>/<name>.json` contains
`schema_version: 2`, `id`, and `releases` sorted from highest to lowest
numeric version. The release objects retain v1 fields; a revocation marker
is represented as `publication.revoked_at` in the generated file. The
catalogue and each package file must be at most 2 MiB. Serialization is
deterministic UTF-8 JSON.

Maintainers explicitly dispatch **Publish CUR v2 snapshot** on `main` after
reviewing the source and CI. The workflow validates the source and creates
a package commit followed by a catalogue commit referencing the first. It
pushes both together, creating `cur-v2` on first publication and using only
fast-forwards thereafter. Source ancestry and immutability checks reject
rolling back submitted records with an older dispatch. A concurrent update
can cause a push to fail; retry from the current `main`, never force-push.
