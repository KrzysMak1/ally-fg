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
#include <fstream>
#include <cmath>
#include <array>
#include <bit>
#include "composite_gpu_copy_stamp.hpp"
#define OK(x) assert((x)==VK_SUCCESS)
#define INIT(t,n,s) t n{};n.sType=s
struct CVulkanDevice {
    VkDevice dev{};VkPhysicalDevice phys{};VkQueue q{};uint32_t family{};VkPhysicalDeviceMemoryProperties mem{};
    VkDevice device(){return dev;}VkPhysicalDevice physDev(){return phys;}VkQueue queue(){return q;}uint32_t queueFamily(){return family;}
    bool supportsModifiers(){return false;}
    struct {
        PFN_vkCmdCopyImage CmdCopyImage=vkCmdCopyImage;
        PFN_vkCmdCopyBufferToImage CmdCopyBufferToImage=vkCmdCopyBufferToImage;
        PFN_vkCmdPipelineBarrier CmdPipelineBarrier=vkCmdPipelineBarrier;
        PFN_vkGetDeviceProcAddr GetDeviceProcAddr=vkGetDeviceProcAddr;
        PFN_vkGetPhysicalDeviceProperties GetPhysicalDeviceProperties=vkGetPhysicalDeviceProperties;
        PFN_vkGetPhysicalDeviceFormatProperties GetPhysicalDeviceFormatProperties=vkGetPhysicalDeviceFormatProperties;
        PFN_vkGetPhysicalDeviceMemoryProperties GetPhysicalDeviceMemoryProperties=vkGetPhysicalDeviceMemoryProperties;
        PFN_vkGetPhysicalDeviceQueueFamilyProperties GetPhysicalDeviceQueueFamilyProperties=vkGetPhysicalDeviceQueueFamilyProperties;
        PFN_vkCreateSampler CreateSampler=vkCreateSampler;
        PFN_vkDestroySampler DestroySampler=vkDestroySampler;
        PFN_vkCreateDescriptorSetLayout CreateDescriptorSetLayout=vkCreateDescriptorSetLayout;
        PFN_vkDestroyDescriptorSetLayout DestroyDescriptorSetLayout=vkDestroyDescriptorSetLayout;
        PFN_vkCreatePipelineLayout CreatePipelineLayout=vkCreatePipelineLayout;
        PFN_vkDestroyPipelineLayout DestroyPipelineLayout=vkDestroyPipelineLayout;
        PFN_vkCreateShaderModule CreateShaderModule=vkCreateShaderModule;
        PFN_vkCreateComputePipelines CreateComputePipelines=vkCreateComputePipelines;
        PFN_vkDestroyPipeline DestroyPipeline=vkDestroyPipeline;
        PFN_vkCreateDescriptorPool CreateDescriptorPool=vkCreateDescriptorPool;
        PFN_vkDestroyDescriptorPool DestroyDescriptorPool=vkDestroyDescriptorPool;
        PFN_vkAllocateDescriptorSets AllocateDescriptorSets=vkAllocateDescriptorSets;
        PFN_vkUpdateDescriptorSets UpdateDescriptorSets=vkUpdateDescriptorSets;
        PFN_vkCreateBuffer CreateBuffer=vkCreateBuffer;
        PFN_vkDestroyBuffer DestroyBuffer=vkDestroyBuffer;
        PFN_vkGetBufferMemoryRequirements GetBufferMemoryRequirements=vkGetBufferMemoryRequirements;
        PFN_vkAllocateMemory AllocateMemory=vkAllocateMemory;
        PFN_vkFreeMemory FreeMemory=vkFreeMemory;
        PFN_vkBindBufferMemory BindBufferMemory=vkBindBufferMemory;
        PFN_vkMapMemory MapMemory=vkMapMemory;
        PFN_vkUnmapMemory UnmapMemory=vkUnmapMemory;
        PFN_vkCmdBindPipeline CmdBindPipeline=vkCmdBindPipeline;
        PFN_vkCmdBindDescriptorSets CmdBindDescriptorSets=vkCmdBindDescriptorSets;
        PFN_vkCmdDispatch CmdDispatch=vkCmdDispatch;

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
    VkImage image_{};VkImageView view_{};VkDeviceMemory memory_{};uint32_t w_,h_;bool output_;
public:
    uint32_t queueFamily=VK_QUEUE_FAMILY_IGNORED;
    CVulkanTexture(uint32_t w,uint32_t h,bool output):w_(w),h_(h),output_(output){
        INIT(VkImageCreateInfo,ci,VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO);
        ci.imageType=VK_IMAGE_TYPE_2D;ci.format=format();ci.extent={w,h,1};ci.mipLevels=ci.arrayLayers=1;
        ci.samples=VK_SAMPLE_COUNT_1_BIT;ci.tiling=VK_IMAGE_TILING_OPTIMAL;
        ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;ci.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT;
        OK(vkCreateImage(g_device.dev,&ci,nullptr,&image_));
        VkMemoryRequirements mr{};vkGetImageMemoryRequirements(g_device.dev,image_,&mr);
        assert(mr.size>=VkDeviceSize(w)*h*4&&mr.size<=allyfg::gamescope_integration::composite_gpu_copy_allocation_cap&&mr.alignment);
        INIT(VkMemoryAllocateInfo,ma,VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO);
        ma.allocationSize=mr.size;ma.memoryTypeIndex=g_device.type(mr.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        OK(vkAllocateMemory(g_device.dev,&ma,nullptr,&memory_));OK(vkBindImageMemory(g_device.dev,image_,memory_,0));
        INIT(VkImageViewCreateInfo,vi,VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO);vi.image=image_;vi.viewType=VK_IMAGE_VIEW_TYPE_2D;
        vi.format=format();vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};OK(vkCreateImageView(g_device.dev,&vi,nullptr,&view_));
    }
    ~CVulkanTexture(){vkDestroyImageView(g_device.dev,view_,nullptr);vkDestroyImage(g_device.dev,image_,nullptr);vkFreeMemory(g_device.dev,memory_,nullptr);}
    uint32_t width(){return w_;}uint32_t height(){return h_;}uint32_t depth(){return 1;}
    VkFormat format()const{return VK_FORMAT_B8G8R8A8_UNORM;}
    VkImageView srgbView(){return view_;}bool AllyPrivateCompositeCopyTarget()const{return !output_;}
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
    VkCommandBuffer rawBuffer(){return m_cmdBuffer;}
    void reset_after_fence(){OK(vkResetCommandBuffer(m_cmdBuffer,0));m_textureState.clear();m_textureRefs.clear();}
};
// COPY_METHODS
#include "composite_reduced_compute.hpp"
struct Buffer {
    VkBuffer buffer{};VkDeviceMemory memory{};void* map{};
    Buffer(VkDeviceSize bytes,VkBufferUsageFlags usage){
        INIT(VkBufferCreateInfo,ci,VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO);ci.size=bytes;ci.usage=usage;ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        OK(vkCreateBuffer(g_device.dev,&ci,nullptr,&buffer));VkMemoryRequirements mr{};vkGetBufferMemoryRequirements(g_device.dev,buffer,&mr);
        INIT(VkMemoryAllocateInfo,ma,VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO);ma.allocationSize=mr.size;
        ma.memoryTypeIndex=g_device.type(mr.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        OK(vkAllocateMemory(g_device.dev,&ma,nullptr,&memory));OK(vkBindBufferMemory(g_device.dev,buffer,memory,0));OK(vkMapMemory(g_device.dev,memory,0,bytes,0,&map));
    }
    ~Buffer(){vkUnmapMemory(g_device.dev,memory);vkDestroyBuffer(g_device.dev,buffer,nullptr);vkFreeMemory(g_device.dev,memory,nullptr);}
};
int main(int argc,char** argv){
    assert(argc==2);std::ifstream input(argv[1],std::ios::binary|std::ios::ate);assert(input);auto size=input.tellg();assert(size>0&&size<=1024*1024&&size%4==0);
    std::vector<uint32_t> code(size/4);input.seekg(0);input.read(reinterpret_cast<char*>(code.data()),size);assert(input);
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
    OK(vkCreateDevice(physical,&dci,nullptr,&g_device.dev));vkGetPhysicalDeviceMemoryProperties(physical,&g_device.mem);
    VkQueue queue{};vkGetDeviceQueue(g_device.dev,family,0,&queue);g_device.phys=physical;g_device.q=queue;g_device.family=family;
    INIT(VkCommandPoolCreateInfo,pci,VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO);pci.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;pci.queueFamilyIndex=family;
    VkCommandPool pool{};OK(vkCreateCommandPool(g_device.dev,&pci,nullptr,&pool));
    INIT(VkCommandBufferAllocateInfo,cai,VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO);cai.commandPool=pool;cai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;cai.commandBufferCount=1;
    VkCommandBuffer cmd{};OK(vkAllocateCommandBuffers(g_device.dev,&cai,&cmd));CVulkanCmdBuffer stock(cmd,family);
    INIT(VkFenceCreateInfo,fci,VK_STRUCTURE_TYPE_FENCE_CREATE_INFO);VkFence fence{};OK(vkCreateFence(g_device.dev,&fci,nullptr,&fence));
    unsigned pairs=0;uint64_t total=0;double worst=0;
    {allyfg::gamescope_integration::CompositeReducedCompute compute;assert(compute.init(code.data(),size));
    for(const auto& dims:{std::pair{4u,2u},std::pair{257u,129u},std::pair{1920u,1080u}}){
        auto [w,h]=dims;VkDeviceSize bytes=VkDeviceSize(w)*h*4;
        Buffer upload(bytes,VK_BUFFER_USAGE_TRANSFER_SRC_BIT),download(bytes,VK_BUFFER_USAGE_TRANSFER_DST_BIT);
        gamescope::Rc<CVulkanTexture> output=new CVulkanTexture(w,h,true);
        gamescope::Rc<CVulkanTexture> slots[2]={new CVulkanTexture(w,h,false),new CVulkanTexture(w,h,false)};
        for(unsigned i=0;i<4;++i){
            auto& dst=slots[i%2];assert(dst->GetRefCount()==1&&output->GetRefCount()==1);
            auto* in=static_cast<uint8_t*>(upload.map);for(uint32_t y=0;y<h;++y)for(uint32_t x=0;x<w;++x){auto j=(size_t(y)*w+x)*4;
                in[j]=uint8_t((x*13+y*7+i*19)%256);in[j+1]=uint8_t((x*5+y*17+i*31)%256);
                in[j+2]=uint8_t((x*23+y*3+i*53)%256);in[j+3]=uint8_t((x+y+i*97)%256);}
            std::memset(download.map,0xf3,bytes);
            INIT(VkCommandBufferBeginInfo,bi,VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO);OK(vkBeginCommandBuffer(cmd,&bi));
            // Synthetic stock output producer. Actual stock transfer-write state,
            // not a real compositor dispatch or an app/foreign image.
            stock.copyBufferToImage(upload.buffer,0,0,output);
            stock.copyImage(output,dst);
            assert(compute.can_record(i%2,*dst));compute.record_after_copy(i%2,stock,*dst);
            stock.readback(dst,download.buffer);
            stock.insertBarrier(true);
            INIT(VkMemoryBarrier,bar,VK_STRUCTURE_TYPE_MEMORY_BARRIER);bar.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;bar.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&bar,0,nullptr,0,nullptr);
            OK(vkEndCommandBuffer(cmd));assert(output->GetRefCount()>1&&dst->GetRefCount()>1);
            INIT(VkSubmitInfo,si,VK_STRUCTURE_TYPE_SUBMIT_INFO);si.commandBufferCount=1;si.pCommandBuffers=&cmd;
            OK(vkQueueSubmit(queue,1,&si,fence));OK(vkWaitForFences(g_device.dev,1,&fence,VK_TRUE,5'000'000'000ull));
            assert(std::memcmp(upload.map,download.map,bytes)==0);assert(output->GetRefCount()>1&&dst->GetRefCount()>1);
            stock.reset_after_fence();assert(output->GetRefCount()==1&&dst->GetRefCount()==1);OK(vkResetFences(g_device.dev,1,&fence));
            const auto mapped=compute.retired(i%2);assert(allyfg::gamescope_integration::composite_reduced_digest(mapped));
            constexpr size_t plane=384u*256u;
            for(unsigned c=0;c<3;++c)for(unsigned y=0;y<256;++y)for(unsigned x=0;x<384;++x){
                const float fx=float(double(x)*(w-1)/383.0),fy=float(double(y)*(h-1)/255.0);
                const auto x0=uint32_t(fx),y0=uint32_t(fy),x1=std::min(x0+1,w-1),y1=std::min(y0+1,h-1);
                const float tx=fx-x0,ty=fy-y0;
                auto pixel=[&](uint32_t px,uint32_t py){return in[(size_t(py)*w+px)*4+(2-c)]/255.0;};
                const double expected=(pixel(x0,y0)*(1-tx)+pixel(x1,y0)*tx)*(1-ty)+(pixel(x0,y1)*(1-tx)+pixel(x1,y1)*tx)*ty;
                float actual;std::memcpy(&actual,mapped.data()+4*(c*plane+y*384+x),4);
                const double err=std::abs(actual-expected);worst=std::max(worst,err);assert(err<=2e-6);
            }
            ++pairs;total+=bytes;
        }
    }
    }
    vkDestroyFence(g_device.dev,fence,nullptr);vkDestroyCommandPool(g_device.dev,pool,nullptr);
    vkDestroyDevice(g_device.dev,nullptr);vkDestroyInstance(instance,nullptr);
    printf("Private copied BGRA -> exact shader RGB: %u tensors, %llu native bytes, max abs %.9g\n",pairs,(unsigned long long)total,worst);
}
