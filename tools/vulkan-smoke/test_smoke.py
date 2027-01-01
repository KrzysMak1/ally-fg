"""Integration tests requiring a compiled smoke executable and trusted shader build."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

BINARY = os.environ.get("ALLY_FG_SMOKE_BIN")
SHADERS = os.environ.get("ALLY_FG_SMOKE_SHADERS")


@unittest.skipUnless(BINARY and SHADERS, "set ALLY_FG_SMOKE_BIN and ALLY_FG_SMOKE_SHADERS")
class VulkanSmokeTest(unittest.TestCase):
    def run_smoke(self, path, env=None):
        return subprocess.run([BINARY, str(path)], text=True, capture_output=True,
                              env=env, timeout=60)

    def test_submits_all_original_shaders_and_checks_readback(self):
        result = self.run_smoke(SHADERS)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertNotIn("Validation Error", result.stdout + result.stderr)
        self.assertIn("PASS ps_copy frame A: 393216 pixels", result.stdout)
        self.assertIn("PASS ps_copy frame B: 393216 pixels", result.stdout)
        self.assertIn("PASS ps_downscale: 98304 pixels", result.stdout)
        for name in ("ps_extrap zero motion", "ps_extrap shifted",
                     "ps_dualpyr_4tap zero motion alpha 0", "ps_dualpyr_4tap zero motion alpha 0.5",
                     "ps_dualpyr_4tap zero motion alpha 1", "ps_dualpyr_4tap unequal logits",
                     "ps_dualpyr_4tap shifted B0",
                     "ps_dualpyr_4tap shifted A1"):
            self.assertIn(f"PASS {name}: 393216 pixels", result.stdout)

    def test_missing_shader_is_reported(self):
        with tempfile.TemporaryDirectory() as work:
            result = self.run_smoke(work)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("vs_main.spv", result.stderr)

    def test_invalid_spirv_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("vs_main.spv", "ps_copy.spv", "ps_downscale.spv", "ps_extrap.spv", "ps_dualpyr_4tap.spv"):
                shutil.copyfile(Path(SHADERS) / name, root / name)
            (root / "ps_copy.spv").write_bytes(b"not valid SPIR-V data")
            result = self.run_smoke(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SPIR-V", result.stderr)

    def assert_shader_mutation_fails(self, original, replacement, expected_case):
        repo = Path(__file__).resolve().parents[2]
        source = repo / "src/shaders_dualpyr.hlsl"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            changed = root / "changed.hlsl"
            text = source.read_text()
            self.assertIn(original, text)
            changed.write_text(text.replace(original, replacement, 1))
            output = root / "wrong-shaders"
            subprocess.run([sys.executable, str(repo / "tools/vulkan-shaders/compile_shaders.py"),
                            "--source", str(changed), "--output", str(output)],
                           check=True, capture_output=True, text=True)
            result = self.run_smoke(output)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(expected_case, result.stderr)
            self.assertIn("pixel mismatch", result.stderr)

    @unittest.skipUnless(all(shutil.which(x) for x in
                             ("glslangValidator", "spirv-val", "spirv-dis")),
                         "requires shader toolchain for mutation test")
    def test_valid_but_wrong_frame_selection_fails_pixel_comparison(self):
        self.assert_shader_mutation_fails("uMode == 2", "uMode == 1", "ps_copy frame A")

    @unittest.skipUnless(all(shutil.which(x) for x in
                             ("glslangValidator", "spirv-val", "spirv-dis")),
                         "requires shader toolchain for mutation test")
    def test_valid_but_reversed_extrapolation_fails_pixel_comparison(self):
        self.assert_shader_mutation_fails("(flA.xy * AB_UV_SCALE)", "(-flA.xy * AB_UV_SCALE)",
                                          "ps_extrap shifted")

    @unittest.skipUnless(all(shutil.which(x) for x in
                             ("glslangValidator", "spirv-val", "spirv-dis")),
                         "requires shader toolchain for mutation test")
    def test_valid_but_reversed_softmax_weights_fail_pixel_comparison(self):
        self.assert_shader_mutation_fails("min16float(SOFTMAX_TEMP)", "min16float(-SOFTMAX_TEMP)",
                                          "ps_dualpyr_4tap unequal logits")

    def test_no_driver_is_not_reported_as_pass(self):
        env = os.environ.copy()
        env["VK_DRIVER_FILES"] = "/no/such/vulkan-driver.json"
        env["VK_ICD_FILENAMES"] = "/no/such/vulkan-driver.json"
        result = self.run_smoke(SHADERS, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
