"""Syntax-only compile of the actual stock-command stage-1 header against pinned API-shaped declarations.

This never runs a compositor and is not a full build. The source-lock tests
separately hash exact reviewed Valve inputs. Vulkan declarations come from
actual installed/extracted Vulkan SDK headers, not invented Vulkan types.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
HEADERS=os.environ.get("ALLY_VULKAN_HEADERS","/usr/include")
HAS_COMPILER=shutil.which("g++") and (Path(HEADERS)/"vulkan/vulkan.h").is_file()

RENDER=r'''
#pragma once
#include <vulkan/vulkan.h>
#include <cstdint>
#include <memory>
#include <vector>
#include "Timeline.h"
namespace gamescope { template<class T> using Rc=std::shared_ptr<T>; }
struct wlr_surface;
struct CVulkanDevice;
struct VulkanTimelineSemaphore_t {
    ~VulkanTimelineSemaphore_t();
    CVulkanDevice* pDevice=nullptr;
    VkSemaphore pVkSemaphore=VK_NULL_HANDLE;
};
class CVulkanTexture {
public:
    uint32_t width(); uint32_t height(); uint32_t depth();
    uint32_t contentWidth(); uint32_t contentHeight();
    VkFormat format() const; bool transferSrc() const; bool outputImage();
    bool externalImage(); bool isYcbcr() const; VkImage vkImage(); void* GetBackendFb();
    uint32_t queueFamily=VK_QUEUE_FAMILY_IGNORED;
    uint64_t allyFgSourceCommit=0;
};
class CVulkanCmdBuffer {
public:
    VkQueue queue(); uint32_t queueFamily(); VkCommandBuffer rawBuffer();
    void prepareSrcImage(CVulkanTexture*); void insertBarrier(bool flush=false);
    void AddDependency(std::shared_ptr<VulkanTimelineSemaphore_t>,uint64_t);
    void AddReleasePoint(std::shared_ptr<gamescope::CReleaseTimelinePoint>);
    bool allyFgTransferWait=false;
    std::shared_ptr<gamescope::CReleaseTimelinePoint> release;
    std::shared_ptr<VulkanTimelineSemaphore_t> acquire;
};
enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};
struct FrameInfo_t {
    struct AllyFgBase {
        uint32_t app_id=0;
        uint64_t window_seq=0,commit_id=0;
        const wlr_surface* surface=nullptr;
        const CVulkanTexture* texture=nullptr;
        std::weak_ptr<gamescope::CAcquireTimelinePoint> acquire;
        std::weak_ptr<gamescope::CReleaseTimelinePoint> release;
    } allyFgBase;
    struct Layer_t {
        gamescope::Rc<CVulkanTexture> tex;
        float opacity=1;
        int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;
    };
};
struct CVulkanDevice {
    VkDevice device(); VkPhysicalDevice physDev(); VkQueue queue();
    VkCommandPool commandPool(); uint32_t queueFamily();
    struct {
        PFN_vkGetDeviceProcAddr GetDeviceProcAddr;
        PFN_vkGetSemaphoreCounterValue GetSemaphoreCounterValue;
        PFN_vkResetFences ResetFences;
        PFN_vkAllocateCommandBuffers AllocateCommandBuffers;
        PFN_vkFreeCommandBuffers FreeCommandBuffers;
        PFN_vkBeginCommandBuffer BeginCommandBuffer;
        PFN_vkCmdPipelineBarrier CmdPipelineBarrier;
        PFN_vkEndCommandBuffer EndCommandBuffer;
        PFN_vkQueueSubmit QueueSubmit;
        PFN_vkWaitForFences WaitForFences;
        PFN_vkUnmapMemory UnmapMemory;
        PFN_vkDestroyBuffer DestroyBuffer;
        PFN_vkFreeMemory FreeMemory;
        PFN_vkCreateSemaphore CreateSemaphore;
        PFN_vkImportSemaphoreFdKHR ImportSemaphoreFdKHR;
        PFN_vkCreateBuffer CreateBuffer;
        PFN_vkGetBufferMemoryRequirements GetBufferMemoryRequirements;
        PFN_vkGetPhysicalDeviceMemoryProperties GetPhysicalDeviceMemoryProperties;
        PFN_vkAllocateMemory AllocateMemory;
        PFN_vkBindBufferMemory BindBufferMemory;
        PFN_vkMapMemory MapMemory;
        PFN_vkCreateFence CreateFence;
    } vk;
};
extern CVulkanDevice g_device;
'''

TIMELINE=r'''
#pragma once
#include <cstdint>
#include <memory>
#include <vector>
#include "Timeline.h"
namespace gamescope {
class CTimeline {
public:
    bool IsValid() const;
    int32_t GetSyncobjFd() const;
};
class CAcquireTimelinePoint {
public:
    uint64_t GetPoint() const;
    std::shared_ptr<CTimeline>& GetTimeline();
    const std::shared_ptr<CTimeline>& GetTimeline() const;
};
class CReleaseTimelinePoint {
public:
    const std::shared_ptr<CTimeline>& GetTimeline() const;
};
}
'''

COMMIT=r'''
#pragma once
#include "rendervulkan.hpp"
#include "Timeline.h"
#include <atomic>
enum GamescopeAppTextureColorspace { GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB };
struct commit_t {
    gamescope::Rc<CVulkanTexture> vulkanTex;
    std::shared_ptr<gamescope::CAcquireTimelinePoint> pAcquirePoint;
    uint64_t commitID=0,win_seq=0;
    uint32_t appID=0;
    bool done=false;
    std::atomic<bool> abandoned=false;
    wlr_surface* surf=nullptr;
    GamescopeAppTextureColorspace colorspace() const;
};
'''


@unittest.skipUnless(HAS_COMPILER,"requires g++ and Vulkan SDK headers (ALLY_VULKAN_HEADERS)")
class SnapshotHeaderTest(unittest.TestCase):
    def fixture_tree(self,work):
        root=Path(work)/"src"
        ally=root/"AllyFG"
        ally.mkdir(parents=True)
        for name in ("stock_snapshot.hpp","snapshot_slots.hpp","observer.hpp","latest_worker.hpp"):
            shutil.copyfile(HERE/name,ally/name)
        for filename,text in [("rendervulkan.hpp",RENDER),("Timeline.h",TIMELINE)]:
            (root/filename).write_text(text)
        return root

    def test_api_shaped_syntax(self):
        with tempfile.TemporaryDirectory() as work:
            root=self.fixture_tree(work)
            main=root/"test.cpp"
            main.write_text('#include "AllyFG/stock_snapshot.hpp"\nint main() { return 0; }\n')
            subprocess.run(["g++","-std=c++20","-fno-exceptions","-ffast-math","-pthread","-Wall","-Wextra","-Werror",
                            "-pedantic","-fsyntax-only","-I",HEADERS,str(main)],
                           check=True)

    def test_mocked_stock_submission_and_lifetime(self):
        with tempfile.TemporaryDirectory() as work:
            root=self.fixture_tree(work)
            main=root/"mock.cpp"
            shutil.copyfile(HERE/"test_stock_snapshot_mock.cpp",main)
            binary=Path(work)/"snapshot-mock"
            subprocess.run(["g++","-std=c++20","-fno-exceptions","-ffast-math","-pthread","-Wall","-Wextra","-Werror",
                            "-pedantic","-I",HEADERS,str(main),"-o",str(binary)],check=True)
            result=subprocess.run([str(binary)],capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertIn("PASS mocked stock snapshot",result.stdout)


if __name__=="__main__":
    unittest.main()
