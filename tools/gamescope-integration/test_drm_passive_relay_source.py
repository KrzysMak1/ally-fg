"""Compile-disabled passive DRM overlay: stock unchanged, exact contexts."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES

HERE=Path(__file__).resolve().parent
MACRO="#ifdef ALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT"


def macro_off(source):
    # The standalone overlay adds top-level blocks with no nested #if.
    result=[];guard=False;old_branch=False
    for line in source.splitlines(keepends=True):
        if line.strip()==MACRO:
            assert not guard;guard=True;old_branch=False
        elif guard and line.strip()=="#else":
            assert not old_branch;old_branch=True
        elif guard and line.strip()=="#endif":
            guard=False;old_branch=False
        elif not guard or old_branch:
            result.append(line)
    assert not guard
    return "".join(result)


@unittest.skipUnless(sdr.SOURCE and shutil.which("g++"),"requires pinned pristine source and GCC")
class DrmPassiveRelaySource(unittest.TestCase):
    def test_exact_overlay_and_default_off_stock(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,PATCHES)
            pristine=(Path(sdr.SOURCE)/"src/Backends/DRMBackend.cpp").read_text()
            drm=root/"src/Backends/DRMBackend.cpp";drm.write_text(pristine)
            patch=HERE/"gamescope-drm-passive-correlation.patch"
            subprocess.run(["git","apply","--check",str(patch)],cwd=root,check=True)
            subprocess.run(["git","apply",str(patch)],cwd=root,check=True)
            modified=drm.read_text();self.assertEqual(macro_off(modified),pristine)
            for name in ("drm_passive_relay.hpp","drm_request_correlation.hpp"):
                self.assertEqual((root/"src/AllyFG"/name).read_bytes(),(HERE/name).read_bytes())
            # Exact actual callback, ioctl, lifecycle invalidation, and no
            # stock feedback/FB count/wait change, even when enabled.
            handler=modified[modified.index("static void page_flip_handler("):modified.index("void flip_handler_thread_run(")]
            self.assertLess(handler.index("pCtx->allyPassive.load(std::memory_order_acquire)"),handler.index("AllyDrmPassive::event("))
            self.assertLess(handler.index("AllyDrmPassive::event("),handler.index("m_uCompletedPresents = pCtx->ulPendingFlipCount"))
            body=modified[modified.index("int Commit( const FrameInfo_t *pFrameInfo )"):modified.index("// Backend Instantiator")]
            self.assertLess(body.index("m_FbIdsInRequest.front().get()"),body.index("m_QueuedFbIds.swap("))
            self.assertIn("std::atomic<void*> allyPassive{nullptr}",modified)
            self.assertLess(body.index("g_AllyDrmPassive.begin("),body.index("allyContext->stock.allyPassive.store(allyContext,std::memory_order_release)"))
            self.assertLess(body.index("allyContext->stock.allyPassive.store(allyContext,std::memory_order_release)"),body.index("allyContext?&allyContext->stock:"))
            self.assertLess(body.index("g_AllyDrmPassive.begin("),body.index("allyContext?&allyContext->stock:"))
            self.assertLess(body.index("allyContext?&allyContext->stock:"),body.index("g_AllyDrmPassive.ioctl_result("))
            self.assertLess(body.index("uPendingFlipCount.wait("),body.index("g_AllyDrmPassive.poll()"))
            self.assertIn("source.real.commit_id,allyFb,m_PresentCtxs[uCurrentPresentCtx]",body)
            self.assertIn("source.generation,source.revocation,source.real.commit_id,source.real.ready_ns,source.observed_serial",body)
            self.assertIn("DRM_MODE_ATOMIC_ALLOW_MODESET",body)
            self.assertGreaterEqual(modified.count("AllyDrmPassiveTransition allyTransition(g_AllyDrmConnectorEpoch)"),6)
            self.assertIn("g_AllyDrmPassive.begin_transition()",modified)
            self.assertIn("g_AllyDrmPassive.end_transition(counted)",modified)
            self.assertEqual(modified.count("AllyDrmPassiveTransition allyTransition(g_AllyDrmFdEpoch)"),2)
            self.assertFalse(any("gamescope-drm-passive-correlation.patch" in (HERE/p).read_text() for p in PATCHES))
            cpp=HERE/"test_drm_passive_relay.cpp";binary=root/"relay"
            subprocess.run(["g++","-std=c++23","-pthread","-fno-exceptions","-ffast-math","-Wall","-Wextra",
                            "-Wmisleading-indentation","-Werror","-pedantic",str(cpp),"-o",str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=10)

if __name__=="__main__":unittest.main()
