/* Compile actual Stage1 header against API-shaped core Vulkan mocks.
 * No game, Gamescope, DRM or real Vulkan execution. */
#include "AllyFG/stock_snapshot.hpp"
#include <cassert>
#include <cerrno>
#include <fcntl.h>
#include <iostream>
#include <type_traits>
#include <unordered_map>

using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;

namespace {
std::uintptr_t next_id=1;
template<class H> H handle() {
    auto id=++next_id;
    if constexpr (std::is_pointer_v<H>) return reinterpret_cast<H>(id);
    else return static_cast<H>(id);
}
VkDevice device=handle<VkDevice>();
VkPhysicalDevice physical=handle<VkPhysicalDevice>();
VkQueue queue=handle<VkQueue>();
VkCommandBuffer stock_raw=handle<VkCommandBuffer>();
VkImage image=handle<VkImage>();
int fake_sync_fd=-1;
std::unordered_map<VkDeviceMemory,std::array<std::uint8_t,64>> memory;
std::unordered_map<VkBuffer,VkDeviceMemory> buffer_memory;
unsigned copies=0,host_barriers=0,imported=0;
std::uint64_t acquire_counter=100;
bool backend_present=true;

VKAPI_ATTR VkResult VKAPI_CALL create_buffer(VkDevice,const VkBufferCreateInfo* info,
        const VkAllocationCallbacks*,VkBuffer* out) {
    assert(info->size==StockSnapshot::max_bytes&&info->usage==VK_BUFFER_USAGE_TRANSFER_DST_BIT);
    *out=handle<VkBuffer>();return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL destroy_buffer(VkDevice,VkBuffer b,const VkAllocationCallbacks*) {
    buffer_memory.erase(b);
}
VKAPI_ATTR void VKAPI_CALL buffer_requirements(VkDevice,VkBuffer,VkMemoryRequirements* out) {
    *out={StockSnapshot::max_bytes,16,1};
}
VKAPI_ATTR void VKAPI_CALL mem_props(VkPhysicalDevice,VkPhysicalDeviceMemoryProperties* out) {
    *out={};out->memoryTypeCount=1;
    out->memoryTypes[0].propertyFlags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
}
VKAPI_ATTR VkResult VKAPI_CALL alloc(VkDevice,const VkMemoryAllocateInfo* info,
        const VkAllocationCallbacks*,VkDeviceMemory* out) {
    assert(info->allocationSize==StockSnapshot::max_bytes&&info->memoryTypeIndex==0);
    *out=handle<VkDeviceMemory>();memory[*out]={};return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL free_mem(VkDevice,VkDeviceMemory m,const VkAllocationCallbacks*) {
    assert(memory.erase(m)==1);
}
VKAPI_ATTR VkResult VKAPI_CALL bind(VkDevice,VkBuffer b,VkDeviceMemory m,VkDeviceSize offset) {
    assert(offset==0);buffer_memory[b]=m;return VK_SUCCESS;
}
VKAPI_ATTR VkResult VKAPI_CALL map(VkDevice,VkDeviceMemory m,VkDeviceSize,VkDeviceSize,
        VkMemoryMapFlags,void** out) {
    *out=memory.at(m).data();return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL unmap(VkDevice,VkDeviceMemory m) {assert(memory.contains(m));}
VKAPI_ATTR VkResult VKAPI_CALL create_sem(VkDevice,const VkSemaphoreCreateInfo* ci,
        const VkAllocationCallbacks*,VkSemaphore* out) {
    auto* type=static_cast<const VkSemaphoreTypeCreateInfo*>(ci->pNext);
    assert(type&&type->semaphoreType==VK_SEMAPHORE_TYPE_TIMELINE);
    *out=handle<VkSemaphore>();return VK_SUCCESS;
}
VKAPI_ATTR VkResult VKAPI_CALL import_fd(VkDevice,const VkImportSemaphoreFdInfoKHR* info) {
    assert(info->fd>=0&&info->handleType==VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT);
    close(info->fd);++imported;return VK_SUCCESS; // fake driver consumes duplicated fd
}
VKAPI_ATTR VkResult VKAPI_CALL query_counter(VkDevice,VkSemaphore,uint64_t* value) {
    *value=acquire_counter;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL copy_image(VkCommandBuffer,VkImage src,VkImageLayout layout,VkBuffer dst,
        uint32_t count,const VkBufferImageCopy* copy) {
    assert(src==image&&layout==VK_IMAGE_LAYOUT_GENERAL&&count==1);
    assert(copy->imageExtent.width==4&&copy->imageExtent.height==4&&copy->bufferRowLength==0);
    memory.at(buffer_memory.at(dst)).fill(0x5a);++copies;
}
VKAPI_ATTR void VKAPI_CALL barrier(VkCommandBuffer,VkPipelineStageFlags src,VkPipelineStageFlags dst,
        VkDependencyFlags,uint32_t,const VkMemoryBarrier*,uint32_t count,const VkBufferMemoryBarrier* b,
        uint32_t,const VkImageMemoryBarrier*) {
    assert(src==VK_PIPELINE_STAGE_TRANSFER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT);
    assert(count==1&&b->size==64&&b->srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);
    ++host_barriers;
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL get_proc(VkDevice,const char* name) {
    if (std::string_view{name}=="vkCmdCopyImageToBuffer")
        return reinterpret_cast<PFN_vkVoidFunction>(copy_image);
    return nullptr;
}
} // namespace

CVulkanDevice g_device{};
VkDevice CVulkanDevice::device(){return ::device;}
VkPhysicalDevice CVulkanDevice::physDev(){return physical;}
VkQueue CVulkanDevice::queue(){return ::queue;}
uint32_t CVulkanDevice::queueFamily(){return 0;}
VulkanTimelineSemaphore_t::~VulkanTimelineSemaphore_t()=default;
VkQueue CVulkanCmdBuffer::queue(){return ::queue;}
uint32_t CVulkanCmdBuffer::queueFamily(){return 0;}
VkCommandBuffer CVulkanCmdBuffer::rawBuffer(){return stock_raw;}
void CVulkanCmdBuffer::AddDependency(std::shared_ptr<VulkanTimelineSemaphore_t> p,uint64_t point){
    assert(point==7);acquire=std::move(p);
}
void CVulkanCmdBuffer::AddReleasePoint(std::shared_ptr<gamescope::CReleaseTimelinePoint> p){release=std::move(p);}
void CVulkanCmdBuffer::prepareSrcImage(CVulkanTexture* texture){texture->queueFamily=0;}
void CVulkanCmdBuffer::insertBarrier(bool){}
uint32_t CVulkanTexture::width(){return 4;}
uint32_t CVulkanTexture::height(){return 4;}
uint32_t CVulkanTexture::depth(){return 1;}
uint32_t CVulkanTexture::contentWidth(){return 4;}
uint32_t CVulkanTexture::contentHeight(){return 4;}
VkFormat CVulkanTexture::format() const{return VK_FORMAT_B8G8R8A8_UNORM;}
bool CVulkanTexture::transferSrc() const{return true;}
bool CVulkanTexture::outputImage(){return false;}
bool CVulkanTexture::externalImage(){return true;}
bool CVulkanTexture::isYcbcr() const{return false;}
VkImage CVulkanTexture::vkImage(){return image;}
bool gamescope::CTimeline::IsValid() const{return true;}
int32_t gamescope::CTimeline::GetSyncobjFd() const{return fake_sync_fd;}
uint64_t gamescope::CAcquireTimelinePoint::GetPoint() const{return 7;}
std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline(){
    static auto t=std::make_shared<gamescope::CTimeline>();return t;
}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline() const{
    return const_cast<gamescope::CAcquireTimelinePoint*>(this)->GetTimeline();
}
void* CVulkanTexture::GetBackendFb(){return backend_present?this:nullptr;}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CReleaseTimelinePoint::GetTimeline() const{
    static auto t=std::make_shared<gamescope::CTimeline>();return t;
}

int main(){
    setenv("ALLYFG_SNAPSHOT_APPID","42",1);
    fake_sync_fd=open("/dev/null",O_RDONLY);assert(fake_sync_fd>=0);
    g_device.vk.GetDeviceProcAddr=get_proc;
    g_device.vk.GetSemaphoreCounterValue=query_counter;
    g_device.vk.CmdPipelineBarrier=barrier;
    g_device.vk.UnmapMemory=unmap;g_device.vk.DestroyBuffer=destroy_buffer;
    g_device.vk.FreeMemory=free_mem;g_device.vk.CreateSemaphore=create_sem;
    g_device.vk.ImportSemaphoreFdKHR=import_fd;g_device.vk.CreateBuffer=create_buffer;
    g_device.vk.GetBufferMemoryRequirements=buffer_requirements;
    g_device.vk.GetPhysicalDeviceMemoryProperties=mem_props;
    g_device.vk.AllocateMemory=alloc;g_device.vk.BindBufferMemory=bind;
    g_device.vk.MapMemory=map;
    auto* surface=reinterpret_cast<wlr_surface*>(0x1000);
    auto acquire=std::make_shared<gamescope::CAcquireTimelinePoint>();
    auto release=std::make_shared<gamescope::CReleaseTimelinePoint>();
    FrameInfo_t::Layer_t layer;
    layer.tex=std::make_shared<CVulkanTexture>();
    FrameInfo_t::AllyFgBase tag{42,10,1,surface,layer.tex.get(),acquire,release};
    layer.tex->allyFgSourceCommit=1;
    {
        StockSnapshot probe;assert(probe.init());
        CVulkanCmdBuffer cmd1,cmd2,cmd3;
        acquire_counter=6;assert(!probe.record(cmd1,tag,layer));
        acquire_counter=100;
        backend_present=false;assert(!probe.record(cmd1,tag,layer));
        backend_present=true;
        auto stale=tag;stale.release.reset();assert(!probe.record(cmd1,stale,layer));
        auto wrong=tag;wrong.texture=nullptr;assert(!probe.record(cmd1,wrong,layer));
        auto first=probe.record(cmd1,tag,layer);assert(first&&cmd1.allyFgTransferWait);
        std::weak_ptr<gamescope::CReleaseTimelinePoint> first_release=release;
        release.reset();assert(!first_release.expired()); // exact release tied to same stock command
        probe.submitted(*first,10);
        release=std::make_shared<gamescope::CReleaseTimelinePoint>();
        tag.release=release;tag.commit_id=2;
        // Recommit invalidates the old generation even while old release is retained.
        assert(!probe.record(cmd2,tag,layer));
        layer.tex->allyFgSourceCommit=2;
        auto second=probe.record(cmd2,tag,layer);assert(second&&cmd2.allyFgTransferWait);
        probe.submitted(*second,11);
        tag.commit_id=3;layer.tex->allyFgSourceCommit=3;assert(!probe.record(cmd3,tag,layer));
        assert(copies==2&&host_barriers==2&&!cmd3.allyFgTransferWait);
        probe.note_completed(9);probe.poll(42,10,surface);assert(probe.diagnostic_count()==0);
        // Actual stock command retires first; the capture pool retains no external references.
        cmd1.release.reset();cmd1.acquire.reset();assert(first_release.expired());
        probe.note_completed(10);probe.poll(42,10,surface);
        auto until=std::chrono::steady_clock::now()+2s;
        while (probe.diagnostic_count()==0) {
            assert(std::chrono::steady_clock::now()<until);std::this_thread::yield();
        }
        cmd2.release.reset();cmd2.acquire.reset();
        probe.note_completed(11);probe.poll(99,11,nullptr);
        assert(probe.diagnostic_count()==1); // wrong focus cannot publish
        assert(probe.shutdown());
    }
    assert(memory.empty());
    {
        StockSnapshot failed;
        assert(!failed.init(+[](pthread_t*,const pthread_attr_t*,void*(*)(void*),void*) noexcept ->int{return EAGAIN;}));
    }
    assert(memory.empty());close(fake_sync_fd);
    std::cout<<"PASS mocked stock snapshot: exact release, stock sequence, transfer barrier, two slots, focus rejection, startup failure\n";
}
