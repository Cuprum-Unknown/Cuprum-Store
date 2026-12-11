import copy
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import zipfile
import unittest
import check_index


class IndexTests(unittest.TestCase):
    def test_shared_cases(self):
        cases = json.loads((Path(__file__).parent / "fixtures/index-cases.json").read_text())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "index.json"
            for case in cases:
                with self.subTest(case=case["name"]):
                    path.write_text(json.dumps(case["index"]))
                    if case["valid"]:
                        check_index.load(path)
                    else:
                        with self.assertRaises(ValueError):
                            check_index.load(path)

    def test_generated_fixture_is_reproducible(self):
        root = Path(__file__).parent
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(zipfile.ZipInfo("BepInEx/plugins/Fixture.dll"), b"fixture")
            output = subprocess.check_output([sys.executable, str(root / "entry.py"),
                str(root / "cuprum.example.toml"), str(path),
                "https://github.com/test/example/releases/download/v1/fixture.zip",
                "2026-12-08T00:00:00Z"])
            expected = json.loads((root / "fixtures/generated-index.json").read_text())
            self.assertEqual({"schema_version": 1, "releases": [json.loads(output)]}, expected)

    def test_immutability(self):
        base = check_index.load(Path(__file__).parent / "index.json")
        current = copy.deepcopy(base)
        release = next(iter(current.values()))
        release["publication"]["revoked_at"] = "2026-12-08T00:00:00Z"
        check_index.check_base(base, current)
        release["package"]["name"] = "changed"
        with self.assertRaises(ValueError):
            check_index.check_base(base, current)
        with self.assertRaises(ValueError):
            check_index.check_base(base, {})

    def test_dependency_spelling_is_immutable(self):
        root = Path(__file__).parent
        index = json.loads((root / "fixtures/generated-index.json").read_text())
        dependencies = index["releases"][0]["package"]["dependencies"]
        dependencies[:] = ["cur:test/other@1.2.3"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "index.json"
            path.write_text(json.dumps(index))
            base = check_index.load(path)
            dependencies[:] = ["cur:test/other=1.2.3"]
            path.write_text(json.dumps(index))
            current = check_index.load(path)
            with self.assertRaisesRegex(ValueError, "immutable release changed"):
                check_index.check_base(base, current)
