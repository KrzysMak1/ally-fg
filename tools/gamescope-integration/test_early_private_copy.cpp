#include "early_private_copy.hpp"
#include <cassert>
using namespace allyfg::gamescope_integration;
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
    switch(f.barriers++%3){case 0:assert(src==VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT&&dst==VK_PIPELINE_STAGE_TRANSFER_BIT&&in==1&&i->srcQueueFamilyIndex==VK_QUEUE_FAMILY_FOREIGN_EXT&&i->dstQueueFamilyIndex==1&&i->newLayout==VK_IMAGE_LAYOUT_GENERAL);break;
    case 1:assert(src==VK_PIPELINE_STAGE_TRANSFER_BIT&&dst==VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT&&in==1&&i->srcQueueFamilyIndex==1&&i->dstQueueFamilyIndex==VK_QUEUE_FAMILY_FOREIGN_EXT);break;
    default:assert(src==VK_PIPELINE_STAGE_TRANSFER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT&&bn==1&&b->size==64&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);}
}
static void copy(VkCommandBuffer,VkImage image,VkImageLayout layout,VkBuffer dest,uint32_t n,const VkBufferImageCopy* p){assert(image==h<VkImage>(10)&&layout==VK_IMAGE_LAYOUT_GENERAL&&dest==h<VkBuffer>(7)&&n==1&&p->imageExtent.width==4&&p->imageExtent.height==4&&!p->bufferRowLength);++f.copies;f.bytes.fill(0x71);}
static VkResult submit(VkQueue q,uint32_t n,const VkSubmitInfo* p,VkFence fence){assert(q==h<VkQueue>(3)&&n==1&&fence==h<VkFence>(6)&&p->waitSemaphoreCount==1&&*p->pWaitSemaphores==h<VkSemaphore>(11)&&*p->pWaitDstStageMask==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);auto* t=static_cast<const VkTimelineSemaphoreSubmitInfo*>(p->pNext);assert(t->waitSemaphoreValueCount==1&&*t->pWaitSemaphoreValues==9);++f.submits;return f.submit_fail?VK_ERROR_DEVICE_LOST:VK_SUCCESS;}
static bool lease(void*,const EarlyCopyLease& l) noexcept{return f.valid&&bool(l.keep_alive);}
static bool ticket(void*,const EarlyCopyTicket&) noexcept{return f.valid;}
static uint64_t clock_now(void*) noexcept{return f.now;}
int main(){
    EarlyCopyDispatch d{queue,families,mem,pool,dp,cmd,reset,begin,end,fence,df,rf,fs,counter,buffer,db,req,alloc,free_mem,bind,map,unmap,barrier,copy,submit};
    EarlyCopyDevice dev{h<VkPhysicalDevice>(1),h<VkDevice>(2),h<VkQueue>(3),1,true,true};
    RifeCaptureEpochTracker tracker;int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto make=[&](uint64_t id){auto frame=tracker.observe(source,id,900+id,1000);EarlyCopyLease l{};
        l.ticket={frame,id,41,1,2000};l.observed={EarlyAcquireState::SignalledNoReservation,{frame.generation,frame.revocation,id,900+id,frame.observed_serial},9,9};
        l.device=dev.device;l.image=h<VkImage>(10);l.acquire=h<VkSemaphore>(11);l.acquire_point=9;l.layout=VK_IMAGE_LAYOUT_GENERAL;l.foreign_family=VK_QUEUE_FAMILY_FOREIGN_EXT;
        l.raw={{l.image,h<VkImageView>(12),VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,{},0,1},VK_FORMAT_FEATURE_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT};
        l.color=raw_source_color({},false);l.stock_linear_view=true;l.keep_alive=std::make_shared<int>(17);return l;};
    {
        EarlyPrivateCopy owner(d,dev,tracker,lease,ticket,clock_now,nullptr);assert(owner.init());auto l=make(1);auto exact=l.ticket;std::weak_ptr<const void> held=l.keep_alive;
        l.ticket.reservation=0;assert(owner.submit(std::move(l))==EarlyCopySubmit::Held&&f.submits==0);l.ticket.reservation=41;
        l.layout=VK_IMAGE_LAYOUT_UNDEFINED;assert(owner.submit(std::move(l))==EarlyCopySubmit::Held&&f.submits==0);l.layout=VK_IMAGE_LAYOUT_GENERAL;
        f.valid=false;assert(owner.submit(std::move(l))==EarlyCopySubmit::Held&&f.submits==0);f.valid=true;
        f.counter_ready=false;assert(owner.submit(std::move(l))==EarlyCopySubmit::Held&&f.submits==0);f.counter_ready=true;
        assert(owner.submit(std::move(l))==EarlyCopySubmit::Accepted&&f.submits==1&&!held.expired());assert(owner.poll()==EarlyCopyState::Pending&&!held.expired());
        std::array<uint8_t,64> out{};assert(!owner.copy_completed(exact,out));f.ready=true;assert(owner.poll()==EarlyCopyState::Ready&&held.expired());assert(owner.copy_completed(exact,out)&&out[0]==0x71);
        auto second=make(2);held=second.keep_alive;f.ready=false;assert(owner.submit(std::move(second))==EarlyCopySubmit::Accepted);owner.cancel();assert(!owner.shutdown()&&owner.poll()==EarlyCopyState::Pending&&!held.expired());f.ready=true;assert(owner.poll()==EarlyCopyState::Idle&&held.expired());assert(owner.shutdown());assert(f.creates==f.destroys);
    }
    {
        EarlyPrivateCopy owner(d,dev,tracker,lease,ticket,clock_now,nullptr);assert(owner.init());auto third=make(3);std::weak_ptr<const void> held=third.keep_alive;f.submit_fail=true;
        assert(owner.submit(std::move(third))==EarlyCopySubmit::Fault&&owner.state()==EarlyCopyState::Quarantined&&!held.expired());assert(!owner.shutdown());
    }
    assert(f.creates-f.destroys==4&&f.submits==3); // mock unknown GPU use deliberately quarantined
}
