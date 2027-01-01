import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import preflight


class TestInventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pci = self.root / "sys/bus/pci/devices/0000:01:00.1"
        self.pci.mkdir(parents=True)
        (self.pci / "vendor").write_text("0x1022")
        (self.pci / "device").write_text("0x17f0")
        self.node = self.root / "dev/accel/accel2"

    def probe(self, code=1, *options):
        result = subprocess.run(
            [sys.executable, preflight.__file__, "--root", self.root,
             "--lib-dir", self.root, *options], capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        data = json.loads(result.stdout)
        self.assertTrue(data["fixture"])
        self.assertEqual(data["inference"], "untested")
        return data

    def bind(self):
        (self.pci / "driver").symlink_to(self.root / "amdxdna")
        entry = self.root / "sys/class/accel/accel2"
        entry.mkdir(parents=True)
        (entry / "device").symlink_to(self.pci)
        (entry / "dev").write_text("1:3")
        self.node.parent.mkdir(parents=True)

    def test_module_without_hardware(self):
        (self.pci / "vendor").write_text("0x8086")
        (self.root / "sys/module/amdxdna").mkdir(parents=True)
        data = self.probe()
        self.assertTrue(data["driver_observed"])
        self.assertEqual(data["pci_candidates"], [])

    def test_unbound(self):
        data = self.probe()
        self.assertFalse(data["driver_observed"])
        self.assertFalse(data["pci_candidates"][0]["amdxdna_bound"])

    def test_node_validation(self):
        self.bind()
        for target, status in [(None, "missing"), ("/dev/zero", "device_number_unverified"),
                               (self.pci / "vendor", "not_character_device")]:
            if target:
                self.node.symlink_to(target)
            data = self.probe()
            self.assertEqual(data["pci_candidates"][0]["nodes"][str(self.node)], status)
            self.assertFalse(data["accessible_by_mode_and_acl"])
            if target:
                self.node.unlink()

    def test_permission_denied(self):
        with patch("preflight.os.access", return_value=False):
            self.assertEqual(preflight.access(Path("/dev/null"), "1:3"), "permission_denied")

    def test_inventory_and_contexts(self):
        self.bind()
        self.node.symlink_to("/dev/null")
        self.assertIn("vitisai", self.probe()["missing_evidence"])
        for name in ("xrt_coreutil", "xrt_driver_xdna", "onnxruntime",
                     "onnxruntime_providers_vitisai"):
            (self.root / f"lib{name}.so.1").touch()
        self.assertIsNone(self.probe(0)["contexts"])
        args = ("--models", self.root)
        (self.root / "v4_enc_ctx.onnx").touch()
        data = self.probe(1, *args)
        self.assertEqual(data["contexts"]["v4_enc_ctx.onnx"]["status"], "empty")
        self.assertIn("v4_ref4_ctx.onnx", data["missing_evidence"])
        for name in ("v4_enc_ctx.onnx", "v4_coarse_ctx.onnx", "v4_ref4_ctx.onnx"):
            (self.root / name).write_bytes(b"fixture")
        data = self.probe(0, *args)
        self.assertEqual(data["contexts"]["v4_enc_ctx.onnx"]["sha256"],
                         hashlib.sha256(b"fixture").hexdigest())
        self.assertEqual(data["provenance"], "unverified")
        self.assertEqual(data["provider_load"], "untested")


if __name__ == "__main__":
    unittest.main()
