"""Pinned source capability-only regression; no actual DMA-BUF, compositor or GPU."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SOURCE = os.environ.get("GAMESCOPE_SOURCE_DIR")
HEADERS = os.environ.get("ALLY_VULKAN_HEADERS", "/usr/include")
AVAILABLE = SOURCE and shutil.which("git") and shutil.which("g++") and (Path(HEADERS) / "vulkan/vulkan.h").is_file()


@unittest.skipUnless(AVAILABLE, "requires pinned pristine source, GCC, Git and actual Vulkan headers")
class Stage3SourceTest(unittest.TestCase):
    def test_exact_import_scope_and_stock_success_preserved(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            paths = ("steamcompmgr.cpp", "rendervulkan.cpp", "rendervulkan.hpp",
                     "commit.h", "Backends/WaylandBackend.cpp")
            for name in paths:
                dest = root / "src" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((Path(SOURCE) / "src" / name).read_bytes())
            for name in ("gamescope-stage0-observer.patch", "gamescope-stage1-stock-snapshot.patch",
                         "gamescope-stage2-wayland-identity.patch", "gamescope-stage3-raw-sample-capability.patch"):
                patch = HERE / name
                subprocess.run(["git", "apply", "--check", str(patch)], cwd=root, check=True)
                subprocess.run(["git", "apply", str(patch)], cwd=root, check=True)
            self.assertEqual((root / "src/AllyFG/raw_image_capability.hpp").read_bytes(),
                             (HERE / "raw_image_capability.hpp").read_bytes())
            # No stock lines removed: not even creation flags, fallback or error returns.
            self.assertFalse(any(line.startswith('-') and not line.startswith('---')
                                 for line in patch.read_text().splitlines()))
            text = (root / "src/rendervulkan.cpp").read_text()
            start = text.index("bool CVulkanTexture::BInit(")
            end = text.index("bool CVulkanTexture::BInitFromSwapchain", start)
            binit = text[start:end]
            def fragment(a, b):
                i = binit.rfind("\n", 0, binit.index(a)) + 1
                j = binit.rfind("\n", i, binit.index(b, i)) + 1
                return binit[i:j]
            reset = fragment("m_AllyRawSampleCapability.reset();", "m_pBackendFb =")
            select = fragment("// Raw UNORM view is the first successful CreateImageView", "if ( flags.bSampled )")
            finish = fragment("// All stock image, memory and view initialization", "m_bInitialized = true;")
            self.assertLess(binit.index("&m_srgbView);"), binit.index(select))
            self.assertLess(binit.index(select), binit.index("createInfo.format = DRMFormatToVulkan(drmFormat, true);"))
            self.assertLess(binit.index("g_device.vk.MapMemory"), binit.index(finish))
            self.assertIn("m_AllyRawSampleCapability.reset();", text[end:text.index("\n}\n", end)])
            # Compile the actual added native indentation and neighboring stock
            # branches with the pinned Meson flags and real Vulkan declarations.
            cpp = root / "exact.cpp"
            cpp.write_text(r'''
#include "src/AllyFG/raw_image_capability.hpp"
#include <cassert>
#include <cstring>
#include <map>
using namespace allyfg::gamescope_integration;
constexpr uint32_t DRM_FORMAT_ARGB8888 = 8;
constexpr uint64_t DRM_FORMAT_MOD_INVALID = UINT64_MAX;
static unsigned query_count=0;
static VkResult status=VK_SUCCESS;
static uint64_t actual=7;
static VKAPI_ATTR VkResult VKAPI_CALL query(VkDevice,VkImage,VkImageDrmFormatModifierPropertiesEXT* out){
    ++query_count;out->drmFormatModifier=actual;return status;
}
struct Device {
    struct {PFN_vkGetImageDrmFormatModifierPropertiesEXT GetImageDrmFormatModifierPropertiesEXT=query;} vk;
    VkDevice device(){return reinterpret_cast<VkDevice>(1);}
} g_device;
std::map<VkFormat,std::map<uint64_t,VkDrmFormatModifierPropertiesEXT>> DRMModifierProps;
struct Flags {bool bSampled=true,bStorage=false,bColorAttachment=false,bFlippable=false,bExportable=false,bOutputImage=false;};
struct DMA {uint32_t format=DRM_FORMAT_ARGB8888;uint64_t modifier=7;};
struct Texture {
    std::optional<RawSampleCapability> m_AllyRawSampleCapability;
    VkImage m_vkImage=reinterpret_cast<VkImage>(2);
    VkImageView m_srgbView=reinterpret_cast<VkImageView>(3);
    bool m_bInitialized=false;
    bool init(const DMA* pDMA,uint32_t drmFormat,Flags flags,void* pExistingImageToReuseMemory,
              VkImageCreateInfo imageInfo,VkImageViewCreateInfo createInfo,bool fail_later){
''' + reset + select + r'''
        if ( flags.bSampled )
        {
            createInfo.format=VK_FORMAT_B8G8R8A8_SRGB; // Stock switches raw to decoded view.
        }
        if(fail_later)return false;
''' + finish + r'''
        m_bInitialized=true;
        return true;
    }
};
int main(int argc,char** argv){
    assert(argc==2);bool enabled=std::strcmp(argv[1],"1")==0;
    Texture t;DMA dma;Flags flags;
    VkImageDrmFormatModifierExplicitCreateInfoEXT explicit_info{};
    explicit_info.sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_EXPLICIT_CREATE_INFO_EXT;
    explicit_info.drmFormatModifier=7;
    VkSubresourceLayout plane{};explicit_info.drmFormatModifierPlaneCount=1;explicit_info.pPlaneLayouts=&plane;
    VkImageCreateInfo ci{};
    ci.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;ci.pNext=&explicit_info;
    ci.imageType=VK_IMAGE_TYPE_2D;ci.format=VK_FORMAT_B8G8R8A8_UNORM;
    ci.extent={1920,1080,1};ci.mipLevels=ci.arrayLayers=1;ci.samples=VK_SAMPLE_COUNT_1_BIT;
    ci.tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT;ci.usage=VK_IMAGE_USAGE_SAMPLED_BIT;
    VkImageViewCreateInfo vi{};
    vi.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;vi.image=t.m_vkImage;
    vi.viewType=VK_IMAGE_VIEW_TYPE_2D;vi.format=ci.format;
    vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    auto& p=DRMModifierProps[ci.format][7];p.drmFormatModifier=7;p.drmFormatModifierPlaneCount=1;
    p.drmFormatModifierTilingFeatures=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    auto init=[&](bool fail=false){return t.init(&dma,dma.format,flags,nullptr,ci,vi,fail);};
    assert(!init(true));assert(!t.m_AllyRawSampleCapability&&query_count==0); // stock failure, no query
    status=VK_ERROR_FORMAT_NOT_SUPPORTED;
    assert(init());assert(t.m_bInitialized&&!t.m_AllyRawSampleCapability); // stock success despite query failure
    assert(query_count==unsigned(enabled));
    status=VK_SUCCESS;actual=8;
    assert(init());assert(!t.m_AllyRawSampleCapability&&query_count==2*unsigned(enabled));
    actual=7;
    assert(init());assert(bool(t.m_AllyRawSampleCapability)==enabled&&query_count==3*unsigned(enabled));
    if(enabled)assert(t.m_AllyRawSampleCapability->view_format==VK_FORMAT_B8G8R8A8_UNORM);
    ci.tiling=VK_IMAGE_TILING_OPTIMAL;assert(init());assert(!t.m_AllyRawSampleCapability&&query_count==3*unsigned(enabled));
    ci.tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT;dma.format=9;
    assert(init());assert(!t.m_AllyRawSampleCapability&&query_count==3*unsigned(enabled));
}
''')
            binary = root / "exact"
            subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math", "-Wall", "-Wextra",
                            "-Wmisleading-indentation", "-Werror", "-I", HEADERS, str(cpp), "-o", str(binary)], check=True)
            for value, expected in (("0", "0"), ("01", "0"), ("1", "1")):
                subprocess.run([str(binary), expected], env={**os.environ, "ALLYFG_RAW_IMAGE_CAPABILITY": value}, check=True)


if __name__ == "__main__":
    unittest.main()
