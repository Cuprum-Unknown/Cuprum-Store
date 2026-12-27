import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import recipe as cur_recipe
import snapshot

CUR_DIR = Path(__file__).resolve().parent
STORE_ROOT = CUR_DIR.parent
SHA_A = "a" * 64
REV = "0123456789abcdef0123456789abcdef01234567"


def sample_recipe(ident="cur:friends/alice/hud", version="1.2.0", revision=1, kind="assets"):
    return {
        "schema_version": 3,
        "package": {
            "id": ident,
            "version": version,
            "revision": revision,
            "kind": kind,
            "name": "Alice HUD",
            "upstream": "https://github.com/alice/hud",
            "license": "MIT",
            "summary": "Custom HUD assets",
            "tags": ["hud", "ui"],
        },
        "relations": {
            "depends": ["bepinex>=5.4.21", "thunderstore:BepInEx-BepInExPack>=5.4.21"],
            "optdepends": [{"requirement": "cur:alice/extra>=1.0.0", "reason": "Optional icons"}],
            "conflicts": ["thunderstore:Old-Hud<2.0.0"],
            "replaces": ["cur:friends/alice/old-hud"],
        },
        "sources": [
            {
                "id": "pack",
                "kind": "archive",
                "format": "zip",
                "origin": {
                    "type": "https",
                    "url": "https://github.com/alice/hud/releases/download/v1.2.0/hud.zip",
                },
                "sha256": SHA_A,
            }
        ],
        "install": [
            {
                "from": "pack",
                "strip_prefix": "HudPack",
                "include": ["**/*.png"],
                "exclude": ["**/debug-*.png"],
                "target": "sprites",
                "into": "AliceHud",
            }
        ],
    }


