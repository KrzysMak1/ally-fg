#include "../ally_rife_external.h"
#include <cassert>
#include <array>
#include <vector>
#include <fstream>
#include <cstring>
#include <ctime>
#include <chrono>
static void ok(VkResult r){assert(r==VK_SUCCESS);}
static uint64_t now(){timespec t{};assert(!clock_gettime(CLOCK_MONOTONIC,&t));return uint64_t(t.tv_sec)*1000000000+t.tv_nsec;}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL missing(VkInstance,const char*){return nullptr;}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL missing_device(VkDevice d,const char* n){if(!std::strcmp(n,"vkCmdDispatch"))return nullptr;return vkGetDeviceProcAddr(d,n);}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL missing_device_gipa(VkInstance i,const char* n){if(!std::strcmp(n,"vkGetDeviceProcAddr"))return reinterpret_cast<PFN_vkVoidFunction>(missing_device);return vkGetInstanceProcAddr(i,n);}
int main(int argc,char** argv){
    AllyRifeExternal *owner=nullptr;
    assert(ally_rife_external_create(nullptr,nullptr,0,&owner)==ALLY_RIFE_EXTERNAL_HOLD&&!owner);
    assert(ally_rife_external_destroy(&owner)==ALLY_RIFE_EXTERNAL_HOLD);
    assert(ally_rife_external_quarantine(&owner)==ALLY_RIFE_EXTERNAL_HOLD);
    if(argc==1)return 0;
    assert(argc==2||argc==3);const bool quarantine=argc==3&&!std::strcmp(argv[2],"--quarantine");assert(argc==2||quarantine);std::ifstream f(argv[1],std::ios::binary|std::ios::ate);assert(f);auto size=f.tellg();assert(size>=20&&size<=1024*1024&&size%4==0);std::vector<uint32_t> shader(size_t(size)/4);f.seekg(0);assert(f.read(reinterpret_cast<char*>(shader.data()),size));
    VkApplicationInfo app{};app.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO;app.apiVersion=VK_API_VERSION_1_3;
    VkInstanceCreateInfo ii{};ii.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;ii.pApplicationInfo=&app;VkInstance instance{};ok(vkCreateInstance(&ii,nullptr,&instance));
    uint32_t count=0;ok(vkEnumeratePhysicalDevices(instance,&count,nullptr));assert(count==1);VkPhysicalDevice gpu{};ok(vkEnumeratePhysicalDevices(instance,&count,&gpu));
    VkPhysicalDeviceProperties props{};vkGetPhysicalDeviceProperties(gpu,&props);assert(props.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU);
    uint32_t qn=0;vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,nullptr);assert(qn&&qn<=64);std::array<VkQueueFamilyProperties,64> qs{};vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,qs.data());uint32_t family=0;while(family<qn&&!(qs[family].queueFlags&VK_QUEUE_COMPUTE_BIT))++family;assert(family<qn);
    float priority=1;VkDeviceQueueCreateInfo qi{};qi.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
    VkPhysicalDeviceFeatures enabled{};enabled.shaderStorageImageWriteWithoutFormat=VK_TRUE;VkDeviceCreateInfo di{};di.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;di.queueCreateInfoCount=1;di.pQueueCreateInfos=&qi;di.pEnabledFeatures=&enabled;
    VkDevice device{};ok(vkCreateDevice(gpu,&di,nullptr,&device));VkQueue queue{};vkGetDeviceQueue(device,family,0,&queue);
    constexpr uint32_t w=17,h=11;constexpr size_t bytes=w*h*4;
    AllyRifeExternalContext ctx{vkGetInstanceProcAddr,instance,gpu,device,queue,family,VK_API_VERSION_1_3,0,1,w,h};
    auto bad=ctx;bad.shader_write_without_format_enabled=0;assert(ally_rife_external_create(&bad,shader.data(),shader.size(),&owner)==ALLY_RIFE_EXTERNAL_HOLD&&!owner);
    bad=ctx;bad.get_instance_proc_addr=missing;assert(ally_rife_external_create(&bad,shader.data(),shader.size(),&owner)==ALLY_RIFE_EXTERNAL_HOLD&&!owner);
    bad=ctx;bad.get_instance_proc_addr=missing_device_gipa;assert(ally_rife_external_create(&bad,shader.data(),shader.size(),&owner)==ALLY_RIFE_EXTERNAL_HOLD&&!owner);
    assert(ally_rife_external_create(&ctx,shader.data(),shader.size(),&owner)==ALLY_RIFE_EXTERNAL_OK&&owner);
    VkPhysicalDeviceMemoryProperties memories{};vkGetPhysicalDeviceMemoryProperties(gpu,&memories);auto type=[&](uint32_t bits,VkMemoryPropertyFlags fl){for(uint32_t n=0;n<memories.memoryTypeCount;++n)if((bits&(1u<<n))&&(memories.memoryTypes[n].propertyFlags&fl)==fl)return n;assert(false);return 0u;};
    VkImageCreateInfo image_info{};image_info.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;image_info.imageType=VK_IMAGE_TYPE_2D;image_info.format=VK_FORMAT_B8G8R8A8_UNORM;image_info.extent={w,h,1};image_info.mipLevels=1;image_info.arrayLayers=1;image_info.samples=VK_SAMPLE_COUNT_1_BIT;image_info.tiling=VK_IMAGE_TILING_OPTIMAL;image_info.usage=VK_IMAGE_USAGE_STORAGE_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT;image_info.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
    VkImage image{};ok(vkCreateImage(device,&image_info,nullptr,&image));VkMemoryRequirements req{};vkGetImageMemoryRequirements(device,image,&req);VkMemoryAllocateInfo ai{};ai.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;ai.allocationSize=req.size;ai.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);VkDeviceMemory im{};ok(vkAllocateMemory(device,&ai,nullptr,&im));ok(vkBindImageMemory(device,image,im,0));
    VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};VkImageViewCreateInfo vi{};vi.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;vi.image=image;vi.viewType=VK_IMAGE_VIEW_TYPE_2D;vi.format=image_info.format;vi.subresourceRange=range;VkImageView view{};ok(vkCreateImageView(device,&vi,nullptr,&view));
    VkBufferCreateInfo bi{};bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;bi.size=bytes;bi.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;VkBuffer rb{};ok(vkCreateBuffer(device,&bi,nullptr,&rb));vkGetBufferMemoryRequirements(device,rb,&req);ai.allocationSize=req.size;ai.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);VkDeviceMemory rm{};ok(vkAllocateMemory(device,&ai,nullptr,&rm));ok(vkBindBufferMemory(device,rb,rm,0));
    VkCommandPoolCreateInfo pi{};pi.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;pi.queueFamilyIndex=family;pi.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;VkCommandPool pool{};ok(vkCreateCommandPool(device,&pi,nullptr,&pool));VkCommandBufferAllocateInfo ca{};ca.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;ca.commandPool=pool;ca.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ca.commandBufferCount=1;VkCommandBuffer cmd{};ok(vkAllocateCommandBuffers(device,&ca,&cmd));VkFenceCreateInfo fi{};fi.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;VkFence fence{};ok(vkCreateFence(device,&fi,nullptr,&fence));
    std::array<uint8_t,bytes> a{},b{};for(size_t n=0;n<bytes;n+=4){a[n]=200;a[n+1]=20;a[n+2]=40;a[n+3]=3;b[n]=0;b[n+1]=100;b[n+2]=200;b[n+3]=4;}
    std::vector<float> flow(384*256*4,0),mask(384*256,0.25f);AllyRifeExternalTarget target{device,queue,image,view,family,w,h,VK_FORMAT_B8G8R8A8_UNORM,image_info.usage,VK_IMAGE_LAYOUT_GENERAL,ALLY_RIFE_EXTERNAL_OPTIMAL};
    for(uint64_t serial=1;serial<=2;++serial){
        AllyRifeExternalPair pair{1,serial,serial,serial+1,w,h,100*serial,100*(serial+1),now()+5'000'000'000};
        AllyRifeExternalInput input{pair,a.data(),b.data(),reinterpret_cast<const uint8_t*>(flow.data()),reinterpret_cast<const uint8_t*>(mask.data()),a.size(),b.size(),flow.size()*4,mask.size()*4,w,h};
        VkCommandBufferBeginInfo begin{};begin.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;begin.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;ok(vkBeginCommandBuffer(cmd,&begin));
        VkImageMemoryBarrier bar{};bar.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;bar.image=image;bar.subresourceRange=range;bar.srcQueueFamilyIndex=bar.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;bar.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;bar.newLayout=VK_IMAGE_LAYOUT_GENERAL;bar.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,nullptr,0,nullptr,1,&bar);
        AllyRifeExternalTicket ticket{},again{};auto wrong=pair;++wrong.pair;assert(ally_rife_external_record(owner,cmd,&target,&input,&wrong,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);assert(ally_rife_external_outstanding(owner,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        wrong=pair;++wrong.a_pts;assert(ally_rife_external_record(owner,cmd,&target,&input,&wrong,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        wrong=pair;++wrong.b_pts;assert(ally_rife_external_record(owner,cmd,&target,&input,&wrong,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        wrong=pair;++wrong.width;assert(ally_rife_external_record(owner,cmd,&target,&input,&wrong,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        wrong=pair;++wrong.height;assert(ally_rife_external_record(owner,cmd,&target,&input,&wrong,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        auto invalid=input;invalid.pair.width=h;invalid.pair.height=w;
        assert(ally_rife_external_record(owner,cmd,&target,&invalid,&invalid.pair,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        invalid=input;invalid.pair.b_pts=invalid.pair.a_pts;
        assert(ally_rife_external_record(owner,cmd,&target,&invalid,&invalid.pair,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        invalid=input;invalid.pair.b_pts=UINT64_MAX;
        assert(ally_rife_external_record(owner,cmd,&target,&invalid,&invalid.pair,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        invalid=input;invalid.pair.b_pts=invalid.pair.a_pts+250000001;
        assert(ally_rife_external_record(owner,cmd,&target,&invalid,&invalid.pair,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        assert(ally_rife_external_outstanding(owner,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        auto bad_target=target;bad_target.usage=VK_IMAGE_USAGE_SAMPLED_BIT;assert(ally_rife_external_record(owner,cmd,&bad_target,&input,&pair,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
        assert(ally_rife_external_record(owner,cmd,&target,&input,&pair,&ticket)==ALLY_RIFE_EXTERNAL_OK&&ticket.owner_id&&ticket.serial==serial&&ticket.command==cmd);
        assert(ally_rife_external_outstanding(owner,&again)==ALLY_RIFE_EXTERNAL_OK&&again.owner_id==ticket.owner_id&&again.serial==ticket.serial&&again.command==cmd&&again.pair.pair==pair.pair&&again.pair.generation==pair.generation&&again.pair.first==pair.first&&again.pair.second==pair.second&&again.pair.width==w&&again.pair.height==h&&again.pair.a_pts==pair.a_pts&&again.pair.b_pts==pair.b_pts&&again.pair.deadline_ns==pair.deadline_ns);
        assert(ally_rife_external_record(owner,cmd,&target,&input,&pair,&again)==ALLY_RIFE_EXTERNAL_HOLD);assert(ally_rife_external_destroy(&owner)==ALLY_RIFE_EXTERNAL_HOLD&&owner);
        if(quarantine){assert(ally_rife_external_quarantine(&owner)==ALLY_RIFE_EXTERNAL_OK&&!owner);return 0;} // isolated process, no submit or device teardown
        bar.oldLayout=VK_IMAGE_LAYOUT_GENERAL;bar.newLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;bar.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;bar.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&bar);
        VkBufferImageCopy copy{};copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={w,h,1};vkCmdCopyImageToBuffer(cmd,image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,rb,1,&copy);VkMemoryBarrier host{};host.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER;host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        ok(vkEndCommandBuffer(cmd));VkSubmitInfo sub{};sub.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO;sub.commandBufferCount=1;sub.pCommandBuffers=&cmd;ok(vkResetFences(device,1,&fence));ok(vkQueueSubmit(queue,1,&sub,fence));ok(vkWaitForFences(device,1,&fence,VK_TRUE,5'000'000'000));
        void* mapped=nullptr;ok(vkMapMemory(device,rm,0,bytes,0,&mapped));auto pixels=static_cast<uint8_t*>(mapped);for(size_t n=0;n<bytes;n+=4){assert(pixels[n]>=49&&pixels[n]<=51&&pixels[n+1]>=79&&pixels[n+1]<=81&&pixels[n+2]>=159&&pixels[n+2]<=161&&pixels[n+3]==255);}vkUnmapMemory(device,rm);
        ok(vkResetCommandBuffer(cmd,0));again=ticket;++again.owner_id;assert(ally_rife_external_retire(owner,&again)==ALLY_RIFE_EXTERNAL_HOLD);again=ticket;++again.serial;assert(ally_rife_external_retire(owner,&again)==ALLY_RIFE_EXTERNAL_HOLD);assert(ally_rife_external_retire(owner,&ticket)==ALLY_RIFE_EXTERNAL_OK);assert(ally_rife_external_retire(owner,&ticket)==ALLY_RIFE_EXTERNAL_HOLD);
    }
    assert(ally_rife_external_destroy(&owner)==ALLY_RIFE_EXTERNAL_OK&&!owner);
    // All Vulkan target/device objects remain caller-owned.
    vkDestroyFence(device,fence,nullptr);vkDestroyCommandPool(device,pool,nullptr);vkDestroyBuffer(device,rb,nullptr);vkFreeMemory(device,rm,nullptr);vkDestroyImageView(device,view,nullptr);vkDestroyImage(device,image,nullptr);vkFreeMemory(device,im,nullptr);vkDestroyDevice(device,nullptr);vkDestroyInstance(instance,nullptr);
}
