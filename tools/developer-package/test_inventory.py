"""Neutral local package manifest fixtures; no model, Steam or compositor."""
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import inventory
from stage_developer_bundle import patch_sequence, STAGE9, STAGE9_SHA


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bundle = self.root / "gamescope"
        self.bundle.mkdir(mode=0o700)
        self.log = self.root / "compile.log"
        self.log.write_text("synthetic tool versions only\n")
        for rel in inventory.SOURCE_FILES:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("neutral fixture\n")
        self.cli = self.root / "target/release/ally_fg"
        self.cli.parent.mkdir(parents=True)
        self.cli.write_bytes(Path("/usr/bin/true").resolve(strict=True).read_bytes())
        self.cli.chmod(0o700)
        self.dist = self.root / inventory.DECKY / "dist/index.js"
        self.dist.parent.mkdir()
        self.dist.write_text("/* neutral fixture, no real plugin */\n")
        (self.root / inventory.DECKY / "plugin.json").write_text(json.dumps({
            "name": "Ally-FG", "api_version": 1, "flags": []
        }))
        (self.root / inventory.DECKY / "package.json").write_text(json.dumps({
            "name": "ally-fg-decky-qam", "version": "0.1.0", "packageManager": "pnpm@9.15.9",
            "dependencies": {"@decky/api": "1.1.3", "tslib": "2.7.0"},
            "devDependencies": {"@decky/rollup": "1.0.2", "@decky/ui": "4.12.1",
                                "rollup": "4.53.3", "typescript": "5.6.2"}
        }))
        game = self.bundle / inventory.GAMESCOPE_EXE
        game.parent.mkdir(parents=True, mode=0o700)
        (self.bundle / "runtime").chmod(0o700)
        game.write_bytes(self.cli.read_bytes())
        game.chmod(0o700)
        self.manifest = {"format":"allyfg.gamescope.developer-bundle.v1",
                         **{key:False for key in ("binary_source_attestation","loader_resolution_verified",
                           "runtime_verified","model_inference_verified","hardware_verified","installed","activated")},
                         "patches":{name:STAGE9_SHA if name==STAGE9 else "1"*64 for name in patch_sequence("0-9")},
                         "stage_profile": "0-9", "upstream_commit": inventory.UPSTREAM,
                         "ally_commit": "b"*40, "main_elf_sha256": hashlib.sha256(game.read_bytes()).hexdigest(),
                         "main_build_id": inventory.elf_metadata(game, exe=True)["build_id"],
                         "files": {inventory.GAMESCOPE_EXE: {"sha256": hashlib.sha256(game.read_bytes()).hexdigest(),
                                    "bytes": game.stat().st_size, "mode": 0o700}}}
        self.write_manifest()
        self.commit = "a"*40

    def write_manifest(self):
        path=self.bundle / "manifest.json"
        path.write_text(json.dumps(self.manifest))
        path.chmod(0o600)

    def report(self):
        with patch.object(inventory, "check_checkout"):
            return inventory.collect(self.root, self.commit, self.log, self.bundle)

    def test_exact_components_no_activation(self):
        result = self.report()
        self.assertEqual(result["source_commit"], self.commit)
        self.assertEqual(result["components"]["gamescope"]["source_commit"], "b"*40)
        self.assertFalse(any(result["qualification"].values()))
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual(result["components"]["cli"]["artifact"]["layout"], "cli/bin/ally-fg-diagnostic")
        self.assertEqual(set(result["components"]["decky"]["files"]), {"plugin.json", "package.json", "main.py", "dist/index.js"})

    def test_missing_symlink_fifo_and_bad_flags(self):
        self.dist.unlink()
        with self.assertRaises((ValueError, OSError)): self.report()
        self.dist.symlink_to(self.cli)
        with self.assertRaises((ValueError, OSError)): self.report()
        self.dist.unlink()
        self.dist.touch()
        self.dist.unlink()
        import os
        os.mkfifo(self.dist)
        with self.assertRaises((ValueError, OSError)): self.report()
        self.dist.unlink()
        self.dist.write_text("neutral fixture")
        path = self.root / inventory.DECKY / "plugin.json"
        path.write_text(json.dumps({"name": "Ally-FG", "api_version": 1, "flags": ["root"]}))
        with self.assertRaises(ValueError): self.report()

    def test_actual_git_exact_clean_checkout(self):
        repo=self.root / "source";repo.mkdir()
        def git(*args):
            return subprocess.check_output(["git","-C",str(repo),*args],stderr=subprocess.DEVNULL).decode().strip()
        git("init","-q")
        (repo / "source").write_text("neutral")
        git("add","source");git("-c","user.name=Neutral Fixture","-c","user.email=fixture@example.invalid","commit","-qm","fixture")
        commit=git("rev-parse","HEAD")
        inventory.check_checkout(repo,commit)
        with self.assertRaises(ValueError):inventory.check_checkout(repo,"0"*40)
        (repo / "other").write_text("untracked")
        with self.assertRaises(ValueError):inventory.check_checkout(repo,commit)
        (repo / "other").unlink()
        (repo / "source").write_text("changed")
        with self.assertRaises(ValueError):inventory.check_checkout(repo,commit)

    def test_gamescope_mismatch_and_source_pin(self):
        self.manifest["main_elf_sha256"] = "0"*64
        self.write_manifest()
        with self.assertRaises(ValueError): self.report()
        with self.assertRaises(ValueError): inventory.collect(self.root, "HEAD", self.log, self.bundle)


if __name__ == "__main__":
    unittest.main()
