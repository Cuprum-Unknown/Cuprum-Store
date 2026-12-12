import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import entry


class EntryTests(unittest.TestCase):
    def test_legacy_bridge_layout_is_reserved_for_the_first_party_package(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "bridge.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                for name in entry.LEGACY_BRIDGE_FILES:
                    archive.writestr(name, b"fixture")
            entry.inspect_zip(artifact, {"id": entry.BRIDGE_ID})
            with self.assertRaisesRegex(ValueError, "Unsupported ZIP member"):
                entry.inspect_zip(artifact, {"id": "cur:test/example"})

    def test_emits_metadata_and_hash_for_prebuilt_zip(self):
        folder = Path(__file__).resolve().parent
        manifest = folder / "cuprum.example.toml"
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("BepInEx/plugins/Fixture.dll", b"fixture")
                archive.write(manifest, "cuprum.toml")
            result = subprocess.run(
                [sys.executable, "-B", str(folder / "entry.py"), str(manifest), str(artifact),
                 "https://github.com/test/example/releases/download/v1/fixture.zip",
                 "2026-12-08T00:00:00Z"],
                check=True, capture_output=True, text=True,
            )
            record = json.loads(result.stdout)
            self.assertEqual(record["package"]["id"], "cur:alice/inventory-fix")
            self.assertEqual(record["publication"]["sha256"],
                             hashlib.sha256(artifact.read_bytes()).hexdigest())
            self.assertNotIn("artifact", record["package"])

            output = Path(directory) / "submission"
            command = result.args + ["--output-root", str(output)]
            direct = subprocess.run(command, check=True, capture_output=True, text=True)
            path = output / "cur/packages/alice/inventory-fix/1.0.0.json"
            self.assertEqual(direct.stdout.strip(), str(path))
            self.assertEqual(path.read_bytes(), result.stdout.encode("utf-8"))
            repeated = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(path.read_bytes(), result.stdout.encode("utf-8"))

    def test_refuses_config_targets_and_manifest_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            for member in ("BepInEx/config/Example.cfg", "../escape.dll", "cuprum.toml"):
                with self.subTest(member=member):
                    artifact = Path(directory) / "fixture.zip"
                    with zipfile.ZipFile(artifact, "w") as archive:
                        archive.writestr("BepInEx/plugins/Fixture.dll", b"fixture")
                        archive.writestr(member, "[package]\nid = 'cur:other/example'")
                    with self.assertRaises(ValueError):
                        entry.inspect_zip(artifact, {"id": "cur:test/example"})


if __name__ == "__main__":
    unittest.main()
