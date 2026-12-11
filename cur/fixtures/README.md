# Cross-language fixtures

`index-cases.json` contains index documents whose package metadata is validated
by both `entry.package_metadata` and Cuprum's `Index::parse`. It covers legacy
and comparison dependencies, built-in names, and the stricter relation syntax.
`generated-index.json` is produced by `entry.py` using `cuprum.example.toml` and
a ZIP with a fixed timestamp and one dummy DLL (not an installable real plugin).

The Store owns these fixtures. Copy both JSON files to
Cuprum/crates/core/tests/fixtures/cur/ when updating the contract; compare
with cmp before submitting paired changes. Run Python unittest discovery and
cargo test --locked -p cuprum-core --test cur_shared.