class CurV3Tests(unittest.TestCase):
    def test_official_store_cuprumbridge_recipes_and_snapshot(self):
        records = snapshot.read_recipe_tree(STORE_ROOT / snapshot.OFFICIAL_SOURCE)
        bridge_keys = sorted(
            key for key in records.recipes if key[0] == "cur:cuprum/cuprumbridge"
        )
        self.assertEqual(
            bridge_keys[:3],
            [
                ("cur:cuprum/cuprumbridge", "0.1.1"),
                ("cur:cuprum/cuprumbridge", "0.1.2"),
                ("cur:cuprum/cuprumbridge", "0.1.3"),
            ],
        )
        shards = list(snapshot.package_shards(records, prefix=snapshot.OFFICIAL_OUT))
        self.assertGreaterEqual(len(shards), 1)
        by_id = {}
        for rel_path, data, row in shards:
            self.assertEqual(row["sha256"], hashlib.sha256(data).hexdigest())
            by_id[row["id"]] = (rel_path, data, row)
        self.assertIn("cur:cuprum/cuprumbridge", by_id)
        rel_path, data, row = by_id["cur:cuprum/cuprumbridge"]
        self.assertEqual(rel_path, Path("cur/v3/packages/cuprum/cuprumbridge.json"))
        self.assertEqual(row["id"], "cur:cuprum/cuprumbridge")
        self.assertEqual(row["kind"], "mod")
        parsed = json.loads(data)
        versions = [r["package"]["version"] for r in parsed["recipes"]]
        self.assertEqual(versions[-3:], ["0.1.3", "0.1.2", "0.1.1"])
        self.assertEqual(row["latest_version"], versions[0])
        cat = json.loads(snapshot.catalog_bytes(shards, REV))
        self.assertEqual(cat["schema_version"], 3)
        self.assertEqual(cat["revision"], REV)
        self.assertEqual(len(cat["packages"]), len(shards))

    def test_example_toml_validates_as_local_recipe(self):
        rec, _ = cur_recipe.load_recipe_file(CUR_DIR / "curbuild.example.toml", local_only=True)
        self.assertEqual(rec["package"]["id"], "cur:local/alice/bag-search")
        self.assertEqual(rec["package"]["kind"], "mod")
        self.assertEqual(len(rec["sources"]), 2)
        self.assertEqual(len(rec["install"]), 2)

    def test_host_tiers_and_nexus_cdn_hard_block(self):
        self.assertEqual(
            cur_recipe.classify_https_source("https://github.com/a/b/releases/download/v1/m.zip"),
            "tier1",
        )
        self.assertEqual(
            cur_recipe.classify_https_source("https://codeberg.org/a/b/releases/download/v1/m.7z"),
            "tier1",
        )
        self.assertEqual(
            cur_recipe.classify_https_source("https://mods.example.org/files/m.zip"),
            "tier2",
        )
        for blocked in (
            "https://cf-files.nexusmods.com/1/2.zip",
            "https://supporter-files.nexus-cdn.com/1/2.zip",
            "https://foo.nexus-cdn.com/1/2.zip",
            "https://127.0.0.1/m.zip",
            "https://localhost/m.zip",
            "https://[::1]/m.zip",
            "https://intranet/m.zip",
        ):
            self.assertEqual(cur_recipe.classify_https_source(blocked), "blocked", blocked)
        self.assertIsNone(cur_recipe.classify_https_source("http://github.com/a/b.zip"))
        self.assertIsNone(cur_recipe.classify_https_source("https://mods.example.org/m.zip?token=1"))

    def test_glob_and_target_kind_enforcement(self):
        self.assertTrue(cur_recipe.valid_glob_pattern("Assets/**/*.png"))
        for bad in ("", "/a", "a/", "../a", "**/**", "a**b", "a?.dll", "[a-z].dll", "{a,b}.dll"):
            self.assertFalse(cur_recipe.valid_glob_pattern(bad), bad)

        bad_target = sample_recipe(kind="localization")
        bad_target["install"][0]["target"] = "plugins"
        with self.assertRaisesRegex(ValueError, "not allowed for kind"):
            cur_recipe.validate_recipe(bad_target)

        bad_lang_into = sample_recipe(kind="localization")
        bad_lang_into["install"][0]["target"] = "lang"
        bad_lang_into["install"][0]["into"] = "nested"
        with self.assertRaisesRegex(ValueError, "lang target forbids"):
            cur_recipe.validate_recipe(bad_lang_into)

        meta = {
            "schema_version": 3,
            "package": {
                "id": "cur:local/alice/coop-pack",
                "version": "1.0.0",
                "kind": "metapack",
                "name": "Co-op Pack",
                "upstream": "https://github.com/alice/coop-pack",
                "license": "MIT",
            },
            "relations": {"depends": ["cur:alice/bag-search>=1.0.0"]},
        }
        validated = cur_recipe.validate_recipe(meta, local_only=True)
        self.assertEqual(validated["sources"], [])
        self.assertEqual(validated["install"], [])

    def test_non_official_cannot_provide_bridge_or_use_official_repo_segment(self):
        rec = sample_recipe(ident="cur:friends/alice/fake")
        rec["relations"]["provides"] = [f"{cur_recipe.BRIDGE_ID}@1.0.0"]
        with self.assertRaisesRegex(ValueError, "relations.provides"):
            cur_recipe.validate_recipe(rec)

        rec2 = sample_recipe(ident="cur:official/alice/bad")
        with self.assertRaisesRegex(ValueError, "package.id"):
            cur_recipe.validate_recipe(rec2)

    def test_third_party_snapshot_revisions_revocation_and_git_immutability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "cur" / "packages"
            out = root / "dist"
            pkg_dir = src / "alice" / "hud"
            pkg_dir.mkdir(parents=True)

            r1 = sample_recipe(version="1.2.0", revision=1)
            r2 = sample_recipe(version="1.2.0", revision=2)
            r2["package"]["name"] = "Alice HUD Rev2"
            (pkg_dir / "1.2.0.json").write_bytes(snapshot.json_bytes(r1))
            (pkg_dir / "1.2.0-2.json").write_bytes(snapshot.json_bytes(r2))

            count = snapshot.build_snapshot(src, out, REV, repo_id="friends")
            self.assertEqual(count, 1)

            cat = json.loads((out / "catalog.json").read_bytes())
            self.assertEqual(cat["schema_version"], 3)
            self.assertEqual(cat["packages"][0]["latest_version"], "1.2.0-2")
            self.assertEqual(cat["packages"][0]["name"], "Alice HUD Rev2")

            # Revoking 1.2.0-2 falls back to 1.2.0
            (pkg_dir / "1.2.0-2.revoked.json").write_bytes(
                snapshot.json_bytes({"revoked_at": "2026-12-26T00:00:00Z"})
            )
            snapshot.build_snapshot(src, out, REV, repo_id="friends")
            cat2 = json.loads((out / "catalog.json").read_bytes())
            self.assertEqual(cat2["packages"][0]["latest_version"], "1.2.0")
            self.assertEqual(cat2["packages"][0]["name"], "Alice HUD")

            # Anti-spoofing check
            with self.assertRaisesRegex(ValueError, "does not match path"):
                snapshot.read_recipe_tree(src, repo_id="other")

            # Git immutability check
            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()

            git("init", "-q", "--object-format=sha1")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "commit.gpgsign", "false")
            git("add", "--", "cur")
            git("commit", "-qm", "Initial recipes")
            base = git("rev-parse", "HEAD")

            records = snapshot.read_recipe_tree(src, repo_id="friends", blob_base=root)
            snapshot.compare_base(root, base, records)

            # Mutating an existing recipe fails immutability check
            saved = (pkg_dir / "1.2.0.json").read_bytes()
            (pkg_dir / "1.2.0.json").write_bytes(saved + b" ")
            mutated = snapshot.read_recipe_tree(src, repo_id="friends", blob_base=root)
            with self.assertRaisesRegex(ValueError, "immutable CUR source changed"):
                snapshot.compare_base(root, base, mutated)


if __name__ == "__main__":
    unittest.main()
