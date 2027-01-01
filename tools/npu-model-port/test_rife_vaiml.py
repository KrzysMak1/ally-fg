"""Exercise the real C option writer without opening ORT or loading a graph."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import native_rife_admit as a
import native_rife_stream as stream


class VaimlContract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_native_bytes_and_exclusive_create(self):
        exe = self.root / "writer"
        source = r'''
#define _POSIX_C_SOURCE 200809L
#include "rife_vaiml.h"
int main(int argc, char **argv) {
    char path[4096];
    if (argc != 3) return 2;
    return !rife_config(argv[1], rife_level(argv[2]), path, sizeof(path));
}
'''
        subprocess.run(["cc", "-std=c11", "-pedantic", "-Wall", "-Wextra", "-Werror",
                        "-I", str(Path(__file__).parent), "-x", "c", "-", "-o", exe],
                       input=source, text=True, check=True)
        for arg in ("--vaiml-level=0", "--vaiml-level=4", "--vaiml-level=2x", "2"):
            self.assertEqual(subprocess.run([exe, self.root, arg]).returncode, 1)
        for level in (1, 2, 3):
            root = self.root / str(level)
            root.mkdir()
            command = [exe, root, f"--vaiml-level={level}"]
            subprocess.run(command, check=True)
            path = root / "rife_vaiml.json"
            self.assertEqual(path.read_bytes(), a.vaiml_bytes(level))
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(subprocess.run(command).returncode, 1)
            self.assertFalse(a.profile_result(root, level)["compiler_options_effective_verified"])

    def test_wrong_profile_prevents_model_transport(self):
        (self.root / "rife_vaiml.json").write_bytes(a.vaiml_bytes(1))
        with patch.object(a, "marker") as marker, patch.object(a, "pinned_model") as model:
            child = Mock()
            with self.assertRaises(ValueError):
                a.supervise(child, self.root, Path("unused"), 10, level=2)
            self.assertEqual(marker.call_args_list[0].args[1], b"VAIML2\n")
            model.assert_not_called()

    def test_changed_during_compile_blocks_go(self):
        path = self.root / "rife_vaiml.json"
        path.write_bytes(a.vaiml_bytes(3))

        def change(root):
            path.write_bytes(a.vaiml_bytes(1))
            return {}

        with patch.object(a, "marker"), patch.object(a, "pinned_model", return_value=b"x"), \
             patch.object(a, "report_summary", side_effect=change), patch.object(a, "write_all") as write:
            with self.assertRaises(ValueError):
                stream.supervise(Mock(), self.root, Path("unused"), 5, 1, 1000, level=3)
            self.assertEqual(write.call_count, 2)
            self.assertNotIn(b"GO\n", [c.args[1] for c in write.call_args_list])
            with self.assertRaises(ValueError):
                a.profile_result(self.root, 3)

    def test_config_change_blocks_pair_ack(self):
        header = stream.HEADER.pack(b"RFR1", stream.OUTPUT_BYTES, 1, 2, 3, 4, 500)
        with patch.object(stream, "read_until", side_effect=[header, b"candidate"]), \
             patch.object(stream, "validate_candidate"), patch.object(stream, "profile_record"), \
             patch.object(a, "report_summary", return_value={}), patch.object(stream, "write_until") as write:
            with self.assertRaisesRegex(ValueError, "changed"):
                stream._run_pair_data(Mock(), self.root, {}, 1, 2, 3, 4, b"input", 500,
                                      verify=Mock(side_effect=ValueError("changed")))
            self.assertEqual(write.call_count, 2)

    def test_model_run_time_from_verified_window(self):
        path = self.root / "rife_1_2_test.json"
        path.write_text('[{"cat":"Session","name":"model_run","ph":"X","ts":5,"dur":42},'
                        '{"cat":"Node","name":"test_kernel_time","ph":"X","ts":6,"dur":12,'
                        '"args":{"provider":"VitisAIExecutionProvider"}}]')
        self.assertEqual(stream.profile_record(self.root, 1, 2)["ort_model_run_us"], 42)

    def test_default_and_invalid(self):
        self.assertEqual(a.profile_result(self.root, None), {})
        self.assertIsNone(a.profile_guard(None, self.root, None))
        for level in (True, "1", 0, 4, 2.0):
            with self.assertRaises(ValueError):
                a.vaiml_bytes(level)


if __name__ == "__main__":
    unittest.main()
