import json
import os
import select
import tempfile
import unittest
from pathlib import Path
from main import PRIVATE, SETTINGS, SettingsStore
from owner_preferences import CurrentLaunch, OwnerPreferenceReader, PreferenceWatch


@unittest.skipIf(os.getuid() == 0, "normal user required")
class OwnerPreferences(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path=Path(temp.name); self.store=SettingsStore(self.path)
        self.reader=OwnerPreferenceReader(self.path)
        self.a=CurrentLaunch(7,1,42); self.b=CurrentLaunch(7,2,43)
        self.assertTrue(self.reader.bind_launch(self.a))

    def read(self, launch=None):
        # Test-only inspect lease result, no runtime admission.
        with self.reader.lease(self.a if launch is None else launch) as lease:
            return lease

    def test_missing_legacy_and_revision_off_on(self):
        self.assertIsNone(self.read()); self.assertFalse((self.path/PRIVATE).exists())
        self.store.get_status(None)
        p=self.path/PRIVATE/SETTINGS
        p.write_text(json.dumps({"version":1,"master_enabled":True,"games":{}})); p.chmod(0o600)
        self.assertIsNone(self.read())
        self.store.set_game(42,True); first=self.read()
        self.assertTrue(first.changed); self.assertTrue(first.snapshot.master_enabled)
        self.assertFalse(self.read().changed)
        self.store.set_master(False,42); self.store.set_master(True,42)
        new=self.read(); self.assertTrue(new.changed)
        self.assertEqual(new.snapshot.revision,first.snapshot.revision+2)
        self.assertTrue(new.snapshot.master_enabled)
        self.store.set_master(False,None); off=self.read()
        self.assertTrue(off.changed); self.assertFalse(off.snapshot.master_enabled)
        self.assertIsNone(self.store.get_status(42)["active_appid"])

    def test_shared_nonblocking_lease_and_launch_switch(self):
        self.store.set_game(42,True); self.store.set_master(True,None)
        with self.reader.lease(self.a) as lease:
            self.assertTrue(lease.snapshot.app_enabled)
            with self.assertRaises(BlockingIOError): self.store.set_master(False,None)
        self.store.set_master(False,None)
        self.assertFalse(self.read().snapshot.master_enabled)
        self.assertTrue(self.reader.bind_launch(self.b)); self.assertIsNone(self.read())
        self.assertFalse(self.read(self.b).snapshot.app_enabled)
        self.assertFalse(self.reader.bind_launch(self.a)); self.assertIsNone(self.read(self.b))
        self.assertTrue(self.reader.bind_launch(CurrentLaunch(7,3,43)))

    def test_actual_inotify_atomic_replacement_and_no_read_churn(self):
        self.store.set_game(42, True); self.store.set_master(True, None)
        first = self.read()
        with PreferenceWatch(self.reader) as watch:
            self.assertFalse(watch.drain_changed())
            self.store.get_status(42)
            self.assertFalse(watch.drain_changed())  # polling must not invalidate
            self.store.set_master(False, None); self.store.set_master(True, None)
            self.assertTrue(select.select([watch], [], [], 1)[0])
            self.assertTrue(watch.drain_changed())
            self.assertFalse(watch.drain_changed())
            self.assertEqual(self.read().snapshot.revision, first.snapshot.revision + 2)
        self.assertTrue(watch.drain_changed())

    def test_file_rollback_same_revision_and_unsafe_mode(self):
        self.store.set_game(42,True); self.store.set_master(True,None)
        self.assertIsNotNone(self.read()); p=self.path/PRIVATE/SETTINGS
        p.chmod(0o644); self.assertIsNone(self.read())
        p.chmod(0o600); self.assertIsNone(self.read())  # ctime mutation poisons same revision
        self.store.set_master(False,None); self.assertIsNone(self.read())
        # Fresh reader, still explicit trusted launch; old revision rollback fails.
        self.reader=OwnerPreferenceReader(self.path); self.reader.bind_launch(self.a)
        self.assertIsNotNone(self.read()); data=json.loads(p.read_bytes()); data['revision']-=1
        p.write_text(json.dumps(data)); self.assertIsNone(self.read())

if __name__ == '__main__': unittest.main()
