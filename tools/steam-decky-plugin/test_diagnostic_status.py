"""Neutral status snapshots only, no Steam/Decky/model/source activation."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from main import (SettingsStore, PRIVATE, SETTINGS, LOCK, DIAGNOSTIC, DIAGNOSTIC_MAX_AGE_NS,
                  diagnostic_projection, diagnostic_validate, boot_identity, defaults, game, monotonic_offset)


def neutral_record(revision, now=None):
    return {"version":2,"boot_id":boot_identity(),"time_namespace":[17,111,0,0],"published_ns":time.monotonic_ns() if now is None else now,
            "steam_session":11,"launch_epoch":22,"appid":42,"preference_revision":revision,
            "master_enabled":True,"app_enabled":True,"multiplier":2,"model":"rife",
            "phase":"npu_admission","physical_npu_verified":False,
            "generated_present_verified":False,"runtime_active":False}


class ProjectionTests(unittest.TestCase):
    def test_exact_offset_parser(self):
        self.assertEqual(monotonic_offset(b"monotonic -13 25\nboottime 2 0\n"),(-13,25))
        for raw in (b"monotonic 0 0",b"monotonic 0 0\nmonotonic 0 0",
                    b"monotonic 0 1000000000\nboottime 0 0",b"monotonic 0 -1\nboottime 0 0"):
            with self.assertRaises(ValueError):monotonic_offset(raw)
    def test_exact_fresh_preference_and_optional_trusted_launch(self):
        data=defaults();data["revision"]=3;data["master_enabled"]=True;data["games"]["42"]=game(True)
        now=time.monotonic_ns();record=neutral_record(3,now)
        out=diagnostic_projection(record,data,42,now,record["boot_id"],(17,111,0,0),(11,22,42))
        self.assertEqual(out["scope"],"recent_owner_report_unverified_launch")
        self.assertTrue(all(out[k] is False for k in ("physical_npu_verified","generated_present_verified","runtime_active")))
        self.assertEqual(out["age_ms"],0)
        self.assertIsNone(diagnostic_projection(record,data,42,now,record["boot_id"],(17,111,0,0),(11,23,42)))
        self.assertIsNone(diagnostic_projection(record,data,43,now,record["boot_id"],(17,111,0,0)))
        self.assertIsNone(diagnostic_projection(record,data,42,now-1,record["boot_id"],(17,111,0,0)))
        self.assertIsNone(diagnostic_projection(record,data,42,now+DIAGNOSTIC_MAX_AGE_NS,record["boot_id"],(17,111,0,0)))
        self.assertIsNone(diagnostic_projection(record,data,42,now,"00000000-0000-0000-0000-000000000000",(17,111,0,0)))
        data["revision"]+=1
        self.assertIsNone(diagnostic_projection(record,data,42,now,record["boot_id"],(17,111,0,0)))
        for key in ("physical_npu_verified","generated_present_verified","runtime_active"):
            with self.assertRaises(ValueError):diagnostic_validate({**record,key:True})
        for key,value in (("model","dualpyr"),("appid",769),("launch_epoch",0),("phase","active"),
                          ("preference_revision",True),("time_namespace",[17,True,0,0]),("time_namespace",[17,0,0,0]),("version",1),("unknown","value")):
            with self.assertRaises(ValueError):diagnostic_validate({**record,key:value})


class FeedTests(unittest.TestCase):
    def setUp(self):
        mock=patch("main.time_namespace_identity",return_value=(17,111,0,0));mock.start();self.addCleanup(mock.stop)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=SettingsStore(Path(self.temp.name))
        self.store.set_game(42,True);self.store.set_master(True,42)
        self.directory=Path(self.temp.name)/PRIVATE
        self.path=self.directory/DIAGNOSTIC
        self.revision=json.loads((self.directory/SETTINGS).read_text())["revision"]
    def write(self,record):
        self.path.write_text(json.dumps(record))
        self.path.chmod(0o600)
    def not_active(self,s,report=False):
        self.assertIsNone(s["active_appid"])
        self.assertIn(s["runtime_status"],("hold","disabled"))
        self.assertEqual(s["npu_status"],"unverified")
        if not report:self.assertIsNone(s["owner_diagnostic"])
        else:self.assertFalse(s["owner_diagnostic"]["runtime_active"])
    def test_missing_and_recent_report_no_activation_or_creation(self):
        self.not_active(self.store.get_status(42))
        self.assertEqual({p.name for p in self.directory.iterdir()},{SETTINGS,LOCK})
        self.write(neutral_record(self.revision))
        s=self.store.get_status(42);self.not_active(s,True)
        self.assertEqual(s["owner_diagnostic"]["phase"],"npu_admission")
        self.assertNotIn("steam_session",s["owner_diagnostic"])
        self.not_active(self.store.get_status(43))
        self.not_active(self.store.get_status(None))
        self.store.set_master(False,42);self.not_active(self.store.get_status(42))
        self.store.set_master(True,42);self.not_active(self.store.get_status(42))
        self.store.set_game(42,True,2,"dualpyr");self.not_active(self.store.get_status(42))
    def test_cross_time_namespace_never_appears_fresh(self):
        record=neutral_record(self.revision)
        self.write(record)
        self.not_active(self.store.get_status(42),True)
        with patch("main.time_namespace_identity", return_value=(17,222,0,0)):
            self.not_active(self.store.get_status(42))
        with patch("main.time_namespace_identity",return_value=(17,111,3600,0)):
            self.not_active(self.store.get_status(42))
        with patch("main.time_namespace_identity", side_effect=FileNotFoundError):
            self.not_active(self.store.get_status(42))
        with patch("main.time_namespace_identity", side_effect=[(17,111,0,0),(17,222,0,0)]):
            self.not_active(self.store.get_status(42))

    def test_bad_report_never_changes_settings(self):
        old=(self.directory/SETTINGS).read_bytes()
        record=neutral_record(self.revision)
        for key,value in (("appid",43),("preference_revision",self.revision+1),
                ("published_ns",record["published_ns"]+60_000_000_000),
                ("published_ns",max(1,record["published_ns"]-DIAGNOSTIC_MAX_AGE_NS*2)),
                ("boot_id","00000000-0000-0000-0000-000000000000"),
                ("physical_npu_verified",True),("generated_present_verified",True),("runtime_active",True)):
            self.write({**record,key:value});self.not_active(self.store.get_status(42))
        for raw in (b"{}",b'{"version":1,"version":1}',b"x"*4097):
            self.path.write_bytes(raw);self.path.chmod(0o600);self.not_active(self.store.get_status(42))
        self.write(record);self.path.chmod(0o644);self.not_active(self.store.get_status(42))
        self.path.unlink()
        target=Path(self.temp.name)/"other";target.write_text("unchanged")
        self.path.symlink_to(target);self.not_active(self.store.get_status(42))
        self.assertEqual(target.read_text(),"unchanged")
        self.path.unlink();os.mkfifo(self.path,0o600);self.not_active(self.store.get_status(42))
        self.assertEqual((self.directory/SETTINGS).read_bytes(),old)


if __name__=="__main__":unittest.main()
