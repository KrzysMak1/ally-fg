"""Stage6 captured-real composite feedback correlation, never a scheduler test."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr

HERE=Path(__file__).resolve().parent
PATCHES=sdr.PATCHES+("gamescope-stage6-composite-feedback-identity.patch",)
AVAILABLE=sdr.SOURCE and sdr.HAS_COMPILER and shutil.which("git")


# Re-run exact SDR + stock capture lifetime mocks with the new submitted()
# success result and all preceding corrected source changes applied.
@unittest.skipUnless(AVAILABLE,"requires pristine source and actual Vulkan headers")
class CompositeSdrRegression(sdr.RawSdrTest):
    patch_list=PATCHES


@unittest.skipUnless(AVAILABLE,"requires pristine source and actual Vulkan headers")
class CompositeFeedbackTest(unittest.TestCase):
    def test_exact_capture_output_and_feedback_token(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,PATCHES)
            render=(root/"src/rendervulkan.cpp").read_text()
            backend=(root/"src/Backends/WaylandBackend.cpp").read_text()
            self.assertLess(render.index("frameInfo->allyFgCompositePresent = {};"),render.index("downscale_record(*cmdBuffer"))
            i=render.index("uint64_t sequence = g_device.submit(std::move(cmdBuffer));",render.index("downscale_record(*cmdBuffer"))
            a=render.index("\tif ( allyDownscale )",i)
            b=render.index("\tif ( oTimingSlot )",a)
            submit=render[a:b]
            self.assertIn("const bool accepted = allyfg::gamescope_integration::downscale_submitted",submit)
            self.assertIn("allyDownscale->serial, sequence, compositeImage.get()",submit)
            self.assertLess(backend.index("vulkan_wait( *oCompositeResult, true )"),backend.index("auto identity = allyfg::gamescope_integration::composite_feedback_identity"))
            self.assertLess(backend.index("compositeLayer.tex = vulkan_get_last_output_image( false, false )"),backend.index("auto identity = allyfg::gamescope_integration::composite_feedback_identity"))
            self.assertIn("pFrameInfo->allyFgCompositePresent, *oCompositeResult, compositeLayer.tex.get()",backend)
            self.assertIn("m_Planes[0].Present( &compositeLayer, identity )",backend)
            self.assertIn("m_AllyPendingPresent = { allyFeedback, identity };",backend)
            self.assertIn("m_AllyPresentSlots.add( m_AllyPendingPresent.proxy, m_AllyPendingPresent.identity, *clock )",backend)
            self.assertEqual(backend.count('" stock_seq=%llu capture_serial=%llu"'),2)
            # Exact stock-submit branch compiled with mock declarations and
            # actual patched token helper. No invented backend capability.
            cpp=root/"association.cpp"
            cpp.write_text(r'''
#include "src/AllyFG/present_identity.hpp"
#include <cassert>
#include <memory>
using namespace allyfg::gamescope_integration;
struct Texture{};
struct Ticket{uint64_t serial;};
namespace allyfg::gamescope_integration {
    bool accepted=true;
    bool downscale_submitted(Ticket,uint64_t seq){return seq&&accepted;}
}
struct Backend{bool swapchain=false;bool UsesVulkanSwapchain(){return swapchain;}} backend;
Backend* GetBackend(){return &backend;}
enum { EOTF_Gamma22=0,EOTF_PQ=1 };
bool g_bOutputHDREnabled=false;unsigned g_uCompositeDebug=0,uOutputRotation=0;
struct FrameInfo {
    bool output8bpc=false;int outputEncodingEOTF=EOTF_Gamma22;
    CapturedCompositePresent allyFgCompositePresent{};
    struct {PresentIdentity identity;const void* texture;} allyFgPresent;
    struct {uint32_t app_id;uint64_t window_seq,commit_id;const void* texture;} allyFgBase;
    struct Layer {std::shared_ptr<Texture> tex;};
    struct Layers {Layer item;unsigned n=1;unsigned count(){return n;} Layer& get(unsigned){return item;}} layers;
};
void associate(FrameInfo* frameInfo,std::optional<Ticket> allyDownscale,uint64_t sequence,std::shared_ptr<Texture> compositeImage,bool increment=true,Texture* pOutputOverride=nullptr){
    frameInfo->allyFgCompositePresent={};
''' + submit + r'''
}
int main(){
    auto source=std::make_shared<Texture>(),out=std::make_shared<Texture>();
    FrameInfo f{};f.allyFgPresent={{42,11,101},source.get()};f.allyFgBase={42,11,101,source.get()};f.layers.item.tex=source;
    auto go=[&]{associate(&f,Ticket{7},33,out);return composite_feedback_identity(f.allyFgCompositePresent,33,out.get());};
    auto good=go();assert(good&&good.app==42&&good.window==11&&good.commit==101&&good.stock_sequence==33&&good.capture_serial==7);
    assert(!composite_feedback_identity(f.allyFgCompositePresent,34,out.get()));
    assert(!composite_feedback_identity(f.allyFgCompositePresent,33,source.get()));
    // Exact proxy table retains only numeric identity, not output ownership.
    IdentitySlots slots;int a,b;PresentIdentity direct{42,11,102};
    assert(slots.add(&a,good,1)&&slots.add(&b,direct,1));
    auto d=slots.take(&b);assert(d&&d->identity.commit==102&&!d->identity.stock_sequence&&!d->identity.capture_serial);
    auto c=slots.take(&a);assert(c&&c->identity.stock_sequence==33&&c->identity.capture_serial==7&&!slots.take(&a));
    PresentIdentity malformed{42,11,101,33,0};assert(!slots.add(&a,malformed,1));
    accepted=false;assert(!go());accepted=true;
    f.allyFgBase.commit_id=100;assert(!go());f.allyFgBase.commit_id=101;
    f.allyFgPresent.texture=out.get();assert(!go());f.allyFgPresent.texture=source.get();
    f.layers.n=2;assert(!go());f.layers.n=1;
    f.output8bpc=true;assert(!go());f.output8bpc=false;
    f.outputEncodingEOTF=EOTF_PQ;assert(!go());f.outputEncodingEOTF=EOTF_Gamma22;
    g_bOutputHDREnabled=true;assert(!go());g_bOutputHDREnabled=false;
    g_uCompositeDebug=1;assert(!go());g_uCompositeDebug=0;
    uOutputRotation=1;assert(!go());uOutputRotation=0;
    backend.swapchain=true;assert(!go());backend.swapchain=false;
    associate(&f,Ticket{7},33,out,false);assert(!f.allyFgCompositePresent.identity);
    associate(&f,Ticket{7},33,out,true,out.get());assert(!f.allyFgCompositePresent.identity);
    associate(&f,Ticket{7},33,source);assert(!f.allyFgCompositePresent.identity);
    associate(&f,Ticket{0},33,out);assert(!f.allyFgCompositePresent.identity);
    associate(&f,{},33,out);assert(!f.allyFgCompositePresent.identity);
    assert(go()); // Recovery never uses a previous same-call token.
}
''')
            sdr.compile_run(root,cpp)


if __name__=="__main__":unittest.main()
