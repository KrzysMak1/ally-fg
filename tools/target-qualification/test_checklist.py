"""Neutral qualification matrix: scope-only PASS, non-authorizing HOLD."""
import unittest
from unittest.mock import patch
from pathlib import Path
import checklist


def host():
    return {"system": "Linux", "machine": "x86_64", "kernel": "6.14.0",
            "os_release": 'ID=cachyos\nNAME="CachyOS"\n',
            "blockers": [], "ready_for_vendor_validation": True,
            "python312_detected": True, "xrt_smi": "/neutral/bin/xrt-smi",
            "devices": [{"vendor":"0x1022","device":"0x17f0","driver":"amdxdna",
                         "amdxdna":True,"user_rw":True,"character_device":True,
                         "device_number_matches":True}]}


class MatrixTest(unittest.TestCase):
    def test_scoped_pass_never_runtime(self):
        manifest={"format":"allyfg.local-developer-components.v1",
                  "qualification":{k:False for k in checklist.INVENTORY_FLAGS}}
        r=checklist.matrix(host(), manifest)
        self.assertEqual(r["gates"]["host_prerequisites"]["status"],"PASS")
        self.assertEqual(r["gates"]["target_accelerator_snapshot"]["status"],"PASS")
        self.assertEqual(r["gates"]["component_inventory"]["status"],"PASS")
        self.assertFalse(r["production_ready"])
        for gate in checklist.FUTURE_GATES:
            self.assertEqual(r["gates"][gate]["status"],"HOLD")
        self.assertNotIn("/neutral/",str(r))

    def test_ambiguity_and_inconsistent_flags(self):
        h=host();h["devices"] *= 2;h["os_release"]="ID=ubuntu"
        r=checklist.matrix(h,{"format":"allyfg.local-developer-components.v1",
                              "qualification":{"activated":False}})
        for g in ("host_prerequisites","target_accelerator_snapshot","component_inventory"):
            self.assertEqual(r["gates"][g]["status"],"HOLD")
        self.assertIsNone(checklist.exact_os_id("ID=cachyos\nID=other"))
        self.assertIsNone(checklist.exact_os_id("ID=$(touch /anything)"))

    def test_missing_evidence(self):
        r=checklist.matrix({},None)
        self.assertTrue(all(g["status"]=="HOLD" for g in r["gates"].values()))

    def test_read_only_default_never_runs_component_inventory(self):
        with patch.object(checklist,"host_preflight",return_value=host()), \
             patch.object(checklist,"component_collect",side_effect=AssertionError("not requested")):
            r=checklist.collect(None)
        self.assertEqual(r["gates"]["component_inventory"]["status"],"HOLD")

if __name__=="__main__":unittest.main()
