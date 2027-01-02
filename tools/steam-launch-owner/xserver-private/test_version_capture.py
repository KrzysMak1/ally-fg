"""Real neutral subprocess pipe cap/deadline only; never Xwayland/runuser."""
import signal
import sys
import unittest

import version_capture as probe


class CaptureTests(unittest.TestCase):
    def setUp(self):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)

    def invoke(self, source, seconds=2):
        return probe.capture([sys.executable, "-B", "-c", source], seconds)

    def test_exact_banner(self):
        source = "import os;os.write(1," + repr(b"\n".join(probe.EXPECTED) + b"\n") + ")"
        probe.validate(*self.invoke(source))

    def test_nonzero_and_wrong_banner_refused(self):
        code, data = self.invoke("print('wrong');raise SystemExit(4)")
        self.assertEqual(code, 4)
        with self.assertRaisesRegex(probe.Hold, "exit=4"):
            probe.validate(code, data)
        with self.assertRaisesRegex(probe.Hold, "banner mismatch"):
            probe.validate(*self.invoke("print('wrong')"))

    def test_oversized_real_pipe_retires_group(self):
        with self.assertRaisesRegex(probe.Hold, "exceeds cap"):
            self.invoke("import os,time;os.write(1,b'x'*16385);time.sleep(10)")

    def test_deadline_before_eof_and_after_eof(self):
        for source in ("import time;time.sleep(10)",
                       "import os,time;os.close(1);os.close(2);time.sleep(10)"):
            with self.assertRaisesRegex(probe.Hold, "deadline"):
                self.invoke(source, .2)


if __name__ == "__main__":
    unittest.main()
