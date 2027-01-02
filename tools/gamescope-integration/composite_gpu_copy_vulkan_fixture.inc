// Exact stock command methods are inserted by verify_composite_copy_vulkan.py.
// Actual CPU Vulkan driver, synthetic internal images only; no external queue.
#include "rc.h"
#include <vulkan/vulkan.h>
#include <cassert>
#include <span>
#include <vector>
#include <unordered_map>
#include <cstring>
#include <cstdio>
#include "composite_gpu_copy_stamp.hpp"
#define OK(x) assert((x)==VK_SUCCESS)
#define INIT(t,n,s) t n{};n.sType=s
struct CVulkanDevice {
    VkDevice device{};VkPhysicalDeviceMemoryProperties mem{};
    bool supportsModifiers(){return false;}
    struct {
        PFN_vkCmdCopyImage CmdCopyImage=vkCmdCopyImage;
        PFN_vkCmdCopyBufferToImage CmdCopyBufferToImage=vkCmdCopyBufferToImage;
        PFN_vkCmdPipelineBarrier CmdPipelineBarrier=vkCmdPipelineBarrier;
    } vk;
    uint32_t type(uint32_t bits,VkMemoryPropertyFlags req)const{
        for(uint32_t i=0;i<mem.memoryTypeCount;++i)
            if((bits&(1u<<i))&&(mem.memoryTypes[i].propertyFlags&req)==req)return i;
        assert(false);return 0;
    }
} g_device;
struct Backend {VkImageLayout GetPresentLayout(){return VK_IMAGE_LAYOUT_GENERAL;}};
Backend* GetBackend(){static Backend b;return &b;}
class CVulkanTexture:public gamescope::RcObjectOverridable {
    VkImage image_{};VkDeviceMemory memory_{};uint32_t w_,h_;bool output_;
public:
    uint32_t queueFamily=VK_QUEUE_FAMILY_IGNORED;
    CVulkanTexture(uint32_t w,uint32_t h,bool output):w_(w),h_(h),output_(output){
        INIT(VkImageCreateInfo,ci,VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO);
        ci.imageType=VK_IMAGE_TYPE_2D;ci.format=format();ci.extent={w,h,1};ci.mipLevels=ci.arrayLayers=1;
        ci.samples=VK_SAMPLE_COUNT_1_BIT;ci.tiling=VK_IMAGE_TILING_OPTIMAL;
        ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;ci.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT;
        OK(vkCreateImage(g_device.device,&ci,nullptr,&image_));
        VkMemoryRequirements mr{};vkGetImageMemoryRequirements(g_device.device,image_,&mr);
        assert(mr.size>=VkDeviceSize(w)*h*4&&mr.size<=allyfg::gamescope_integration::composite_gpu_copy_allocation_cap&&mr.alignment);
        INIT(VkMemoryAllocateInfo,ma,VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO);
        ma.allocationSize=mr.size;ma.memoryTypeIndex=g_device.type(mr.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        OK(vkAllocateMemory(g_device.device,&ma,nullptr,&memory_));OK(vkBindImageMemory(g_device.device,image_,memory_,0));
    }
    ~CVulkanTexture(){vkDestroyImage(g_device.device,image_,nullptr);vkFreeMemory(g_device.device,memory_,nullptr);}
    uint32_t width(){return w_;}uint32_t height(){return h_;}uint32_t depth(){return 1;}
    VkFormat format(){return VK_FORMAT_B8G8R8A8_UNORM;}
    VkImage vkImage(){return image_;}bool outputImage(){return output_;}bool externalImage(){return false;}
};
// TEXTURE_STATE
class CVulkanCmdBuffer {
    CVulkanDevice* m_device=&g_device;VkCommandBuffer m_cmdBuffer;
    uint32_t m_queueFamily;std::unordered_map<CVulkanTexture*,TextureState> m_textureState;
    std::vector<gamescope::Rc<CVulkanTexture>> m_textureRefs;
public:
    CVulkanCmdBuffer(VkCommandBuffer cmd,uint32_t family):m_cmdBuffer(cmd),m_queueFamily(family){}
    void copyImage(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>);
    void copyImageRegions(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>,std::span<const VkImageCopy>);
    void copyBufferToImage(VkBuffer,VkDeviceSize,uint32_t,gamescope::Rc<CVulkanTexture>);
    void prepareSrcImage(CVulkanTexture*);void prepareDestImage(CVulkanTexture*);void discardImage(CVulkanTexture*);void markDirty(CVulkanTexture*);void insertBarrier(bool flush=false);
    void readback(const gamescope::Rc<CVulkanTexture>& src,VkBuffer dst){
        prepareSrcImage(src.get());insertBarrier();VkBufferImageCopy copy{};
        copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={src->width(),src->height(),1};
        vkCmdCopyImageToBuffer(m_cmdBuffer,src->vkImage(),VK_IMAGE_LAYOUT_GENERAL,dst,1,&copy);
        m_textureRefs.emplace_back(src);
    }
    void reset_after_fence(){OK(vkResetCommandBuffer(m_cmdBuffer,0));m_textureState.clear();m_textureRefs.clear();}
};
// COPY_METHODS
struct Buffer {
    VkBuffer buffer{};VkDeviceMemory memory{};void* map{};
    Buffer(VkDeviceSize bytes,VkBufferUsageFlags usage){
        INIT(VkBufferCreateInfo,ci,VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO);ci.size=bytes;ci.usage=usage;ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        OK(vkCreateBuffer(g_device.device,&ci,nullptr,&buffer));VkMemoryRequirements mr{};vkGetBufferMemoryRequirements(g_device.device,buffer,&mr);
        INIT(VkMemoryAllocateInfo,ma,VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO);ma.allocationSize=mr.size;
        ma.memoryTypeIndex=g_device.type(mr.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        OK(vkAllocateMemory(g_device.device,&ma,nullptr,&memory));OK(vkBindBufferMemory(g_device.device,buffer,memory,0));OK(vkMapMemory(g_device.device,memory,0,bytes,0,&map));
    }
    ~Buffer(){vkUnmapMemory(g_device.device,memory);vkDestroyBuffer(g_device.device,buffer,nullptr);vkFreeMemory(g_device.device,memory,nullptr);}
};
int main(){
    uint32_t layer_count=0;OK(vkEnumerateInstanceLayerProperties(&layer_count,nullptr));assert(layer_count&&layer_count<=128);
    std::vector<VkLayerProperties> layers(layer_count);OK(vkEnumerateInstanceLayerProperties(&layer_count,layers.data()));
    const char* layer="VK_LAYER_KHRONOS_validation";bool validation=false;
    for(const auto& prop:layers)validation|=std::strcmp(prop.layerName,layer)==0;
    assert(validation);
    INIT(VkApplicationInfo,app,VK_STRUCTURE_TYPE_APPLICATION_INFO);app.apiVersion=VK_API_VERSION_1_1;
    INIT(VkValidationFeaturesEXT,vf,VK_STRUCTURE_TYPE_VALIDATION_FEATURES_EXT);
    VkValidationFeatureEnableEXT sync=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT;vf.enabledValidationFeatureCount=1;vf.pEnabledValidationFeatures=&sync;
    INIT(VkInstanceCreateInfo,ici,VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO);ici.pApplicationInfo=&app;ici.enabledLayerCount=1;ici.ppEnabledLayerNames=&layer;ici.pNext=&vf;VkInstance instance{};OK(vkCreateInstance(&ici,nullptr,&instance));
    uint32_t n=0;OK(vkEnumeratePhysicalDevices(instance,&n,nullptr));assert(n&&n<=16);
    std::vector<VkPhysicalDevice> phys(n);OK(vkEnumeratePhysicalDevices(instance,&n,phys.data()));VkPhysicalDevice physical{};
    for(auto p:phys){VkPhysicalDeviceProperties prop{};vkGetPhysicalDeviceProperties(p,&prop);if(prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU){physical=p;printf("CPU Vulkan: %s\n",prop.deviceName);break;}}
    assert(physical);uint32_t qn=0;vkGetPhysicalDeviceQueueFamilyProperties(physical,&qn,nullptr);assert(qn&&qn<=64);
    std::vector<VkQueueFamilyProperties> props(qn);vkGetPhysicalDeviceQueueFamilyProperties(physical,&qn,props.data());
    uint32_t family=0;while(family<qn&&!(props[family].queueFlags&VK_QUEUE_GRAPHICS_BIT))++family;assert(family<qn);
    float priority=1;INIT(VkDeviceQueueCreateInfo,qci,VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO);qci.queueFamilyIndex=family;qci.queueCount=1;qci.pQueuePriorities=&priority;
    INIT(VkDeviceCreateInfo,dci,VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO);dci.queueCreateInfoCount=1;dci.pQueueCreateInfos=&qci;
    OK(vkCreateDevice(physical,&dci,nullptr,&g_device.device));vkGetPhysicalDeviceMemoryProperties(physical,&g_device.mem);
    VkQueue queue{};vkGetDeviceQueue(g_device.device,family,0,&queue);
    INIT(VkCommandPoolCreateInfo,pci,VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO);pci.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;pci.queueFamilyIndex=family;
    VkCommandPool pool{};OK(vkCreateCommandPool(g_device.device,&pci,nullptr,&pool));
    INIT(VkCommandBufferAllocateInfo,cai,VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO);cai.commandPool=pool;cai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;cai.commandBufferCount=1;
    VkCommandBuffer cmd{};OK(vkAllocateCommandBuffers(g_device.device,&cai,&cmd));CVulkanCmdBuffer stock(cmd,family);
    INIT(VkFenceCreateInfo,fci,VK_STRUCTURE_TYPE_FENCE_CREATE_INFO);VkFence fence{};OK(vkCreateFence(g_device.device,&fci,nullptr,&fence));
    unsigned pairs=0;uint64_t total=0;
    for(const auto& dims:{std::pair{4u,2u},std::pair{257u,129u},std::pair{1920u,1080u}}){
        auto [w,h]=dims;VkDeviceSize bytes=VkDeviceSize(w)*h*4;
        Buffer upload(bytes,VK_BUFFER_USAGE_TRANSFER_SRC_BIT),download(bytes,VK_BUFFER_USAGE_TRANSFER_DST_BIT);
        gamescope::Rc<CVulkanTexture> output=new CVulkanTexture(w,h,true);
        gamescope::Rc<CVulkanTexture> slots[2]={new CVulkanTexture(w,h,false),new CVulkanTexture(w,h,false)};
        for(unsigned i=0;i<4;++i){
            auto& dst=slots[i%2];assert(dst->GetRefCount()==1&&output->GetRefCount()==1);
            auto* in=static_cast<uint8_t*>(upload.map);for(size_t j=0;j<bytes;++j)in[j]=uint8_t((j*37u)^(j>>9)^(i*91u));
            std::memset(download.map,0xf3,bytes);
            INIT(VkCommandBufferBeginInfo,bi,VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO);OK(vkBeginCommandBuffer(cmd,&bi));
            // Synthetic stock output producer. Actual stock transfer-write state,
            // not a real compositor dispatch or an app/foreign image.
            stock.copyBufferToImage(upload.buffer,0,0,output);
            stock.copyImage(output,dst);
            stock.readback(dst,download.buffer);
            stock.insertBarrier(true);
            INIT(VkMemoryBarrier,bar,VK_STRUCTURE_TYPE_MEMORY_BARRIER);bar.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;bar.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&bar,0,nullptr,0,nullptr);
            OK(vkEndCommandBuffer(cmd));assert(output->GetRefCount()>1&&dst->GetRefCount()>1);
            INIT(VkSubmitInfo,si,VK_STRUCTURE_TYPE_SUBMIT_INFO);si.commandBufferCount=1;si.pCommandBuffers=&cmd;
            OK(vkQueueSubmit(queue,1,&si,fence));OK(vkWaitForFences(g_device.device,1,&fence,VK_TRUE,5'000'000'000ull));
            assert(std::memcmp(upload.map,download.map,bytes)==0);assert(output->GetRefCount()>1&&dst->GetRefCount()>1);
            stock.reset_after_fence();assert(output->GetRefCount()==1&&dst->GetRefCount()==1);OK(vkResetFences(g_device.device,1,&fence));
            ++pairs;total+=bytes;
        }
    }
    vkDestroyFence(g_device.device,fence,nullptr);vkDestroyCommandPool(g_device.device,pool,nullptr);
    vkDestroyDevice(g_device.device,nullptr);vkDestroyInstance(instance,nullptr);
    printf("Stock copy primitive: %u exact BGRA8 readbacks, %llu bytes; command refs retained through fence/reset\n",pairs,(unsigned long long)total);
}
