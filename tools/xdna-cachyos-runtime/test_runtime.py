import hashlib
import json
import os
import stat
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import runtime


class HostTests(unittest.TestCase):
    def test_kernel_versions(self):
        for version in ("6.10.0", "6.14.2-cachyos", "7.0.0"):
            self.assertTrue(runtime.version_ok(version))
        for version in ("", "6.9.9", "unknown", "5.15.0"):
            self.assertFalse(runtime.version_ok(version))

    def test_fail_closed_missing_driver(self):
        with patch.object(runtime, "device_info", return_value=[]):
            result = runtime.preflight(release="6.14.2", machine="x86_64", os_name="Linux",
                                       which=lambda program: None)
        self.assertFalse(result["ready_for_vendor_validation"])
        self.assertIn("no user-accessible amdxdna character device", result["blockers"])
        self.assertFalse(result["npu_inference_verified"])

    def test_host_gate_distinguishes_permissions(self):
        for rw in (False, True):
            with self.subTest(rw=rw), patch.object(runtime, "device_info",
                    return_value=[dict(amdxdna=True, user_rw=rw)]):
                result = runtime.preflight(release="6.14.2", machine="x86_64", os_name="Linux",
                                           which=lambda program: "/fixture/" + program)
            self.assertEqual(result["ready_for_vendor_validation"], rw)
            self.assertFalse(result["npu_inference_verified"])

    def test_device_class_fixture(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            dev = root / "sys/class/accel/accel0/device"
            dev.mkdir(parents=True)
            (dev / "vendor").write_text("0x1022\n")
            (dev / "device").write_text("0x17f0\n")
            (dev / "revision").write_text("0x10\n")
            driver = root / "drivers/amdxdna"
            driver.mkdir(parents=True)
            (dev / "driver").symlink_to(driver)
            node = root / "dev/accel/accel0"
            node.parent.mkdir(parents=True)
            node.touch()  # A deliberately regular file must not pass.
            (dev.parent / "dev").write_text("261:0\n")
            row, = runtime.device_info(root, access=lambda *_: True)
            self.assertTrue(row["amdxdna"])
            self.assertFalse(row["character_device"])
            self.assertFalse(row["user_rw"])
            self.assertFalse(row["device_number_matches"])
            with patch.object(runtime, "node_identity", return_value=(True, "261:1", False)):
                access = Mock(return_value=True)
                row, = runtime.device_info(root, access=access)
                self.assertFalse(row["user_rw"])
                access.assert_not_called()
            (dev / "vendor").write_text("0x1002\n")
            row, = runtime.device_info(root, access=lambda *_: True)
            self.assertFalse(row["amdxdna"])

    def test_device_number_match(self):
        node = Mock()
        node.stat.return_value = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(261, 0))
        self.assertEqual(runtime.node_identity(node, "261:0"), (True, "261:0", True))
        for expected in (None, "", "malformed", "261:1", "260:0", "-1:0", "261:0:0"):
            self.assertEqual(runtime.node_identity(node, expected), (True, "261:0", False))
        node.stat.return_value.st_mode = stat.S_IFREG
        self.assertEqual(runtime.node_identity(node, "261:0"), (False, None, False))
        node.stat.side_effect = FileNotFoundError()
        self.assertEqual(runtime.node_identity(node, "261:0"), (False, None, False))


class AssetsTests(unittest.TestCase):
    def make_wheel(self, root, filename, package, marker=False):
        file = root / filename
        with zipfile.ZipFile(file, "w") as archive:
            archive.writestr("pkg.dist-info/METADATA", f"Name: {package}\nVersion: 1\n")
            archive.writestr("pkg.dist-info/WHEEL", "Wheel-Version: 1.0\nTag: cp312-cp312-linux_x86_64\n")
            if marker:
                archive.writestr("onnxruntime/capi/libonnxruntime_providers_vitisai.so", b"fixture")
        return file

    def manifest(self, root, file, kind="wheel", expected=None):
        manifest = root / "manifest.json"
        manifest.write_text(json.dumps({"release": runtime.RELEASE,
            "assets": [{"path": file.name, "kind": kind,
                        "sha256": expected or hashlib.sha256(file.read_bytes()).hexdigest()}]}))
        return manifest

    def test_verified_provider_candidate(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file = self.make_wheel(root, "amd.whl", "onnxruntime", marker=True)
            row, = runtime.assets(self.manifest(root, file))
            self.assertTrue(row["vitisai_payload_marker"])
            self.assertEqual(row["tags"], ["cp312-cp312-linux_x86_64"])

    def test_generic_cpu_wheel_refused(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file = self.make_wheel(root, "cpu.whl", "onnxruntime")
            verified = runtime.assets(self.manifest(root, file))
            self.assertFalse(verified[0]["vitisai_payload_marker"])
            with patch.object(runtime.sys, "version_info", (3, 12)):
                with self.assertRaisesRegex(ValueError, "VitisAI"):
                    runtime.create_venv(root / "new", verified)
            self.assertFalse((root / "new").exists())

    def test_generic_cpu_mixed_bundle_refused(self):
        with tempfile.TemporaryDirectory() as work:
            with patch.object(runtime.sys, "version_info", (3, 12)):
                with self.assertRaisesRegex(ValueError, "generic ONNX Runtime"):
                    runtime.create_venv(Path(work) / "new", [
                        {"kind":"wheel", "package":"onnxruntime-vitisai", "vitisai_payload_marker":True},
                        {"kind":"wheel", "package":"onnxruntime", "vitisai_payload_marker":False}])

    def test_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file = self.make_wheel(root, "amd.whl", "onnxruntime-vitisai")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                runtime.assets(self.manifest(root, file, expected="0"*64))

    def test_manifest_path_escape(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"release": runtime.RELEASE,
                "assets": [{"path": "../outside.whl", "kind": "wheel", "sha256": "0"*64}]}))
            with self.assertRaisesRegex(ValueError, "relative"):
                runtime.assets(manifest)


if __name__ == "__main__":
    unittest.main()
