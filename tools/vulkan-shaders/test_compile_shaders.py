"""Integration tests for the offline, real-HLSL shader build."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "compile_shaders.py"
SOURCE = HERE.parent.parent / "src/shaders_dualpyr.hlsl"
TOOLS = ("glslangValidator", "spirv-val", "spirv-dis")


@unittest.skipUnless(all(shutil.which(x) for x in TOOLS), "requires glslang and SPIRV-Tools")
class CompileShadersTest(unittest.TestCase):
    def run_build(self, out, source=SOURCE):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--source", str(source), "--output", str(out)],
            capture_output=True, text=True,
        )

    def test_builds_and_validates_actual_five_shaders(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "build"
            result = self.run_build(out)
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["source_sha256"], hashlib.sha256(SOURCE.read_bytes()).hexdigest())
            entries = {
                "vs_main": [],
                "ps_downscale": [0, 7],
                "ps_copy": [0, 1, 7, 8],
                "ps_extrap": [0, 1, 2, 5, 7, 8],
                "ps_dualpyr_4tap": list(range(9)),
            }
            self.assertEqual(set(manifest["modules"]), set(entries))
            for entry, bindings in entries.items():
                with self.subTest(entry=entry):
                    spv = out / (entry + ".spv")
                    self.assertEqual(spv.read_bytes()[:4], b"\x03\x02\x23\x07")
                    self.assertEqual(manifest["modules"][entry]["sha256"], hashlib.sha256(spv.read_bytes()).hexdigest())
                    self.assertEqual([x["binding"] for x in manifest["modules"][entry]["descriptors"]], bindings)
                    subprocess.run(["spirv-val", "--target-env", "vulkan1.1", str(spv)], check=True)
            self.assertEqual(manifest["params_size_bytes"], 320)

    def test_binding_drift_fails_without_publishing(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            changed = tmp / "changed.hlsl"
            changed.write_text(SOURCE.read_text().replace("register(t1)", "register(t9)", 1))
            out = tmp / "build"
            result = self.run_build(out, changed)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("descriptor contract", result.stderr)
            self.assertFalse(out.exists())

    def test_uniform_layout_drift_fails_without_publishing(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            changed = tmp / "changed.hlsl"
            changed.write_text(SOURCE.read_text().replace("float4 uGraph[16]", "float4 uGraph[17]"))
            out = tmp / "build"
            result = self.run_build(out, changed)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Params", result.stderr)
            self.assertFalse(out.exists())

    def test_existing_output_is_not_modified(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "build"
            out.mkdir()
            marker = out / "keep"
            marker.write_text("unchanged")
            result = self.run_build(out)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(list(out.iterdir()), [marker])
            self.assertEqual(marker.read_text(), "unchanged")


if __name__ == "__main__":
    unittest.main()
