"""Exact pinned PLAN_ONLY + real private libwayland direct child, no Xwayland."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

from test_plan import build, HERE


class DirectPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        build(root)
        cls.binary = root / "direct-plan"
        cls.strict_binary = root / "direct-plan-strict"
        flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "wayland-client", "wayland-server"], text=True))
        for binary, extra in ((cls.binary, []), (cls.strict_binary, ["-DALLY_DIRECT_STRICT_BUILD"])):
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-pthread",
                            *extra, "-I", root, HERE / "test_private_direct_child_plan.c",
                            HERE / "private_wl_client_owner.c", *flags, "-o", binary], check=True)

    def verify(self, profile, fault):
        binary = self.strict_binary if profile == "--strict" else self.binary
        p = subprocess.run([binary, profile, str(fault)], capture_output=True, text=True, timeout=8)
        if p.returncode == 77 and profile == "--strict" and os.getenv("ALLYFG_REQUIRE_PATHNAME_TESTS") != "1":
            self.skipTest("actual pathname AF_UNIX creation denied; formatter-only is not strict qualification")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(f"case={fault} receipt-only, no Xwayland launch", p.stdout)

    def test_exact_receipt_after_real_dispatch(self):
        self.verify("--formatter-only", 0)

    def test_extra_receipt_rejected(self):
        self.verify("--formatter-only", 1)

    def test_short_receipt_rejected(self):
        self.verify("--formatter-only", 2)

    def test_missing_receipt_times_out(self):
        self.verify("--formatter-only", 3)

    def test_wrong_birth_rejected(self):
        self.verify("--formatter-only", 4)

    def test_retained_writer_no_eof_rejected(self):
        self.verify("--formatter-only", 5)

    def test_strict_actual_path_plan_and_child(self):
        self.verify("--strict", 0)


if __name__ == "__main__":
    unittest.main()
