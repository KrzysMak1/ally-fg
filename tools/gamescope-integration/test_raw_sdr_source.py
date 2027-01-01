"""Stage5 exact pinned SDR encoding mapping and corrected stock diagnostic mocks."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from test_stock_snapshot_api import RENDER, TIMELINE, HEADERS, HAS_COMPILER

HERE=Path(__file__).resolve().parent
SOURCE=os.environ.get("GAMESCOPE_SOURCE_DIR")
PATCHES=("gamescope-stage0-observer.patch","gamescope-stage1-stock-snapshot.patch",
         "gamescope-stage2-wayland-identity.patch","gamescope-stage3-raw-sample-capability.patch",
         "gamescope-stage4-stock-downscale.patch","gamescope-stage5-raw-sdr-admission.patch")


def prepare(root, patches=PATCHES):
    for name in ("steamcompmgr.cpp","rendervulkan.cpp","rendervulkan.hpp","commit.h","commit.cpp","meson.build","Backends/WaylandBackend.cpp"):
        dest=root/"src"/name;dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes((Path(SOURCE)/"src"/name).read_bytes())
    for name in patches:
        subprocess.run(["git","apply","--check",str(HERE/name)],cwd=root,check=True)
        subprocess.run(["git","apply",str(HERE/name)],cwd=root,check=True)
    assert (root/"src/AllyFG/raw_sdr_admission.hpp").read_bytes()==(HERE/"raw_sdr_admission.hpp").read_bytes()


def compile_run(root,cpp,thread=False):
    binary=root/(cpp.stem+"-test")
    subprocess.run(["g++","-std=c++23","-fno-exceptions","-ffast-math","-Wall","-Wextra","-Wmisleading-indentation","-Werror",
                    *( ["-pthread"] if thread else []),"-I",HEADERS,str(cpp),"-o",str(binary)],check=True)
    subprocess.run([str(binary)],check=True,timeout=10)


@unittest.skipUnless(SOURCE and HAS_COMPILER and shutil.which("git"),"requires pinned pristine source and actual Vulkan headers")
class RawSdrTest(unittest.TestCase):
    patch_list=PATCHES
    def test_exact_pinned_commit_mapping_and_admission(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);prepare(root,self.patch_list)
            render=(root/"src/rendervulkan.hpp").read_text()
            commit_h=(root/"src/commit.h").read_text()
            commit_cpp=(root/"src/commit.cpp").read_text()
            steam=(root/"src/steamcompmgr.cpp").read_text()
            # Exact stock mapping and GetTexture branch, not reconstructed logic.
            mapping=render[render.index("inline VkFormat ToSrgbVulkanFormat"):render.index("class CVulkanTexture :")]
            source_method=commit_h[commit_h.index("allyfg::gamescope_integration::RawSdrEvidence AllyRawSourceColor"):commit_h.index("// For waitable:")]
            get_texture=commit_h[commit_h.index("gamescope::Rc<CVulkanTexture> GetTexture"):commit_h.index("uint64_t commitID = 0;")]
            colorspace=commit_cpp[commit_cpp.index("GamescopeAppTextureColorspace commit_t::colorspace()"):commit_cpp.index("int commit_t::GetFD()")]
            self.assertIn("lastCommit->AllyRawSourceColor()",steam)
            self.assertIn("pAllyCommit->colorspace() == GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR",steam)
            self.assertIn("pAllyCommit->AllyRawSourceColor()",steam)
            rcpp=(root/"src/rendervulkan.cpp").read_text()
            self.assertIn("m_useSrgb[i] ? m_boundTextures[i]->srgbView() : m_boundTextures[i]->linearView()",rcpp)
            self.assertIn("setTextureSrgb(i, layer->colorspace != GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR)",rcpp)
            cpp=root/"color.cpp"
            cpp.write_text(r'''
#include "src/AllyFG/raw_sdr_admission.hpp"
#include <cassert>
#include <memory>
enum GamescopeAppTextureColorspace { GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR, GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB,
    GAMESCOPE_APP_TEXTURE_COLORSPACE_SCRGB, GAMESCOPE_APP_TEXTURE_COLORSPACE_HDR10_PQ };
enum class GamescopeUpscaleFilter { Default }; enum class GamescopeUpscaleScaler { Default };
struct CVulkanTexture { VkFormat f=VK_FORMAT_B8G8R8A8_UNORM; VkFormat format() const{return f;} };
namespace gamescope { template<class T> using Rc=std::shared_ptr<T>; }
uint32_t g_nOutputWidth=1920,g_nOutputHeight=1080;
struct UpscaledTexture_t { GamescopeUpscaleFilter eFilter{};GamescopeUpscaleScaler eScaler{};
    uint32_t uOutputWidth=0,uOutputHeight=0;gamescope::Rc<CVulkanTexture> pTexture;
    VkColorSpaceKHR colorspace=VK_COLOR_SPACE_SRGB_NONLINEAR_KHR; };
struct Feedback { VkColorSpaceKHR vk_colorspace;std::shared_ptr<int> hdr_metadata_blob; };
''' + mapping + r'''
struct commit_t {
    gamescope::Rc<CVulkanTexture> vulkanTex=std::make_shared<CVulkanTexture>();
    std::optional<UpscaledTexture_t> upscaledTexture;
    std::optional<Feedback> feedback;
    GamescopeAppTextureColorspace colorspace() const;
''' + source_method + get_texture + r'''
};
''' + colorspace + r'''
using namespace allyfg::gamescope_integration;
int main(){
    commit_t c; GamescopeAppTextureColorspace layer{};
    auto admit=[&]{auto tex=c.GetTexture(GamescopeUpscaleFilter::Default,GamescopeUpscaleScaler::Default,layer);
        assert(tex==c.vulkanTex);return raw_sdr_admitted(tex->format(),layer==GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR,c.AllyRawSourceColor());};
    assert(admit()&&c.AllyRawSourceColor().origin==RawColorOrigin::StockDefault);
    // Old stock capture gate was unreachable for both actual standard SDR cases.
    assert(c.colorspace()==GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR&&c.colorspace()!=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB);
    c.feedback=Feedback{VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,{}};
    assert(admit()&&c.AllyRawSourceColor().origin==RawColorOrigin::Swapchain);
    for(auto cs:{VK_COLOR_SPACE_HDR10_ST2084_EXT,VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT,VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT,VK_COLOR_SPACE_MAX_ENUM_KHR}){
        c.feedback->vk_colorspace=cs;assert(!admit());
    }
    c.feedback->vk_colorspace=VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;c.feedback->hdr_metadata_blob=std::make_shared<int>(1);assert(!admit());
    c.feedback->hdr_metadata_blob.reset();c.vulkanTex->f=VK_FORMAT_R8G8B8A8_UNORM;assert(!admit());
    assert(!raw_sdr_admitted(VK_FORMAT_B8G8R8A8_UNORM,true,{}));
    assert(!raw_sdr_admitted(VK_FORMAT_B8G8R8A8_UNORM,false,c.AllyRawSourceColor()));
}
''')
            compile_run(root,cpp)

    def test_actual_corrected_stage1_and_stage4_headers(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);prepare(root,self.patch_list);mock=root/"mock";mock.mkdir()
            shutil.copytree(root/"src/AllyFG",mock/"AllyFG")
            extra_functions="".join(f"        PFN_vk{n} {n};\n" for n in (
                "GetPhysicalDeviceProperties","GetPhysicalDeviceQueueFamilyProperties","CreateShaderModule",
                "CreateComputePipelines","DestroyPipeline","CreateDescriptorSetLayout","DestroyDescriptorSetLayout",
                "CreatePipelineLayout","DestroyPipelineLayout","CreateDescriptorPool","DestroyDescriptorPool",
                "AllocateDescriptorSets","UpdateDescriptorSets","CreateSampler","DestroySampler","DestroySemaphore",
                "CmdBindPipeline","CmdBindDescriptorSets","CmdDispatch"))
            render=RENDER.replace('#include "Timeline.h"','#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"\n#include "AllyFG/raw_sdr_admission.hpp"')
            render=render.replace("VkImage vkImage(); void* GetBackendFb();","""VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
            render=render.replace("        PFN_vkMapMemory MapMemory;",extra_functions+"        PFN_vkMapMemory MapMemory;")
            render=render.replace("enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};","enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR=0,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};")
            render=render.replace("std::weak_ptr<gamescope::CReleaseTimelinePoint> release;","std::weak_ptr<gamescope::CReleaseTimelinePoint> release;\n        allyfg::gamescope_integration::RawSdrEvidence color{};")
            render=render.replace("int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;","int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;\n        std::shared_ptr<int> hdr_metadata_blob{};")
            (mock/"rendervulkan.hpp").write_text(render);(mock/"Timeline.h").write_text(TIMELINE)
            # Stage1 old lifecycle test against the actual corrected header,
            # with source evidence populated and explicit negative cases.
            s=(HERE/"test_stock_snapshot_mock.cpp").read_text().replace("surface,layer.tex.get(),acquire,release};","surface,layer.tex.get(),acquire,release,raw_source_color({},false)};")
            s=s.replace("auto first=probe.record(cmd1,tag,layer);",'''tag.color=raw_source_color(VK_COLOR_SPACE_HDR10_ST2084_EXT,false);assert(!probe.record(cmd1,tag,layer));
        tag.color=raw_source_color(VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT,false);assert(!probe.record(cmd1,tag,layer));
        tag.color=raw_source_color({},true);assert(!probe.record(cmd1,tag,layer));
        tag.color=raw_source_color({},false);layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;assert(!probe.record(cmd1,tag,layer));
        layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;layer.hdr_metadata_blob=std::make_shared<int>(1);assert(!probe.record(cmd1,tag,layer));
        layer.hdr_metadata_blob.reset();
        auto first=probe.record(cmd1,tag,layer);''')
            cpp=mock/"native.cpp";cpp.write_text(s);compile_run(mock,cpp,thread=True)
            # Stage4 same existing lifetime test with its real raw proof and
            # exact source evidence captured from stock's SDR color contract.
            s=(HERE/"test_stock_downscale_mock.cpp").read_text().replace("surface,tex.get(),acq,rel};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB};","surface,tex.get(),acq,rel,raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false)};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR};")
            s=s.replace("counter=6;assert(!x.record(a,tag,layer));",'''tag.color=raw_source_color(VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT,false);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color(VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT,false);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color({},true);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false);layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;assert(!x.record(a,tag,layer));
    layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;layer.hdr_metadata_blob=std::make_shared<int>(1);assert(!x.record(a,tag,layer));
    layer.hdr_metadata_blob.reset();assert(imports==0);
    counter=6;assert(!x.record(a,tag,layer));''')
            cpp=mock/"compute.cpp";cpp.write_text(s);compile_run(mock,cpp,thread=True)


if __name__=="__main__":unittest.main()
