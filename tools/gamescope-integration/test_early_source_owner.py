"""Apply to pristine Stage0–9 and exercise the exact borrowed call."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(sdr.SOURCE, "set GAMESCOPE_SOURCE_DIR to pristine pin")
class SourceOwner(unittest.TestCase):
    def test_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdr.prepare(root, PATCHES)
            src = root / "src"
            steam = src / "steamcompmgr.cpp"
            before = steam.read_text()
            subprocess.run(["git", "apply", "--unidiff-zero", str(HERE / "gamescope-early-source-owner.patch")],
                           cwd=root, check=True)
            after = steam.read_text()
            guard = "#ifdef ALLYFG_INSPECT_EARLY_SOURCE\n"
            import re
            self.assertEqual(re.sub(guard + r".*?#endif\n", "", after, flags=re.S), before)
            self.assertLess(after.index("inspect_source_owner("), after.index("pConnector->Present("))
            self.assertIn("pBackendFb->SetReleasePoint( reslistentry.pReleasePoint )", after)
            pin = Path(sdr.SOURCE) / "src"
            backend = (pin / "backend.cpp").read_text()
            self.assertIn("m_pReleasePoint = pReleasePoint;", backend)
            self.assertIn("m_pReleasePoint = nullptr;", backend)
            self.assertIn("drmSyncobjTimelineSignal(", (pin / "Timeline.cpp").read_text())
            owner = (HERE / "early_source_owner.hpp").read_text()
            for forbidden in ("release.lock(", "ToVkSemaphore(", "QueueSubmit", "EarlyCopyLease", "EarlyCopyTicket"):
                self.assertNotIn(forbidden, owner)
            vk = (src / "rendervulkan.cpp").read_text()
            for marker in ("state.needsImport ? externalQueue", "state.needsExport",
                           "vk.QueueSubmit( cmdBuffer->queue()", "DestroyImageView( g_device.device(), m_linearView"):
                self.assertIn(marker, vk)
            api = (src / "rendervulkan.hpp").read_text()
            base = api[api.index("struct AllyFgBase {"):api.index("} allyFgBase;")+len("} allyFgBase;")]
            call = after.split(guard)[-1].split("#endif")[0]
            # Real pinned timeline declarations and no-device timeline stubs.
            mock = (HERE / "test_early_acquire_readiness.cpp").read_text()
            mock = mock[:mock.index("int main()")].replace("early_acquire_readiness.hpp",
                                                          "rife_reduced_pair.hpp")
            mock = mock.replace("struct Texture {", """struct Texture {
    int image=1,view=2;
    int vkImage(){return image;}
    int linearView(){return view;}""")
            cpp = mock + """
#include "early_source_owner.hpp"
using CVulkanTexture=Texture;
using wlr_surface=void;
namespace allyfg::gamescope_integration { struct RawSdrEvidence {}; }
struct Frame { """ + base + """ };
int main(){
    auto lastCommit=std::make_shared<Commit>();
    auto& c=*lastCommit;
    int surface, connector;
    c.surf=&surface;
    auto timeline=std::make_shared<gamescope::CTimeline>(-1,31,nullptr);
    c.pAcquirePoint=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);
    auto release=std::make_shared<gamescope::CReleaseTimelinePoint>(timeline,21);
    c.allyFgReleasePoint=release;
    auto& tracker=rife_capture_epoch_tracker();
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto id=tracker.observe(source,7,900,1000);
    Frame frame{};
    Frame* frameInfo=&frame;
    struct Layer {std::shared_ptr<Texture> tex;} l{c.vulkanTex};
    Layer* layer=&l;
    auto& b=frame.allyFgBase;
    b={42,11,7,&surface,l.tex.get(),c.pAcquirePoint,release,{},id};
""" + call + """
    auto inspect=[&]{return inspect_source_owner(b,c,l.tex.get(),tracker);};
    assert(inspect()==SourceBlock::MissingBackendHandoff);
    assert(release.use_count()==1 && c.pAcquirePoint.use_count()==1);
    l.tex->view=0;assert(inspect()==SourceBlock::Image);l.tex->view=2;
    l.tex->allyFgSourceCommit++;assert(inspect()==SourceBlock::Image);l.tex->allyFgSourceCommit--;
    auto old=c.pAcquirePoint;
    c.pAcquirePoint=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);
    assert(inspect()==SourceBlock::Acquire);c.pAcquirePoint=old;
    auto other=std::make_shared<gamescope::CReleaseTimelinePoint>(timeline,21);
    b.release=other;assert(inspect()==SourceBlock::Release);
    b.release=release;release.reset();assert(inspect()==SourceBlock::Release);
    tracker.cancel();assert(inspect()==SourceBlock::Stale);
}
"""
            (root / "owner.cpp").write_text(cpp)
            subprocess.run(["g++", "-std=c++23", "-Wall", "-Wextra", "-Werror",
                            "-fno-exceptions", "-I", str(HERE), "-I", str(Path(sdr.SOURCE)/"src"),
                            str(root/"owner.cpp"), "-o", str(root/"owner")], check=True)
            subprocess.run([str(root/"owner")], check=True, timeout=10)
