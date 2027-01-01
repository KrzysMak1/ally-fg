"""Pinned actual backend request identity limitations, no device access."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES

HERE = Path(__file__).resolve().parent


def ordered(body, *markers):
    positions = [body.index(marker) for marker in markers]
    if positions != sorted(set(positions)):
        raise AssertionError(f"backend source order differs: {markers!r}")


@unittest.skipUnless(sdr.SOURCE and shutil.which("g++"), "requires pinned pristine source and GCC")
class DrmRequestCorrelationSource(unittest.TestCase):
    def test_exact_stock_cookie_and_feedback_limitations(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            sdr.prepare(root, PATCHES)
            drm = (Path(sdr.SOURCE) / "src/Backends/DRMBackend.cpp").read_text()
            self.assertFalse(any("src/Backends/DRMBackend.cpp" in (HERE / p).read_text() for p in PATCHES))
            ctx = drm[drm.index("struct DRMPresentCtx"):drm.index("extern gamescope::ConVar<bool> cv_composite_force")]
            self.assertEqual(" ".join(ctx.split()), "struct DRMPresentCtx { uint64_t ulPendingFlipCount = 0; };")
            flip = drm[drm.index("static void page_flip_handler("):drm.index("void flip_handler_thread_run(")]
            ordered(flip, "reinterpret_cast<DRMPresentCtx *>( data )", "m_uCompletedPresents = pCtx->ulPendingFlipCount",
                    "GetObjectId() != crtc_id", "m_VisibleFbIds.swap( g_DRM.m_QueuedFbIds )", "uPendingFlipCount--", "notify_all()")
            commit = drm[drm.index("int Commit( const FrameInfo_t *pFrameInfo )"):drm.index("// Backend Instantiator")]
            ordered(commit, "++drm->uPendingFlipCount", "m_QueuedFbIds.swap( drm->m_FbIdsInRequest )",
                    "m_uQueuedPresents++", "( m_uNextPresentCtx + 1 ) % 3", "drmModeAtomicCommit(",
                    "m_uQueuedPresents--", "drm->uPendingFlipCount.wait( uNewPendingFlipCount )")
            self.assertIn("ret != -EBUSY && ret != -EACCES", commit)
            self.assertIn("DRMPresentCtx m_PresentCtxs[3]", drm)
            self.assertIn(".page_flip_handler2 = page_flip_handler", drm)
            self.assertIn("drmHandleEvent( g_DRM.fd, &evctx )", drm)
            # Nested source remains a separate feedback-only mechanism.
            wl = (root / "src/Backends/WaylandBackend.cpp").read_text()
            present = wl[wl.index("int CWaylandConnector::Present("):wl.index("GamescopeScreenType CWaylandConnector::GetScreenType()")]
            ordered(present, "m_Planes[0].Present(", "m_Planes[i].Commit();", "wl_display_flush(")
            self.assertNotIn("drm_request_correlation.hpp", drm+wl)
            self.assertFalse(any("drm_request_correlation.hpp" in (HERE / p).read_text() for p in PATCHES))
            binary = root / "correlation"
            subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math", "-Wall", "-Wextra",
                            "-Wmisleading-indentation", "-Werror", "-pedantic",
                            str(HERE / "test_drm_request_correlation.cpp"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
