"""Actual fixed neutral self-exec, never a live Xwayland launch."""
import os
from pathlib import Path
import subprocess
import signal
import tempfile
import unittest

from test_plan import build, HERE


class NeutralSpawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        build(root)  # checks the exact pinned blobs + patch
        cls.binary = root / "neutral-spawn"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        "-I", root, HERE / "neutral_spawn.c", "-o", cls.binary], check=True)

    def verify(self, profile, fault, ignored_sigchld=False):
        # Actual inherited SIG_IGN survives exec on Linux; test-only
        # preexec callback in this single-threaded neutral subprocess.
        prepare = (lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN)) if ignored_sigchld else None
        p = subprocess.run([self.binary, profile, str(fault)], capture_output=True,
                           text=True, timeout=8, preexec_fn=prepare)
        if p.returncode == 77 and profile == "--strict" and os.getenv("ALLYFG_REQUIRE_PATHNAME_TESTS") != "1":
            self.skipTest("actual pathname AF_UNIX creation denied; formatter-only does not qualify it")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        outcome = 1 if fault>=4 else fault
        self.assertIn(f"case={fault} outcome={outcome}, no Xwayland launch", p.stdout)

    def test_exact_formatter_and_actual_neutral_child(self):
        self.verify("--formatter-only", 0)

    def test_stale_duplicate_refused_before_fork(self):
        self.verify("--formatter-only", 1)

    def test_failed_exec_no_readiness(self):
        self.verify("--formatter-only", 2)

    def test_timeout_direct_child_reaped(self):
        self.verify("--formatter-only", 3)

    def test_unexpected_argv_refused(self):
        self.verify("--formatter-only", 4)

    def test_unexpected_env_refused(self):
        self.verify("--formatter-only", 5)

    def test_inherited_ignored_sigchld_still_retires_direct_child(self):
        self.verify("--formatter-only", 3, ignored_sigchld=True)

    def test_strict_actual_path_plan_and_child(self):
        self.verify("--strict", 0)


if __name__ == "__main__":
    unittest.main()
