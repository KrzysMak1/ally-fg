"""Compile independent read-only acquire probe against actual pinned Timeline.h."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(sdr.SOURCE and shutil.which("g++"), "requires pinned pristine source and GCC")
class EarlyAcquireReadinessSource(unittest.TestCase):
    def test_pinned_acquire_query_and_release_lifetime(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            sdr.prepare(root, PATCHES)
            pristine = Path(sdr.SOURCE) / "src"
            timeline = (pristine / "Timeline.cpp").read_text()
            acquire = timeline[timeline.index("CTimelinePoint<Type>::CreateEventFd()"):]
            self.assertLess(acquire.index("drmSyncobjQuery("), acquire.index("ulSignalledPoint >= m_ulPoint"))
            destroy = timeline[timeline.index("CTimelinePoint<Type>::~CTimelinePoint()"):timeline.index("CTimelinePoint<Type>::Wait(")]
            self.assertIn("ShouldSignalOnDestruction()", destroy)
            self.assertIn("drmSyncobjTimelineSignal(", destroy)
            commit = (root / "src/commit.h").read_text()
            self.assertIn("std::shared_ptr<gamescope::CAcquireTimelinePoint> pAcquirePoint;", commit)
            self.assertIn("std::weak_ptr<gamescope::CReleaseTimelinePoint> allyFgReleasePoint;", commit)
            steam = (root / "src/steamcompmgr.cpp").read_text()
            self.assertIn("commit->allyFgReleasePoint.expired()", steam)
            self.assertIn("texture->allyFgSourceCommit != commit->commitID", steam)
            # Header is not included in, linked into or called from any
            # stock Stage0–9 patch. Even signalled status has PassReal only.
            self.assertFalse(any("early_acquire_readiness.hpp" in (HERE / patch).read_text() for patch in PATCHES))
            header = (HERE / "early_acquire_readiness.hpp").read_text()
            for forbidden in ("DRM_IOCTL_SYNCOBJ_TIMELINE_WAIT", "DRM_IOCTL_SYNCOBJ_TIMELINE_SIGNAL",
                              "allyFgReleasePoint.lock(", "QueueSubmit(", "WaitSemaphores(", "ToVkSemaphore("):
                self.assertNotIn(forbidden, header)
            cpp = HERE / "test_early_acquire_readiness.cpp"
            binary = root / "early-acquire"
            subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math", "-Wall", "-Wextra",
                            "-Wmisleading-indentation", "-Werror", "-pedantic", "-I", str(pristine),
                            str(cpp), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
