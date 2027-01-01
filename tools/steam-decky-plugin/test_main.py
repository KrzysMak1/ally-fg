import asyncio
import fcntl
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from main import (MAX_APPS, MAX_BYTES, LOCK, PRIVATE, SETTINGS, OwnerIntentGate,
                  SelectedSource, SettingsStore, Plugin, app_id, defaults, game, validate)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = SettingsStore(self.root)
        self.private = self.root / PRIVATE
        self.file = self.private / SETTINGS

    def test_default_and_per_game_persistence(self):
        empty = self.store.get_status(None)
        self.assertEqual(empty["reason"], "no_selected_game")
        self.assertIsNone(empty["active_appid"])
        self.assertEqual(empty["runtime_status"], "disabled")
        a = self.store.set_game(42, True, 2, "dualpyr")
        self.assertTrue(a["app_enabled"])
        self.assertEqual(a["runtime_status"], "disabled")
        self.assertEqual(a["reason"], "disabled_by_master")
        a = self.store.set_master(True, 42)
        self.assertEqual(a["runtime_status"], "hold")
        self.assertEqual(a["reason"], "backend_not_verified")
        self.assertEqual(a["npu_status"], "unverified")
        self.assertIsNone(a["active_appid"])
        b = self.store.get_status(43)
        self.assertFalse(b["app_enabled"])
        self.assertEqual(b["reason"], "disabled_for_game")
        second = SettingsStore(self.root)
        self.assertEqual(second.get_status(42), a)
        self.assertEqual(second.get_status(43), b)
        second.set_game(43, True, 2, "rife")
        self.assertEqual(second.get_status(42)["model"], "dualpyr")
        self.assertEqual(second.get_status(43)["model"], "rife")
        self.assertEqual(second.get_status(None)["runtime_status"], "disabled")
        self.assertEqual(second.set_master(False, None)["reason"], "no_selected_game")
        self.assertTrue(second.get_status(42)["app_enabled"])
        self.assertEqual(second.get_status(42)["runtime_status"], "disabled")

    def test_strict_inputs_before_side_effect(self):
        for value in (0, -1, 2**32, True, False, 42.0, "42", "42;echo bad", [], {}):
            with self.assertRaises(ValueError):
                self.store.get_status(value)
            with self.assertRaises(ValueError):
                self.store.set_game(value, True)
            with self.assertRaises(ValueError):
                self.store.set_master(True, value)
        for args in ((42, 1, 2, "rife"), (42, True, True, "rife"),
                     (42, True, 3, "rife"), (42, True, 2, "../../model"),
                     (42, True, 2, "unknown")):
            with self.assertRaises(ValueError):
                self.store.set_game(*args)
        with self.assertRaises(ValueError):
            self.store.set_master(1, None)
        self.assertFalse(self.private.exists())
        self.assertEqual(app_id(0xffffffff), 0xffffffff)

    def test_private_modes_and_atomic_replacement(self):
        self.store.set_game(42, True)
        self.assertEqual(stat.S_IMODE(self.private.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.private / LOCK).stat().st_mode), 0o600)
        old = self.file.stat()
        with self.file.open("rb") as previous:
            self.store.set_game(42, False)
            self.assertNotEqual(self.file.stat().st_ino, old.st_ino)
            self.assertTrue(json.load(previous)["games"]["42"]["enabled"])
        self.assertFalse(json.loads(self.file.read_bytes())["games"]["42"]["enabled"])
        self.assertEqual(set(p.name for p in self.private.iterdir()), {SETTINGS, LOCK})

    def test_unsafe_parent_directory(self):
        self.root.chmod(0o777)
        with self.assertRaises(PermissionError):
            self.store.get_status(42)
        self.assertFalse(self.private.exists())

    def test_symlink_or_unsafe_file_refused(self):
        self.store.set_game(42, True)
        self.file.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.store.set_game(42, False)
        self.file.unlink()
        target = self.root / "unrelated"
        target.write_bytes(b"unchanged")
        self.file.symlink_to(target)
        with self.assertRaises(OSError):
            self.store.set_game(42, False)
        self.assertEqual(target.read_bytes(), b"unchanged")
        self.assertTrue(self.file.is_symlink())

    def test_corrupt_or_duplicate_settings_not_overwritten(self):
        self.store.set_game(42, True)
        for raw in (b'{"version":1,"version":1,"master_enabled":false,"games":{}}',
                    b'{"version":true,"master_enabled":false,"games":{}}',
                    b'{"version":1,"master_enabled":NaN,"games":{}}',
                    b'{"version":1,"master_enabled":false,"games":{"042":{"enabled":true,"multiplier":2,"model":"rife"}}}',
                    b'x' * (MAX_BYTES + 1)):
            self.file.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.store.set_master(True, None)
            self.assertEqual(self.file.read_bytes(), raw)
        data = defaults()
        data["games"] = {str(i + 1): game() for i in range(MAX_APPS + 1)}
        with self.assertRaises(ValueError):
            validate(data)

    def test_lock_contention_is_bounded(self):
        self.store.set_game(42, True)
        fd = os.open(self.private / LOCK, os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.store.set_game(43, True)
        finally:
            os.close(fd)
        self.assertFalse(self.store.get_status(43)["app_enabled"])


class DeckyRpcTests(unittest.TestCase):
    def test_async_rpc_context_is_not_active_source(self):
        async def run(directory):
            plugin = Plugin()
            with patch.dict("sys.modules", {"decky": SimpleNamespace(DECKY_SETTINGS_DIR=directory)}):
                await plugin._main()
            await plugin.set_game(42, True, 2, "rife")
            a = await plugin.set_master(True, 42)
            b = await plugin.get_status(43)
            self.assertIsNone(a["active_appid"])
            self.assertEqual(a["runtime_status"], "hold")
            self.assertIsNone(b["active_appid"])
            self.assertEqual(b["runtime_status"], "disabled")
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_plugin_root_refuses_before_import(self):
        with patch("main.os.geteuid", return_value=0):
            with self.assertRaises(PermissionError):
                asyncio.run(Plugin()._main())


class OwnerIntentTests(unittest.TestCase):
    def test_distinct_appid_focus_window_epoch_and_cancel(self):
        gate = OwnerIntentGate()
        data = defaults()
        data["master_enabled"] = True
        data["games"] = {"42": game(True), "43": game(True)}
        a = SelectedSource(42, 77, 1, 1)
        b = SelectedSource(43, 78, 2, 2)
        self.assertFalse(gate.requests(data, 42, a))
        self.assertTrue(gate.observe(a))
        self.assertTrue(gate.requests(data, 42, a))
        self.assertFalse(gate.requests(data, 43, a))
        self.assertFalse(gate.requests(data, 42, SelectedSource(42, 79, 1, 1)))
        self.assertTrue(gate.observe(b))
        self.assertFalse(gate.requests(data, 42, a))
        self.assertTrue(gate.requests(data, 43, b))
        gate.revoke()
        self.assertFalse(gate.requests(data, 43, b))
        self.assertFalse(gate.observe(b))
        self.assertFalse(gate.observe(SelectedSource(43, 78, 3, 1)))
        c = SelectedSource(43, 79, 3, 3)
        self.assertTrue(gate.observe(c))
        data["master_enabled"] = False
        self.assertFalse(gate.requests(data, 43, c))
        self.assertFalse(gate.observe(None))
        self.assertFalse(gate.requests(data, 43, c))


if __name__ == "__main__":
    unittest.main()
