#include "AllyFG/stock_downscale.hpp"
#include <cassert>
#include <thread>
#include <cerrno>
#include <fcntl.h>
#include <type_traits>
#include <unordered_map>
#include <vector>
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
namespace {
uintptr_t next_id=1;
template<class H> H handle(){if constexpr(std::is_pointer_v<H>)return reinterpret_cast<H>(++next_id);else return static_cast<H>(++next_id);}
VkDevice device=handle<VkDevice>();VkPhysicalDevice physical=handle<VkPhysicalDevice>();VkQueue queue=handle<VkQueue>();
VkCommandBuffer raw=handle<VkCommandBuffer>();VkImage image=handle<VkImage>();VkImageView view=handle<VkImageView>();
int source_fd=-1,last_dup=-1;
unsigned allocations=0,dispatches=0,host_barriers=0,imports=0,sem_creates=0,descriptor_updates=0;
unsigned pipeline_destroys=0,shader_destroys=0,sem_destroys=0;
bool fail_pipeline=false,fail_import=false,fail_memory=false,external_importable=true;
uint64_t counter=100;
std::unordered_map<VkDeviceMemory,std::vector<uint8_t>> memory;
std::unordered_map<VkBuffer,VkDeviceMemory> buffer_memory;
std::unordered_map<VkDescriptorSet,VkBuffer> set_buffer;
VkDescriptorSet bound_set=VK_NULL_HANDLE;
std::array<VkSemaphore,2> imported{};
VKAPI_ATTR void VKAPI_CALL props(VkPhysicalDevice,VkPhysicalDeviceProperties* p){
    *p={};auto& l=p->limits;l.maxStorageBufferRange=StockDownscale::bytes;l.maxComputeWorkGroupCount[0]=48;l.maxComputeWorkGroupCount[1]=32;l.maxComputeWorkGroupCount[2]=1;
    l.maxComputeWorkGroupSize[0]=l.maxComputeWorkGroupSize[1]=8;l.maxComputeWorkGroupSize[2]=1;l.maxComputeWorkGroupInvocations=64;
}
VKAPI_ATTR void VKAPI_CALL external_props(VkPhysicalDevice,const VkPhysicalDeviceExternalSemaphoreInfo* info,VkExternalSemaphoreProperties* out){
    assert(info->handleType==VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT&&
           static_cast<const VkSemaphoreTypeCreateInfo*>(info->pNext)->semaphoreType==VK_SEMAPHORE_TYPE_TIMELINE);
    out->compatibleHandleTypes=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT;
    out->externalSemaphoreFeatures=external_importable?VK_EXTERNAL_SEMAPHORE_FEATURE_IMPORTABLE_BIT:0;
}
VKAPI_ATTR void VKAPI_CALL queues(VkPhysicalDevice,uint32_t* n,VkQueueFamilyProperties* q){*n=1;if(q){q[0]={};q[0].queueFlags=VK_QUEUE_COMPUTE_BIT;}}
VKAPI_ATTR VkResult VKAPI_CALL create_sampler(VkDevice,const VkSamplerCreateInfo* p,const VkAllocationCallbacks*,VkSampler* o){
    assert(p->minFilter==VK_FILTER_LINEAR&&p->magFilter==VK_FILTER_LINEAR&&p->addressModeU==VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE&&!p->unnormalizedCoordinates);*o=handle<VkSampler>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_sampler(VkDevice,VkSampler,const VkAllocationCallbacks*){}
VKAPI_ATTR VkResult VKAPI_CALL create_layout(VkDevice,const VkDescriptorSetLayoutCreateInfo* p,const VkAllocationCallbacks*,VkDescriptorSetLayout* o){
    assert(p->bindingCount==2&&p->pBindings[0].descriptorType==VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER&&p->pBindings[1].descriptorType==VK_DESCRIPTOR_TYPE_STORAGE_BUFFER);*o=handle<VkDescriptorSetLayout>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_layout(VkDevice,VkDescriptorSetLayout,const VkAllocationCallbacks*){}
VKAPI_ATTR VkResult VKAPI_CALL create_pl(VkDevice,const VkPipelineLayoutCreateInfo* p,const VkAllocationCallbacks*,VkPipelineLayout* o){assert(p->setLayoutCount==1);*o=handle<VkPipelineLayout>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_pl(VkDevice,VkPipelineLayout,const VkAllocationCallbacks*){}
VKAPI_ATTR VkResult VKAPI_CALL create_shader(VkDevice,const VkShaderModuleCreateInfo* p,const VkAllocationCallbacks*,VkShaderModule* o){assert(p->codeSize==20);*o=handle<VkShaderModule>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_shader(VkDevice,VkShaderModule,const VkAllocationCallbacks*){++shader_destroys;}
VKAPI_ATTR VkResult VKAPI_CALL create_pipeline(VkDevice,VkPipelineCache,uint32_t n,const VkComputePipelineCreateInfo* p,const VkAllocationCallbacks*,VkPipeline* o){assert(n==1&&p->stage.stage==VK_SHADER_STAGE_COMPUTE_BIT);*o=handle<VkPipeline>();return fail_pipeline?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_pipeline(VkDevice,VkPipeline,const VkAllocationCallbacks*){++pipeline_destroys;}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL get_proc(VkDevice,const char* name){if(std::string_view{name}=="vkDestroyShaderModule")return reinterpret_cast<PFN_vkVoidFunction>(destroy_shader);return nullptr;}
VKAPI_ATTR VkResult VKAPI_CALL create_pool(VkDevice,const VkDescriptorPoolCreateInfo* p,const VkAllocationCallbacks*,VkDescriptorPool* o){assert(p->maxSets==2&&p->poolSizeCount==2);*o=handle<VkDescriptorPool>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_pool(VkDevice,VkDescriptorPool,const VkAllocationCallbacks*){set_buffer.clear();}
VKAPI_ATTR VkResult VKAPI_CALL allocate_sets(VkDevice,const VkDescriptorSetAllocateInfo* p,VkDescriptorSet* o){assert(p->descriptorSetCount==2);o[0]=handle<VkDescriptorSet>();o[1]=handle<VkDescriptorSet>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL update(VkDevice,uint32_t n,const VkWriteDescriptorSet* p,uint32_t,const VkCopyDescriptorSet*){
    assert(n==1);if(p->dstBinding==1){assert(p->pBufferInfo->range==StockDownscale::bytes);set_buffer[p->dstSet]=p->pBufferInfo->buffer;}
    else{assert(p->dstBinding==0&&p->pImageInfo->imageLayout==VK_IMAGE_LAYOUT_GENERAL&&p->pImageInfo->imageView==view);++descriptor_updates;}}
VKAPI_ATTR VkResult VKAPI_CALL create_buffer(VkDevice,const VkBufferCreateInfo* p,const VkAllocationCallbacks*,VkBuffer* o){assert(p->size==StockDownscale::bytes&&p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);*o=handle<VkBuffer>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_buffer(VkDevice,VkBuffer b,const VkAllocationCallbacks*){buffer_memory.erase(b);}
VKAPI_ATTR void VKAPI_CALL req(VkDevice,VkBuffer,VkMemoryRequirements* o){*o={StockDownscale::bytes,16,1};}
VKAPI_ATTR void VKAPI_CALL memprops(VkPhysicalDevice,VkPhysicalDeviceMemoryProperties* o){*o={};o->memoryTypeCount=1;o->memoryTypes[0].propertyFlags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;}
VKAPI_ATTR VkResult VKAPI_CALL alloc(VkDevice,const VkMemoryAllocateInfo* p,const VkAllocationCallbacks*,VkDeviceMemory* o){assert(p->allocationSize==StockDownscale::bytes);if(fail_memory)return VK_ERROR_OUT_OF_DEVICE_MEMORY;*o=handle<VkDeviceMemory>();memory[*o].resize(p->allocationSize);++allocations;return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL free_mem(VkDevice,VkDeviceMemory m,const VkAllocationCallbacks*){assert(memory.erase(m)==1);}
VKAPI_ATTR VkResult VKAPI_CALL bind(VkDevice,VkBuffer b,VkDeviceMemory m,VkDeviceSize o){assert(o==0);buffer_memory[b]=m;return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL map(VkDevice,VkDeviceMemory m,VkDeviceSize,VkDeviceSize,VkMemoryMapFlags,void** o){*o=memory.at(m).data();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL unmap(VkDevice,VkDeviceMemory m){assert(memory.contains(m));}
VKAPI_ATTR VkResult VKAPI_CALL create_sem(VkDevice,const VkSemaphoreCreateInfo* p,const VkAllocationCallbacks*,VkSemaphore* o){assert(static_cast<const VkSemaphoreTypeCreateInfo*>(p->pNext)->semaphoreType==VK_SEMAPHORE_TYPE_TIMELINE);*o=handle<VkSemaphore>();++sem_creates;return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_sem(VkDevice,VkSemaphore,const VkAllocationCallbacks*){++sem_destroys;}
VKAPI_ATTR VkResult VKAPI_CALL import_fd(VkDevice,const VkImportSemaphoreFdInfoKHR* p){assert(p->flags==0&&p->fd>=0&&p->handleType==VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT);last_dup=p->fd;if(fail_import)return VK_ERROR_INVALID_EXTERNAL_HANDLE;imported[imports%2]=p->semaphore;++imports;close(p->fd);return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL query_counter(VkDevice,VkSemaphore,uint64_t* o){*o=counter;return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL bind_pipe(VkCommandBuffer c,VkPipelineBindPoint p,VkPipeline){assert(c==raw&&p==VK_PIPELINE_BIND_POINT_COMPUTE);}
VKAPI_ATTR void VKAPI_CALL bind_sets(VkCommandBuffer c,VkPipelineBindPoint p,VkPipelineLayout,uint32_t first,uint32_t n,const VkDescriptorSet* s,uint32_t dyn,const uint32_t*){assert(c==raw&&p==VK_PIPELINE_BIND_POINT_COMPUTE&&first==0&&n==1&&dyn==0);bound_set=*s;}
VKAPI_ATTR void VKAPI_CALL dispatch(VkCommandBuffer c,uint32_t x,uint32_t y,uint32_t z){assert(c==raw&&x==48&&y==32&&z==1);auto& m=memory.at(buffer_memory.at(set_buffer.at(bound_set)));std::fill(m.begin(),m.end(),0x5a);++dispatches;}
VKAPI_ATTR void VKAPI_CALL barrier(VkCommandBuffer c,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags,uint32_t,const VkMemoryBarrier*,uint32_t n,const VkBufferMemoryBarrier* b,uint32_t,const VkImageMemoryBarrier*){assert(c==raw&&src==VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT&&n==1&&b->size==StockDownscale::bytes&&b->srcAccessMask==VK_ACCESS_SHADER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);++host_barriers;}
}
CVulkanDevice g_device{};
VkDevice CVulkanDevice::device(){return ::device;}VkPhysicalDevice CVulkanDevice::physDev(){return physical;}VkQueue CVulkanDevice::queue(){return ::queue;}uint32_t CVulkanDevice::queueFamily(){return 0;}
VulkanTimelineSemaphore_t::~VulkanTimelineSemaphore_t(){if(pVkSemaphore)pDevice->vk.DestroySemaphore(pDevice->device(),pVkSemaphore,nullptr);}
VkQueue CVulkanCmdBuffer::queue(){return ::queue;}uint32_t CVulkanCmdBuffer::queueFamily(){return 0;}VkCommandBuffer CVulkanCmdBuffer::rawBuffer(){return raw;}
void CVulkanCmdBuffer::AddDependency(std::shared_ptr<VulkanTimelineSemaphore_t> p,uint64_t point){assert(point==7);acquire=std::move(p);}
void CVulkanCmdBuffer::AddReleasePoint(std::shared_ptr<gamescope::CReleaseTimelinePoint> p){release=std::move(p);}
void CVulkanCmdBuffer::prepareSrcImage(CVulkanTexture* texture){texture->queueFamily=0;}void CVulkanCmdBuffer::insertBarrier(bool){}
uint32_t CVulkanTexture::width(){return 4;}uint32_t CVulkanTexture::height(){return 4;}uint32_t CVulkanTexture::depth(){return 1;}uint32_t CVulkanTexture::contentWidth(){return 4;}uint32_t CVulkanTexture::contentHeight(){return 4;}
VkFormat CVulkanTexture::format() const{return VK_FORMAT_B8G8R8A8_UNORM;}bool CVulkanTexture::transferSrc() const{return true;}bool CVulkanTexture::outputImage(){return false;}bool CVulkanTexture::externalImage(){return true;}bool CVulkanTexture::isYcbcr() const{return false;}
VkImage CVulkanTexture::vkImage(){return image;}VkImageView CVulkanTexture::srgbView(){return view;}void* CVulkanTexture::GetBackendFb(){return this;}
bool gamescope::CTimeline::IsValid() const{return true;}int32_t gamescope::CTimeline::GetSyncobjFd() const{return source_fd;}
uint64_t gamescope::CAcquireTimelinePoint::GetPoint() const{return 7;}
std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline(){static auto t=std::make_shared<gamescope::CTimeline>();return t;}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline() const{return const_cast<gamescope::CAcquireTimelinePoint*>(this)->GetTimeline();}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CReleaseTimelinePoint::GetTimeline() const{static auto t=std::make_shared<gamescope::CTimeline>();return t;}
int main(int argc,char** argv){
    if(argc==2){
        std::string_view mode=argv[1];
        unsetenv("ALLYFG_SNAPSHOT_APPID");unsetenv("ALLYFG_DOWNSCALE_APPID");unsetenv("ALLYFG_RAW_IMAGE_CAPABILITY");
        if(mode=="conflict"){
            setenv("ALLYFG_SNAPSHOT_APPID","42",1);setenv("ALLYFG_DOWNSCALE_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);
            assert(!capture_target_app_id()&&!downscale_target_app_id());
        }else if(mode=="native"){
            setenv("ALLYFG_SNAPSHOT_APPID","42",1);assert(capture_target_app_id()==42&&!downscale_target_app_id());
        }else if(mode=="raw-off"){
            setenv("ALLYFG_DOWNSCALE_APPID","42",1);assert(!capture_target_app_id()&&!downscale_target_app_id());
        }else return 2;
        return 0;
    }
    setenv("ALLYFG_DOWNSCALE_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);unsetenv("ALLYFG_SNAPSHOT_APPID");
    source_fd=open("/dev/null",O_RDONLY);assert(source_fd>=0);
    auto& vk=g_device.vk;
    vk.GetDeviceProcAddr=get_proc;vk.GetPhysicalDeviceProperties=props;vk.GetPhysicalDeviceQueueFamilyProperties=queues;
    vk.CreateShaderModule=create_shader;vk.CreateComputePipelines=create_pipeline;vk.DestroyPipeline=destroy_pipeline;
    vk.CreateDescriptorSetLayout=create_layout;vk.DestroyDescriptorSetLayout=destroy_layout;vk.CreatePipelineLayout=create_pl;vk.DestroyPipelineLayout=destroy_pl;
    vk.CreateDescriptorPool=create_pool;vk.DestroyDescriptorPool=destroy_pool;vk.AllocateDescriptorSets=allocate_sets;vk.UpdateDescriptorSets=update;
    vk.CreateSampler=create_sampler;vk.DestroySampler=destroy_sampler;vk.CreateBuffer=create_buffer;vk.DestroyBuffer=destroy_buffer;vk.GetBufferMemoryRequirements=req;
    vk.GetPhysicalDeviceMemoryProperties=memprops;vk.AllocateMemory=alloc;vk.FreeMemory=free_mem;vk.BindBufferMemory=bind;vk.MapMemory=map;vk.UnmapMemory=unmap;
    vk.CreateSemaphore=create_sem;vk.DestroySemaphore=destroy_sem;vk.ImportSemaphoreFdKHR=import_fd;vk.GetSemaphoreCounterValue=query_counter;
    vk.CmdBindPipeline=bind_pipe;vk.CmdBindDescriptorSets=bind_sets;vk.CmdDispatch=dispatch;vk.CmdPipelineBarrier=barrier;
    constexpr uint32_t code[5]={0x07230203,0,0,0,0};
    {StockDownscale x;assert(!x.init(code,sizeof(code),nullptr));}
    {StockDownscale x;external_importable=false;assert(!x.init(code,sizeof(code),external_props));external_importable=true;}
    {StockDownscale x;fail_pipeline=true;assert(!x.init(code,sizeof(code),external_props));fail_pipeline=false;}
    assert(pipeline_destroys==1&&shader_destroys==1&&memory.empty());
    {StockDownscale x;fail_memory=true;assert(!x.init(code,sizeof(code),external_props));fail_memory=false;}
    assert(memory.empty());
    auto tex=std::make_shared<CVulkanTexture>();auto acq=std::make_shared<gamescope::CAcquireTimelinePoint>();auto rel=std::make_shared<gamescope::CReleaseTimelinePoint>();
    auto* surface=reinterpret_cast<wlr_surface*>(0x1000);
    FrameInfo_t::AllyFgBase tag{42,3,1,surface,tex.get(),acq,rel};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB};
    CVulkanCmdBuffer a,b,c;
    {StockDownscale x;assert(x.init(code,sizeof(code),external_props));assert(allocations==2&&sem_creates==2);
    tex->allyFgSourceCommit=1;assert(!x.record(a,tag,layer));assert(imports==0);
    tex->proof=RawSampleCapability{{image,view,VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_SAMPLED_BIT,{},7,1},VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT};
    counter=6;assert(!x.record(a,tag,layer));assert(dispatches==0);counter=100;
    auto t1=x.record(a,tag,layer);assert(t1&&a.acquire&&a.release&&a.allyFgTransferWait);x.submitted(*t1,11);
    auto first_sem=a.acquire->pVkSemaphore;tag.commit_id=tex->allyFgSourceCommit=2;
    auto t2=x.record(b,tag,layer);assert(t2&&b.acquire&&b.acquire->pVkSemaphore!=first_sem);x.submitted(*t2,12);
    tag.commit_id=tex->allyFgSourceCommit=3;assert(!x.record(c,tag,layer));assert(dispatches==2&&host_barriers==2&&descriptor_updates==2);
    x.note_completed(10);x.poll(42,3,surface);assert(x.diagnostic_count()==0);
    a.acquire.reset();a.release.reset();x.note_completed(11);x.poll(42,3,surface);
    for(int i=0;i<100&&x.diagnostic_count()==0;++i)std::this_thread::sleep_for(2ms);
    assert(x.diagnostic_count()==1);
    std::optional<SnapshotSlots::Ticket> t3;for(int i=0;i<100&&!t3;++i){x.poll(42,3,surface);t3=x.record(c,tag,layer);if(!t3)std::this_thread::sleep_for(2ms);}
    assert(t3&&c.acquire->pVkSemaphore==first_sem&&allocations==2&&sem_creates==2);x.submitted(*t3,13);
    b.acquire.reset();b.release.reset();c.acquire.reset();c.release.reset();x.note_completed(13);x.poll(0,0,nullptr);
    assert(x.shutdown());}
    assert(memory.empty()&&buffer_memory.empty()&&sem_destroys==2&&dispatches==3);
    {StockDownscale x;assert(x.init(code,sizeof(code),external_props));fail_import=true;assert(!x.record(a,tag,layer));assert(fcntl(last_dup,F_GETFD)==-1&&errno==EBADF);fail_import=false;assert(x.shutdown());}
    // Inject impossible stock retirement that still has the command's semaphore
    // ref. The diagnostic must quarantine, not reuse or approve shutdown. The
    // fixture clears that mock ref and manually frees its fake resources only.
    {StockDownscale x;assert(x.init(code,sizeof(code),external_props));auto t=x.record(a,tag,layer);assert(t);x.submitted(*t,20);
    x.note_completed(20);x.poll(42,3,surface);assert(!x.record(b,tag,layer));assert(!x.shutdown());
    a.acquire.reset();a.release.reset();}
    close(source_fd);assert(memory.empty());
}
