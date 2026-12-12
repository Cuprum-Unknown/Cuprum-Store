import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import entry
import snapshot
import source


STORE = Path(__file__).resolve().parent.parent
REVISION = "a" * 40


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.legacy = (STORE / source.V1).read_bytes()
        self.write(source.V1, self.legacy)

    def write(self, path, data):
        if not isinstance(data, bytes):
            data = source.json_bytes(data)
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, *args]).decode().strip()

    def start_repository(self):
        self.git("init", "-q", "--object-format=sha1")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        return self.commit("Legacy source")

    def commit(self, message):
        self.git("add", "--", "cur")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def add_release(self, ident, version, **metadata):
        record = copy.deepcopy(next(iter(source.migrated_v1(self.legacy)[0].values())))
        record["package"].update(id=ident, version=version, **metadata)
        path = entry.record_path(ident, version)
        self.write(path, record)
        return record

    def test_real_v1_records_migrated_exactly_and_reproducibly(self):
        source.migrate(self.legacy, self.root)
        records = source.read_sources(self.root)
        source.assert_migration(self.legacy, records, exact=True)
        for path in (self.root / source.SOURCE).glob("**/*.json"):
            relative = path.relative_to(self.root)
            self.assertEqual(path.read_bytes(), (STORE / relative).read_bytes())

    def test_migration_splits_revocation_without_losing_package_fields(self):
        legacy = json.loads(self.legacy)
        record = legacy["releases"][-1]
        revoked = "2026-12-12T00:00:00Z"
        record["publication"]["revoked_at"] = revoked
        raw = source.json_bytes(legacy)
        source.migrate(raw, self.root)
        records = source.read_sources(self.root)
        source.assert_migration(raw, records, exact=True)
        key = entry.BRIDGE_ID, record["package"]["version"]
        self.assertEqual(records.markers[key], revoked)
        self.assertNotIn("revoked_at", records.releases[key]["publication"])
        self.assertEqual(records.releases[key]["package"], record["package"])
        with self.assertRaises(FileExistsError):
            source.migrate(raw, self.root)

    def test_generated_outputs_order_digest_metadata_and_revocations(self):
        source.migrate(self.legacy, self.root)
        self.add_release("cur:a/example", "1.2.10", name="Highest", category="patch")
        self.add_release("cur:a/example", "1.2.9", name="Older")
        self.add_release("cur:z/only", "1.0.0", name="Withdrawn")
        for key in (("cur:a/example", "1.2.10"), ("cur:z/only", "1.0.0")):
            self.write(source.marker_path(*key), {"revoked_at": "2026-12-12T00:00:00Z"})
        records = source.read_sources(self.root)
        files = list(snapshot.package_files(records))
        self.assertEqual(files, list(snapshot.package_files(records)))
        catalog = json.loads(snapshot.catalog_bytes(files, REVISION))
        self.assertEqual(catalog["revision"], REVISION)
        self.assertEqual([r["id"] for r in catalog["packages"]],
                         ["cur:a/example", entry.BRIDGE_ID, "cur:z/only"])
        first, _, last = catalog["packages"]
        self.assertEqual((first["latest_version"], first["name"], first["category"]),
                         ("1.2.9", "Older", "mod"))
        self.assertEqual((last["latest_version"], last["name"]), (None, "Withdrawn"))
        for path, data, row in files:
            self.assertEqual(row["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(json.loads(data)["id"], row["id"])
            self.assertEqual(path.suffix, ".json")
        versions = json.loads(files[0][1])["releases"]
        self.assertEqual([r["package"]["version"] for r in versions], ["1.2.10", "1.2.9"])
        self.assertIn("revoked_at", versions[0]["publication"])

    def test_source_paths_and_markers_are_strict(self):
        ident, version = "cur:a/example", "1.0.0"
        record = self.add_release(ident, version)
        release = entry.record_path(ident, version)
        marker = source.marker_path(ident, version)
        for path, value, message in [
            (entry.record_path(ident, "2.0.0"), record, "does not match"),
            (release.with_name("01.0.0.json"), record, "invalid version"),
            (marker.with_name("2.0.0.revoked.json"), {"revoked_at": "2026-12-12T00:00:00Z"}, "no release"),
            (marker, {"revoked_at": "2026-12-12T00:00:00Z", "reason": "anything"}, "only revoked_at"),
            (marker, {"revoked_at": "2020-12-12T00:00:00Z"}, "predates publication"),
            (marker, b'{"revoked_at":"2026-12-12T00:00:00Z","revoked_at":"2026-12-13T00:00:00Z"}', "duplicate JSON"),
        ]:
            with self.subTest(path=path, message=message):
                target = self.write(path, value)
                with self.assertRaisesRegex(ValueError, message):
                    source.read_sources(self.root)
                target.unlink()
        record["publication"]["revoked_at"] = "2026-12-12T00:00:00Z"
        self.write(release, record)
        with self.assertRaisesRegex(ValueError, "separate marker"):
            source.read_sources(self.root)

    def test_source_does_not_follow_symlinks(self):
        ident, version = "cur:a/example", "1.0.0"
        record = self.add_release(ident, version)
        target = self.root / entry.record_path(ident, version)
        elsewhere = self.write(Path("elsewhere.json"), record)
        target.unlink()
        target.symlink_to(elsewhere)
        with self.assertRaisesRegex(ValueError, "not a regular non-executable source file"):
            source.read_sources(self.root)

    def test_incremental_check_and_immutable_git_source_paths(self):
        old = self.start_repository()
        source.migrate(self.legacy, self.root)
        records = source.read_sources(self.root)
        self.assertEqual(source.compare_base(self.root, old, self.legacy, records), {})
        migrated = self.commit("Migrate v1")
        old_key = next(iter(records.releases))
        new_key = ("cur:a/example", "1.0.0")
        new = self.add_release(*new_key)
        for key in (old_key, new_key):
            self.write(source.marker_path(*key), {"revoked_at": "2026-12-12T00:00:00Z"})
        added = self.commit("Add release and markers")
        records = source.read_sources(self.root)
        self.assertEqual(source.compare_base(self.root, migrated, self.legacy, records), {new_key: new})
        files = list(snapshot.package_files(records))
        with patch("snapshot.check_index.check_artifacts") as verify:
            snapshot.check(self.root, self.legacy, records, files, migrated, True, True)
            verify.assert_called_once_with({}, {new_key: new}, include_new_revoked=True)
        with self.assertRaisesRegex(ValueError, "v1 index is frozen"):
            source.compare_base(self.root, migrated, self.legacy + b" ", records)
        for path in (entry.record_path(*old_key), source.marker_path(*old_key)):
            with self.subTest(path=path):
                target = self.root / path
                saved = target.read_bytes()
                target.write_bytes(saved + b" ")
                with self.assertRaisesRegex(ValueError, "immutable CUR source changed"):
                    source.compare_base(self.root, added, self.legacy, source.read_sources(self.root))
                target.unlink()
                with self.assertRaises(ValueError):
                    source.compare_base(self.root, added, self.legacy, source.read_sources(self.root))
                target.write_bytes(saved)

    def test_bounded_outputs_and_commit_exact_bytes(self):
        self.start_repository()
        source.migrate(self.legacy, self.root)
        records = source.read_sources(self.root)
        files = list(snapshot.package_files(records))
        for path, data, _ in files:
            snapshot.write(self.root, path, data)
        commit = self.commit("Generate package files")
        snapshot.verify_package_commit(self.root, commit, files)
        with self.assertRaisesRegex(ValueError, "does not match generated files"):
            snapshot.verify_package_commit(self.root, commit, [(p, d + b" ", row) for p, d, row in files])
        with self.assertRaisesRegex(ValueError, "lowercase Git commit ID"):
            snapshot.catalog_bytes(files, "B" * 40)
        with patch("source.LIMIT", 80):
            with self.assertRaisesRegex(ValueError, "packages/.* exceeds 2 MiB"):
                list(snapshot.package_files(records))
            with self.assertRaisesRegex(ValueError, "catalog.json exceeds 2 MiB"):
                snapshot.catalog_bytes(files, REVISION)


if __name__ == "__main__":
    unittest.main()
