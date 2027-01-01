#include "early_rife_combined.hpp"
#include <cassert>
#include <vector>
using namespace allyfg::gamescope_integration;
namespace native {
template<class T>T h(uintptr_t n){return reinterpret_cast<T>(n);}
struct Fake {
    unsigned creates=0,destroys=0,submits=0,barriers=0,resets=0,copies=0;
    bool ready=false,submit_fail=false,valid=true,counter_ready=true;
    uint64_t now=1000;
    std::array<uint8_t,64> bytes{};
} f;
static void queue(VkDevice,uint32_t family,uint32_t index,VkQueue* out){assert(family==1&&index==0);*out=h<VkQueue>(3);}
static void families(VkPhysicalDevice,uint32_t* n,VkQueueFamilyProperties* p){*n=2;if(p){p[1].queueCount=1;p[1].queueFlags=VK_QUEUE_COMPUTE_BIT;}}
static void mem(VkPhysicalDevice,VkPhysicalDeviceMemoryProperties* p){p->memoryTypeCount=1;p->memoryHeapCount=1;p->memoryTypes[0].propertyFlags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;p->memoryHeaps[0].size=32*1024*1024;}
static VkResult pool(VkDevice,const VkCommandPoolCreateInfo* p,const VkAllocationCallbacks*,VkCommandPool* o){assert(p->queueFamilyIndex==1&&p->flags==VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT);++f.creates;*o=h<VkCommandPool>(4);return VK_SUCCESS;}
static void dp(VkDevice,VkCommandPool,const VkAllocationCallbacks*){++f.destroys;}
static VkResult cmd(VkDevice,const VkCommandBufferAllocateInfo* p,VkCommandBuffer* o){assert(p->commandBufferCount==1&&p->commandPool==h<VkCommandPool>(4));*o=h<VkCommandBuffer>(5);return VK_SUCCESS;}
static VkResult reset(VkCommandBuffer,VkCommandBufferResetFlags){++f.resets;return VK_SUCCESS;}
static VkResult begin(VkCommandBuffer,const VkCommandBufferBeginInfo* p){assert(p->flags==VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT);return VK_SUCCESS;}
static VkResult end(VkCommandBuffer){return VK_SUCCESS;}
static VkResult fence(VkDevice,const VkFenceCreateInfo*,const VkAllocationCallbacks*,VkFence* o){++f.creates;*o=h<VkFence>(6);return VK_SUCCESS;}
static void df(VkDevice,VkFence,const VkAllocationCallbacks*){++f.destroys;}
static VkResult rf(VkDevice,uint32_t n,const VkFence*){assert(n==1);return VK_SUCCESS;}
static VkResult fs(VkDevice,VkFence){return f.ready?VK_SUCCESS:VK_NOT_READY;}
static VkResult counter(VkDevice,VkSemaphore s,uint64_t* o){assert(s==h<VkSemaphore>(11));*o=f.counter_ready?9:8;return VK_SUCCESS;}
static VkResult buffer(VkDevice,const VkBufferCreateInfo* p,const VkAllocationCallbacks*,VkBuffer* o){assert(p->size==EarlyPrivateCopy::max_bytes&&p->usage==VK_BUFFER_USAGE_TRANSFER_DST_BIT);++f.creates;*o=h<VkBuffer>(7);return VK_SUCCESS;}
static void db(VkDevice,VkBuffer,const VkAllocationCallbacks*){++f.destroys;}
static void req(VkDevice,VkBuffer,VkMemoryRequirements* o){o->size=EarlyPrivateCopy::max_bytes;o->alignment=4096;o->memoryTypeBits=1;}
static VkResult alloc(VkDevice,const VkMemoryAllocateInfo* p,const VkAllocationCallbacks*,VkDeviceMemory* o){assert(p->memoryTypeIndex==0);++f.creates;*o=h<VkDeviceMemory>(8);return VK_SUCCESS;}
static void free_mem(VkDevice,VkDeviceMemory,const VkAllocationCallbacks*){++f.destroys;}
static VkResult bind(VkDevice,VkBuffer,VkDeviceMemory,VkDeviceSize offset){assert(!offset);return VK_SUCCESS;}
static VkResult map(VkDevice,VkDeviceMemory,VkDeviceSize,VkDeviceSize,VkMemoryMapFlags,void** p){*p=f.bytes.data();return VK_SUCCESS;}
static void unmap(VkDevice,VkDeviceMemory){}
static void barrier(VkCommandBuffer,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags,uint32_t,const VkMemoryBarrier*,uint32_t bn,const VkBufferMemoryBarrier* b,uint32_t in,const VkImageMemoryBarrier* i){
    const auto both=VK_PIPELINE_STAGE_TRANSFER_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
    switch(f.barriers++%3){case 0:assert(src==VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT&&dst==both&&in==1&&i->srcQueueFamilyIndex==VK_QUEUE_FAMILY_FOREIGN_EXT&&i->dstQueueFamilyIndex==1&&i->dstAccessMask==(VK_ACCESS_TRANSFER_READ_BIT|VK_ACCESS_SHADER_READ_BIT));break;
    case 1:assert(src==both&&dst==VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT&&in==1&&i->srcQueueFamilyIndex==1&&i->dstQueueFamilyIndex==VK_QUEUE_FAMILY_FOREIGN_EXT&&i->srcAccessMask==(VK_ACCESS_TRANSFER_READ_BIT|VK_ACCESS_SHADER_READ_BIT));break;
    default:assert(src==both&&dst==VK_PIPELINE_STAGE_HOST_BIT&&bn==2&&b[0].size==64&&b[0].dstAccessMask==VK_ACCESS_HOST_READ_BIT&&b[1].size==1179648&&b[1].srcAccessMask==VK_ACCESS_SHADER_WRITE_BIT&&b[1].dstAccessMask==VK_ACCESS_HOST_READ_BIT);}
}
static void copy(VkCommandBuffer,VkImage image,VkImageLayout layout,VkBuffer dest,uint32_t n,const VkBufferImageCopy* p){assert(image==h<VkImage>(10)&&layout==VK_IMAGE_LAYOUT_GENERAL&&dest==h<VkBuffer>(7)&&n==1&&p->imageExtent.width==4&&p->imageExtent.height==4&&!p->bufferRowLength);++f.copies;f.bytes.fill(0x71);}
static VkResult submit(VkQueue q,uint32_t n,const VkSubmitInfo* p,VkFence fence){assert(q==h<VkQueue>(3)&&n==1&&fence==h<VkFence>(6)&&p->waitSemaphoreCount==1&&*p->pWaitSemaphores==h<VkSemaphore>(11)&&*p->pWaitDstStageMask==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);auto* t=static_cast<const VkTimelineSemaphoreSubmitInfo*>(p->pNext);assert(t->waitSemaphoreValueCount==1&&*t->pWaitSemaphoreValues==9);++f.submits;return f.submit_fail?VK_ERROR_DEVICE_LOST:VK_SUCCESS;}
static bool lease(void*,const EarlyCopyLease& l) noexcept{return f.valid&&bool(l.keep_alive);}
static bool ticket(void*,const EarlyCopyTicket&) noexcept{return f.valid;}
static uint64_t clock_now(void*) noexcept{return f.now;}

}
namespace reduced {
static unsigned source_updates=0;
template<class T>T h(unsigned n){return reinterpret_cast<T>(uintptr_t(n));}
static unsigned calls,fail_at,live;static bool bad_limits;static uint8_t bytes[1179648];
static bool fail(){return ++calls==fail_at;}
template<class T>VkResult create(T* out){if(fail())return VK_ERROR_OUT_OF_HOST_MEMORY;*out=h<T>(++live+100);return VK_SUCCESS;}
#define CREATE(fn,Info,Type) static VkResult fn(VkDevice,const Info*,const VkAllocationCallbacks*,Type* out){return create(out);}
#define DESTROY(fn,Type) static void fn(VkDevice,Type,const VkAllocationCallbacks*){assert(live);--live;}
CREATE(sampler,VkSamplerCreateInfo,VkSampler) DESTROY(ds,VkSampler)
CREATE(set_layout,VkDescriptorSetLayoutCreateInfo,VkDescriptorSetLayout) DESTROY(dsl,VkDescriptorSetLayout)
CREATE(layout,VkPipelineLayoutCreateInfo,VkPipelineLayout) DESTROY(dl,VkPipelineLayout)
DESTROY(dshader,VkShaderModule) DESTROY(dp,VkPipeline) CREATE(pool,VkDescriptorPoolCreateInfo,VkDescriptorPool) DESTROY(dpool,VkDescriptorPool)
DESTROY(db,VkBuffer) CREATE(alloc,VkMemoryAllocateInfo,VkDeviceMemory) DESTROY(free_mem,VkDeviceMemory)
static VkResult shader(VkDevice,const VkShaderModuleCreateInfo* p,const VkAllocationCallbacks*,VkShaderModule* o){assert(p->codeSize==6884&&p->pCode==rife_private_spirv.data()&&p->pCode[0]==0x07230203);return create(o);}
static VkResult pipeline(VkDevice,VkPipelineCache,uint32_t n,const VkComputePipelineCreateInfo* p,const VkAllocationCallbacks*,VkPipeline* o){assert(n==1&&p->stage.stage==VK_SHADER_STAGE_COMPUTE_BIT&&p->layout&&p->stage.module);return create(o);}
static VkResult set(VkDevice,const VkDescriptorSetAllocateInfo* p,VkDescriptorSet* o){assert(p->descriptorSetCount==1&&p->descriptorPool);if(fail())return VK_ERROR_OUT_OF_HOST_MEMORY;*o=h<VkDescriptorSet>(99);return VK_SUCCESS;}
static void update(VkDevice,uint32_t n,const VkWriteDescriptorSet* w,uint32_t,const VkCopyDescriptorSet*){assert(n==1);if(w->dstBinding==1)assert(w->descriptorType==VK_DESCRIPTOR_TYPE_STORAGE_BUFFER&&w->pBufferInfo->range==1179648);else {assert(native::f.resets>=source_updates++);assert(w->dstBinding==0&&w->descriptorType==VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER&&w->pImageInfo->imageView==h<VkImageView>(12)&&w->pImageInfo->imageLayout==VK_IMAGE_LAYOUT_GENERAL);}}
static VkResult buffer(VkDevice,const VkBufferCreateInfo* p,const VkAllocationCallbacks*,VkBuffer* o){assert(p->size==1179648&&p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);return create(o);}
static void req(VkDevice,VkBuffer,VkMemoryRequirements* o){o->size=1179648;o->alignment=4096;o->memoryTypeBits=1;}
static VkResult bind(VkDevice,VkBuffer,VkDeviceMemory,VkDeviceSize){return fail()?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS;}
static VkResult map(VkDevice,VkDeviceMemory,VkDeviceSize,VkDeviceSize n,VkMemoryMapFlags,void** o){assert(n==1179648);if(fail())return VK_ERROR_MEMORY_MAP_FAILED;*o=bytes;return VK_SUCCESS;}
static void unmap(VkDevice,VkDeviceMemory){}
static void props(VkPhysicalDevice,VkPhysicalDeviceProperties* p){auto& l=p->limits;l.maxComputeWorkGroupSize[0]=l.maxComputeWorkGroupSize[1]=16;l.maxComputeWorkGroupSize[2]=1;l.maxComputeWorkGroupInvocations=bad_limits?255:256;l.maxComputeWorkGroupCount[0]=24;l.maxComputeWorkGroupCount[1]=16;l.maxComputeWorkGroupCount[2]=1;l.maxStorageBufferRange=1179648;l.maxBoundDescriptorSets=l.maxPerStageDescriptorSamplers=l.maxPerStageDescriptorSampledImages=l.maxPerStageDescriptorStorageBuffers=l.maxDescriptorSetSamplers=l.maxDescriptorSetSampledImages=l.maxDescriptorSetStorageBuffers=1;l.maxPerStageResources=2;}

}
static VkResult both_buffer(VkDevice d,const VkBufferCreateInfo* p,const VkAllocationCallbacks* a,VkBuffer* o){return p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT?reduced::buffer(d,p,a,o):native::buffer(d,p,a,o);}
static void both_destroy(VkDevice d,VkBuffer b,const VkAllocationCallbacks* a){if(b==native::h<VkBuffer>(7))native::db(d,b,a);else reduced::db(d,b,a);}
static void both_requirements(VkDevice d,VkBuffer b,VkMemoryRequirements* o){if(b==native::h<VkBuffer>(7))native::req(d,b,o);else reduced::req(d,b,o);}
static VkResult both_alloc(VkDevice d,const VkMemoryAllocateInfo* p,const VkAllocationCallbacks* a,VkDeviceMemory* o){return p->allocationSize==rife_capture_bytes?reduced::alloc(d,p,a,o):native::alloc(d,p,a,o);}
static void both_free(VkDevice d,VkDeviceMemory m,const VkAllocationCallbacks* a){if(m==native::h<VkDeviceMemory>(8))native::free_mem(d,m,a);else reduced::free_mem(d,m,a);}
static VkResult both_bind(VkDevice d,VkBuffer b,VkDeviceMemory m,VkDeviceSize o){return b==native::h<VkBuffer>(7)?native::bind(d,b,m,o):reduced::bind(d,b,m,o);}
static VkResult both_map(VkDevice d,VkDeviceMemory m,VkDeviceSize o,VkDeviceSize n,VkMemoryMapFlags f,void** p){return n==rife_capture_bytes?reduced::map(d,m,o,n,f,p):native::map(d,m,o,n,f,p);}
static void both_unmap(VkDevice d,VkDeviceMemory m){if(m==native::h<VkDeviceMemory>(8))native::unmap(d,m);else reduced::unmap(d,m);}
static unsigned dispatches=0;static bool corrupt=false;
static void bind_pipeline(VkCommandBuffer,VkPipelineBindPoint p,VkPipeline pipeline){assert(p==VK_PIPELINE_BIND_POINT_COMPUTE&&pipeline);}
static void bind_sets(VkCommandBuffer,VkPipelineBindPoint p,VkPipelineLayout layout,uint32_t first,uint32_t n,const VkDescriptorSet* s,uint32_t offsets,const uint32_t*){assert(p==VK_PIPELINE_BIND_POINT_COMPUTE&&layout&&!first&&n==1&&*s&&!offsets);}
static void dispatch(VkCommandBuffer,uint32_t x,uint32_t y,uint32_t z){assert(x==24&&y==16&&z==1);++dispatches;std::memset(reduced::bytes,0,sizeof(reduced::bytes));if(corrupt)reduced::bytes[3]=0x7f;}
int main(){
    using namespace native;
    EarlyCopyDispatch d{queue,families,mem,pool,dp,cmd,reset,begin,end,fence,df,rf,fs,counter,both_buffer,both_destroy,both_requirements,both_alloc,both_free,both_bind,both_map,both_unmap,barrier,copy,submit};
    EarlyRifeDispatch rd{reduced::props,reduced::sampler,reduced::ds,reduced::set_layout,reduced::dsl,reduced::layout,reduced::dl,reduced::shader,reduced::dshader,reduced::pipeline,reduced::dp,reduced::pool,reduced::dpool,reduced::set,reduced::update};
    EarlyRifeCommands commands{bind_pipeline,bind_sets,dispatch};
    EarlyCopyDevice dev{h<VkPhysicalDevice>(1),h<VkDevice>(2),h<VkQueue>(3),1,true,true};
    RifeCaptureEpochTracker tracker;int surface=0,connector=0;RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto make=[&](uint64_t id){auto frame=tracker.observe(source,id,900+id,1000);EarlyCopyLease l{};
        l.ticket={frame,id,41,1,2000};l.observed={EarlyAcquireState::SignalledNoReservation,{frame.generation,frame.revocation,id,900+id,frame.observed_serial},9,9};
        l.device=dev.device;l.image=h<VkImage>(10);l.acquire=h<VkSemaphore>(11);l.acquire_point=9;l.layout=VK_IMAGE_LAYOUT_GENERAL;l.foreign_family=VK_QUEUE_FAMILY_FOREIGN_EXT;
        l.raw={{l.image,h<VkImageView>(12),VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,{},0,1},VK_FORMAT_FEATURE_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT};l.color=raw_source_color({},false);l.stock_linear_view=true;l.keep_alive=std::make_shared<int>(17);return l;};
    {
        EarlyRifeCombinedCopy owner(d,dev,tracker,lease,ticket,clock_now,nullptr,rd,commands);assert(owner.init());
        auto l=make(1);auto exact=l.ticket;std::weak_ptr<const void> held=l.keep_alive;assert(owner.submit(std::move(l))==EarlyCopySubmit::Accepted&&dispatches==1&&f.submits==1);
        std::array<uint8_t,64> out{};std::vector<uint8_t> rgb(rife_capture_bytes,0xff);assert(!owner.copy_completed(exact,out,rgb)&&!held.expired());f.ready=true;assert(owner.poll()==EarlyCopyState::Ready&&held.expired());assert(!owner.copy_completed(exact,out));assert(owner.copy_completed(exact,out,rgb)&&out[0]==0x71&&rgb[0]==0);
        corrupt=true;auto invalid=make(2);auto bad=invalid.ticket;assert(owner.submit(std::move(invalid))==EarlyCopySubmit::Accepted&&dispatches==2);assert(owner.poll()==EarlyCopyState::Idle&&!owner.copy_completed(bad,out,rgb));
        corrupt=false;f.ready=false;auto canceled=make(3);held=canceled.keep_alive;assert(owner.submit(std::move(canceled))==EarlyCopySubmit::Accepted);owner.cancel();assert(!owner.shutdown()&&!held.expired());f.ready=true;assert(owner.poll()==EarlyCopyState::Idle&&held.expired());assert(owner.shutdown()&&reduced::live==0&&f.creates==f.destroys);
    }
    {EarlyRifeCombinedCopy owner(d,dev,tracker,lease,ticket,clock_now,nullptr,rd,commands);assert(owner.init());auto l=make(4);f.submit_fail=true;assert(owner.submit(std::move(l))==EarlyCopySubmit::Fault&&!owner.shutdown());}assert(reduced::live==7&&f.creates-f.destroys==4&&dispatches==4&&f.submits==4);
}
