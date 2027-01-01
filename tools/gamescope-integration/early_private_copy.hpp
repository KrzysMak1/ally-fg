#pragma once
#include "early_acquire_readiness.hpp"
#include "raw_image_capability.hpp"
#include "raw_sdr_admission.hpp"
#include "rife_capture_profile.hpp"
#include <utility>
#include <array>
#include <bit>
#include <cstring>
#include <memory>
#include <span>
#include <thread>

namespace allyfg::gamescope_integration {
// No stock owner can currently construct an admitted lease. These are
// trusted native owner inputs, not flags, serialized records, or evidence
// inferred from the read-only acquire query. This owner is never active in
// stock Gamescope; it only implements the conditional Vulkan copy itself.
struct EarlyCopyTicket {
    RifeFrameIdentity frame{};
    uint64_t lease=0,reservation=0,connector_epoch=0,deadline=0;
    friend bool operator==(const EarlyCopyTicket&,const EarlyCopyTicket&)=default;
};
struct EarlyCopyLease {
    EarlyCopyTicket ticket{};
    EarlyAcquireObservation observed{};
    VkDevice device=VK_NULL_HANDLE;
    VkImage image=VK_NULL_HANDLE;
    VkSemaphore acquire=VK_NULL_HANDLE; // exact imported, permanent timeline payload
    uint64_t acquire_point=0;
    VkImageLayout layout=VK_IMAGE_LAYOUT_UNDEFINED;
    uint32_t foreign_family=VK_QUEUE_FAMILY_IGNORED;
    RawSampleCapability raw{};
    RawSdrEvidence color{};
    bool stock_linear_view=false;
    // MUST own exact live commit/texture, client release point and imported
    // semaphore, plus source access lease, through completion/reset. This
    // does not mint them. Independent owner must serialize ownership handoff
    // vs stock and keep the original stock release ref if stock still needs B.
    std::shared_ptr<const void> keep_alive;
};
struct EarlyCopyDevice {
    VkPhysicalDevice physical=VK_NULL_HANDLE;
    VkDevice device=VK_NULL_HANDLE;
    VkQueue queue=VK_NULL_HANDLE;
    uint32_t family=VK_QUEUE_FAMILY_IGNORED;
    // Actual logical device creation evidence, not advertised capabilities.
    bool foreign_enabled=false,timeline_enabled=false;
};
struct EarlyCopyDispatch {
    PFN_vkGetDeviceQueue get_queue=nullptr;
    PFN_vkGetPhysicalDeviceQueueFamilyProperties families=nullptr;
    PFN_vkGetPhysicalDeviceMemoryProperties memory_properties=nullptr;
    PFN_vkCreateCommandPool create_pool=nullptr;
    PFN_vkDestroyCommandPool destroy_pool=nullptr;
    PFN_vkAllocateCommandBuffers alloc_cmd=nullptr;
    PFN_vkResetCommandBuffer reset_cmd=nullptr;
    PFN_vkBeginCommandBuffer begin=nullptr;
    PFN_vkEndCommandBuffer end=nullptr;
    PFN_vkCreateFence create_fence=nullptr;
    PFN_vkDestroyFence destroy_fence=nullptr;
    PFN_vkResetFences reset_fence=nullptr;
    PFN_vkGetFenceStatus fence_status=nullptr;
    PFN_vkGetSemaphoreCounterValue counter=nullptr;
    PFN_vkCreateBuffer create_buffer=nullptr;
    PFN_vkDestroyBuffer destroy_buffer=nullptr;
    PFN_vkGetBufferMemoryRequirements requirements=nullptr;
    PFN_vkAllocateMemory allocate=nullptr;
    PFN_vkFreeMemory free_memory=nullptr;
    PFN_vkBindBufferMemory bind=nullptr;
    PFN_vkMapMemory map=nullptr;
    PFN_vkUnmapMemory unmap=nullptr;
    PFN_vkCmdPipelineBarrier barrier=nullptr;
    PFN_vkCmdCopyImageToBuffer copy=nullptr;
    PFN_vkQueueSubmit submit=nullptr;
};
enum class EarlyCopyState {Fresh,Idle,Pending,Ready,Closed,Quarantined};
enum class EarlyCopySubmit {Accepted,Busy,Held,Fault};
struct EarlyNoReduced { static constexpr bool enabled=false; EarlyNoReduced(EarlyCopyDispatch,EarlyCopyDevice) noexcept {} };
template<class Reduced=EarlyNoReduced> class EarlyCopyOwner {
public:
    static constexpr VkDeviceSize max_bytes=1920ull*1080ull*4ull;
    static constexpr VkDeviceSize max_allocation=16ull*1024ull*1024ull;
    // These callbacks must be actual trusted, bounded current owner evidence.
    // Lease check asserts the actual GENERAL/FOREIGN exclusive source lease,
    // exact imported timeline, queue external synchronization and reservation
    // through the one submit; ticket check asserts live reservation/current.
    using LeaseCurrent=bool(*)(void*,const EarlyCopyLease&) noexcept;
    using TicketCurrent=bool(*)(void*,const EarlyCopyTicket&) noexcept;
    using Clock=uint64_t(*)(void*) noexcept;
    template<class... Args> EarlyCopyOwner(const EarlyCopyDispatch& dispatch,EarlyCopyDevice device,
                     const RifeCaptureEpochTracker& tracker,LeaseCurrent lease_current,
                     TicketCurrent ticket_current,Clock clock,void* context,Args&&... args) noexcept:
        d_(dispatch),dev_(device),tracker_(tracker),lease_current_(lease_current),ticket_current_(ticket_current),clock_(clock),context_(context),owner_(std::this_thread::get_id()),reduced_(dispatch,device,std::forward<Args>(args)... ){}
    EarlyCopyOwner(const EarlyCopyOwner&)=delete;
    EarlyCopyOwner& operator=(const EarlyCopyOwner&)=delete;
    ~EarlyCopyOwner(){
        // Cannot release an unresolved source lease or destroy in-flight
        // Vulkan resources. Actual device/lease owner must resolve teardown;
        // defensive process-lifetime quarantine is deliberately a leak.
        if(state_==EarlyCopyState::Pending||state_==EarlyCopyState::Quarantined){if constexpr(Reduced::enabled)reduced_.quarantine();(void)pending_.release();return;}
        if(on_owner())cleanup();
    }
    EarlyCopyState state() const noexcept {return state_;} // owner only
    bool init() noexcept {
        if(!on_owner()||state_!=EarlyCopyState::Fresh)return false;
        state_=EarlyCopyState::Closed;
        if(!dev_.device||!dev_.physical||!dev_.queue||dev_.family>=VK_QUEUE_FAMILY_FOREIGN_EXT||
           !dev_.foreign_enabled||!dev_.timeline_enabled||!lease_current_||!ticket_current_||!clock_||
           std::endian::native!=std::endian::little||!functions())return false;
        uint32_t count=0;d_.families(dev_.physical,&count,nullptr);
        if(!count||count>64||dev_.family>=count)return false;
        std::array<VkQueueFamilyProperties,64> props{};const auto expected=count;
        d_.families(dev_.physical,&count,props.data());
        if(count!=expected||!props[dev_.family].queueCount||
           !(props[dev_.family].queueFlags&(VK_QUEUE_TRANSFER_BIT|VK_QUEUE_COMPUTE_BIT|VK_QUEUE_GRAPHICS_BIT)))return false;
        VkQueue actual=VK_NULL_HANDLE;d_.get_queue(dev_.device,dev_.family,0,&actual);if(actual!=dev_.queue)return false;
        pending_.reset(new(std::nothrow) EarlyCopyLease());if(!pending_)return false;
        VkCommandPoolCreateInfo pool{};pool.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
        pool.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;pool.queueFamilyIndex=dev_.family;
        VkCommandBufferAllocateInfo cmd{};cmd.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
        cmd.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;cmd.commandBufferCount=1;
        VkFenceCreateInfo fence{};fence.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
        VkBufferCreateInfo buffer{};buffer.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        buffer.size=max_bytes;buffer.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;buffer.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        auto fail=[&]() noexcept {cleanup();return false;};
        if(d_.create_pool(dev_.device,&pool,nullptr,&pool_)!=VK_SUCCESS||!pool_)return fail();
        cmd.commandPool=pool_;
        if(d_.alloc_cmd(dev_.device,&cmd,&cmd_)!=VK_SUCCESS||!cmd_||
           d_.create_fence(dev_.device,&fence,nullptr,&fence_)!=VK_SUCCESS||!fence_||
           d_.create_buffer(dev_.device,&buffer,nullptr,&buffer_)!=VK_SUCCESS||!buffer_)return fail();
        VkMemoryRequirements req{};d_.requirements(dev_.device,buffer_,&req);
        if(req.size<max_bytes||req.size>max_allocation||!req.alignment||!req.memoryTypeBits)return fail();
        VkPhysicalDeviceMemoryProperties memory{};d_.memory_properties(dev_.physical,&memory);
        if(memory.memoryTypeCount>VK_MAX_MEMORY_TYPES||memory.memoryHeapCount>VK_MAX_MEMORY_HEAPS)return fail();
        uint32_t type=UINT32_MAX;
        for(uint32_t i=0;i<memory.memoryTypeCount;++i){const auto& m=memory.memoryTypes[i];
            constexpr auto flags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
            if((req.memoryTypeBits&(1u<<i))&&(m.propertyFlags&flags)==flags&&m.heapIndex<memory.memoryHeapCount&&memory.memoryHeaps[m.heapIndex].size>=req.size){type=i;break;}}
        if(type==UINT32_MAX)return fail();
        VkMemoryAllocateInfo alloc{};alloc.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;alloc.allocationSize=req.size;alloc.memoryTypeIndex=type;
        if(d_.allocate(dev_.device,&alloc,nullptr,&memory_)!=VK_SUCCESS||!memory_||
           d_.bind(dev_.device,buffer_,memory_,0)!=VK_SUCCESS||d_.map(dev_.device,memory_,0,max_bytes,0,&mapped_)!=VK_SUCCESS||!mapped_)return fail();
        if constexpr(Reduced::enabled)if(!reduced_.init())return fail();
        state_=EarlyCopyState::Idle;return true;
    }
    // Sole synchronized Vulkan/stock queue owner, never a worker or render
    // callback. The driver call itself has no hard wall-clock guarantee.
    // No queue/fence wait or descriptor/upload ring access.
    EarlyCopySubmit submit(EarlyCopyLease&& l) noexcept {
        if(!on_owner()||state_!=EarlyCopyState::Idle)return EarlyCopySubmit::Busy;
        if(!valid(l)||!current(l.ticket)||!lease_current_(context_,l)||!current(l.ticket))return EarlyCopySubmit::Held;
        uint64_t signalled=0;
        const auto query=d_.counter(dev_.device,l.acquire,&signalled);
        if(query==VK_ERROR_DEVICE_LOST){state_=EarlyCopyState::Quarantined;return EarlyCopySubmit::Fault;}
        if(query!=VK_SUCCESS||signalled<l.acquire_point||!current(l.ticket)||!lease_current_(context_,l)||!current(l.ticket))return EarlyCopySubmit::Held;
        // Move exact source hold before recording. Any uncertain GPU use
        // preserves it; no copy or allocation is made by this class here.
        *pending_=std::move(l);discarded_=false;
        last_lease_=pending_->ticket.lease;
        last_commit_=pending_->ticket.frame.real.commit_id;
        auto abandon=[&]() noexcept {
            if(d_.reset_cmd(cmd_,0)!=VK_SUCCESS){state_=EarlyCopyState::Quarantined;return EarlyCopySubmit::Fault;}
            *pending_={};return EarlyCopySubmit::Held;
        };
        VkCommandBufferBeginInfo begin{};begin.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;begin.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        if(d_.reset_fence(dev_.device,1,&fence_)!=VK_SUCCESS||d_.begin(cmd_,&begin)!=VK_SUCCESS){state_=EarlyCopyState::Quarantined;return EarlyCopySubmit::Fault;}
        const auto& p=*pending_;const auto& domain=p.ticket.frame.real.domain;
        VkImageMemoryBarrier acquire{};acquire.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
        acquire.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
        if constexpr(Reduced::enabled)acquire.dstAccessMask|=VK_ACCESS_SHADER_READ_BIT;
        acquire.oldLayout=acquire.newLayout=VK_IMAGE_LAYOUT_GENERAL;
        acquire.srcQueueFamilyIndex=VK_QUEUE_FAMILY_FOREIGN_EXT;acquire.dstQueueFamilyIndex=dev_.family;
        acquire.image=p.image;acquire.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        const VkPipelineStageFlags read_stages=VK_PIPELINE_STAGE_TRANSFER_BIT|(Reduced::enabled?VkPipelineStageFlags(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT):0u);
        d_.barrier(cmd_,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,read_stages,0,0,nullptr,0,nullptr,1,&acquire);
        VkBufferImageCopy copy{};copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={domain.width,domain.height,1};
        d_.copy(cmd_,p.image,VK_IMAGE_LAYOUT_GENERAL,buffer_,1,&copy);
        if constexpr(Reduced::enabled)reduced_.record(cmd_,p.raw.view);
        VkImageMemoryBarrier release=acquire;release.srcAccessMask=acquire.dstAccessMask;release.dstAccessMask=0;
        release.srcQueueFamilyIndex=dev_.family;release.dstQueueFamilyIndex=VK_QUEUE_FAMILY_FOREIGN_EXT;
        d_.barrier(cmd_,read_stages,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,0,0,nullptr,0,nullptr,1,&release);
        VkBufferMemoryBarrier host{};host.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
        host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        host.srcQueueFamilyIndex=host.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;host.buffer=buffer_;host.size=VkDeviceSize(domain.width)*domain.height*4;
        if constexpr(Reduced::enabled){
            std::array<VkBufferMemoryBarrier,2> both{host,reduced_.host_barrier()};
            d_.barrier(cmd_,read_stages,VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,2,both.data(),0,nullptr);
        }else d_.barrier(cmd_,read_stages,VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&host,0,nullptr);
        if(d_.end(cmd_)!=VK_SUCCESS){state_=EarlyCopyState::Quarantined;return EarlyCopySubmit::Fault;}
        if(!current(p.ticket)||!lease_current_(context_,p)||!current(p.ticket))return abandon();
        // Counter was already signalled, but still include the exact same
        // imported semaphore/value wait for the GPU memory dependency.
        VkTimelineSemaphoreSubmitInfo timeline{};timeline.sType=VK_STRUCTURE_TYPE_TIMELINE_SEMAPHORE_SUBMIT_INFO;
        timeline.waitSemaphoreValueCount=1;timeline.pWaitSemaphoreValues=&p.acquire_point;
        VkPipelineStageFlags stage=VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        VkSubmitInfo submit{};submit.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO;submit.pNext=&timeline;
        submit.waitSemaphoreCount=1;submit.pWaitSemaphores=&p.acquire;submit.pWaitDstStageMask=&stage;submit.commandBufferCount=1;submit.pCommandBuffers=&cmd_;
        if(d_.submit(dev_.queue,1,&submit,fence_)!=VK_SUCCESS){state_=EarlyCopyState::Quarantined;return EarlyCopySubmit::Fault;}
        state_=EarlyCopyState::Pending;if(!current(p.ticket))discarded_=true;
        return EarlyCopySubmit::Accepted;
    }
    // Cancellation never waits or signals a client release; hold pending
    // resources through the actual fence and reset. Owner only.
    void cancel() noexcept {if(on_owner()){discarded_=true;if(state_==EarlyCopyState::Ready){ready_={};state_=EarlyCopyState::Idle;}}}
    EarlyCopyState poll() noexcept {
        if(!on_owner()||state_!=EarlyCopyState::Pending)return state_;
        if(!current(pending_->ticket))discarded_=true;
        const auto result=d_.fence_status(dev_.device,fence_);
        if(result==VK_NOT_READY)return state_;
        if(result!=VK_SUCCESS||d_.reset_cmd(cmd_,0)!=VK_SUCCESS){state_=EarlyCopyState::Quarantined;return state_;}
        auto ticket=pending_->ticket;
        if(!current(ticket))discarded_=true;
        if constexpr(Reduced::enabled)if(!discarded_&&!reduced_.valid_words())discarded_=true;
        *pending_={}; // confirmed queue release and command reset, drop source hold
        if(discarded_||!current(ticket)){state_=EarlyCopyState::Idle;return state_;}
        ready_=ticket;state_=EarlyCopyState::Ready;return state_;
    }
    // OFF timing-critical thread, serialized owner only. Explicit caller
    // buffer; no borrowed mapped pointer escapes, no raw stdout or NPU.
    bool copy_completed(const EarlyCopyTicket& ticket,std::span<uint8_t> dst) noexcept {
        if constexpr(Reduced::enabled)return false; // never publish partial compound data
        if(!on_owner()||state_!=EarlyCopyState::Ready||ready_!=ticket)return false;
        const auto& domain=ticket.frame.real.domain;const size_t bytes=size_t(domain.width)*domain.height*4;
        if(!current(ticket)||!dst.data()||dst.size()!=bytes){cancel();return false;}
        std::memcpy(dst.data(),mapped_,bytes);const bool valid=current(ticket);
        if(!valid)std::memset(dst.data(),0,bytes);
        cancel();return valid;
    }
    bool copy_completed(const EarlyCopyTicket& ticket,std::span<uint8_t> dst,std::span<uint8_t> fp32) noexcept requires(Reduced::enabled) {
        if(!on_owner()||state_!=EarlyCopyState::Ready||ready_!=ticket)return false;
        const auto& domain=ticket.frame.real.domain;const size_t bytes=size_t(domain.width)*domain.height*4;
        const auto a=reinterpret_cast<uintptr_t>(dst.data()),b=reinterpret_cast<uintptr_t>(fp32.data());
        if(!current(ticket)||!a||!b||dst.size()!=bytes||fp32.size()!=rife_capture_bytes||
           dst.size()>UINTPTR_MAX-a||fp32.size()>UINTPTR_MAX-b||(a<b+fp32.size()&&b<a+dst.size())){cancel();return false;}
        std::memcpy(dst.data(),mapped_,bytes);reduced_.copy(fp32);
        const bool ok=current(ticket);if(!ok){std::memset(dst.data(),0,bytes);std::memset(fp32.data(),0,fp32.size());}cancel();return ok;
    }
    bool shutdown() noexcept {
        if(!on_owner()||state_==EarlyCopyState::Pending||state_==EarlyCopyState::Quarantined)return false;
        cleanup();state_=EarlyCopyState::Closed;return true;
    }
private:
    bool on_owner() const noexcept {return std::this_thread::get_id()==owner_;}
    bool current(const EarlyCopyTicket& t) const noexcept {
        const auto& f=t.frame;const auto now=clock_(context_);
        const auto expected=std::optional<RifeCurrentStamp>{{f.generation,f.revocation,f.real.commit_id,f.real.ready_ns,f.observed_serial}};
        if(!now||now<f.real.ready_ns||t.deadline<=now||t.deadline-f.real.ready_ns>250'000'000ull||tracker_.current()!=expected||!ticket_current_(context_,t))return false;
        const auto after=clock_(context_);return after>=now&&after<t.deadline&&tracker_.current()==expected;
    }
    bool valid(const EarlyCopyLease& l) const noexcept {
        const auto& t=l.ticket;const auto& f=t.frame;const auto& r=f.real;const auto& domain=r.domain;const auto& p=l.raw;
        constexpr auto features=VK_FORMAT_FEATURE_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
        return f&&t.lease>last_lease_&&r.commit_id>last_commit_&&t.reservation&&t.connector_epoch&&domain.app_id&&domain.window_seq&&domain.sdr_bgra8&&
            domain.surface_epoch==f.generation&&domain.geometry_epoch==f.generation&&domain.display_epoch==f.generation&&domain.width>=2&&domain.height>=2&&domain.width<=1920&&domain.height<=1080&&
            r.from_real_surface&&r.done&&!r.abandoned&&r.base_plane&&l.keep_alive&&l.device==dev_.device&&l.image&&l.acquire&&l.acquire_point&&
            l.layout==VK_IMAGE_LAYOUT_GENERAL&&l.foreign_family==VK_QUEUE_FAMILY_FOREIGN_EXT&&
            l.observed.state==EarlyAcquireState::SignalledNoReservation&&l.observed.stamp==RifeCurrentStamp{f.generation,f.revocation,r.commit_id,r.ready_ns,f.observed_serial}&&
            l.observed.point==l.acquire_point&&l.observed.signalled>=l.acquire_point&&p.image==l.image&&p.view&&p.image_format==VK_FORMAT_B8G8R8A8_UNORM&&
            p.view_format==p.image_format&&p.tiling==VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT&&p.modifier_plane_count>=1&&p.modifier_plane_count<=4&&identity_components(p.components)&&
            (p.usage&(VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT))==(VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT)&&(p.features&features)==features&&
            raw_sdr_admitted(p.image_format,l.stock_linear_view,l.color);
    }
    bool functions() const noexcept {return d_.get_queue&&d_.families&&d_.memory_properties&&d_.create_pool&&d_.destroy_pool&&d_.alloc_cmd&&d_.reset_cmd&&d_.begin&&d_.end&&d_.create_fence&&d_.destroy_fence&&d_.reset_fence&&d_.fence_status&&d_.counter&&d_.create_buffer&&d_.destroy_buffer&&d_.requirements&&d_.allocate&&d_.free_memory&&d_.bind&&d_.map&&d_.unmap&&d_.barrier&&d_.copy&&d_.submit;}
    void cleanup() noexcept {
        if constexpr(Reduced::enabled)reduced_.cleanup();
        if(pool_)d_.destroy_pool(dev_.device,pool_,nullptr);
        if(fence_)d_.destroy_fence(dev_.device,fence_,nullptr);
        if(mapped_)d_.unmap(dev_.device,memory_);
        if(buffer_)d_.destroy_buffer(dev_.device,buffer_,nullptr);
        if(memory_)d_.free_memory(dev_.device,memory_,nullptr);
        pool_=VK_NULL_HANDLE;cmd_=VK_NULL_HANDLE;fence_=VK_NULL_HANDLE;mapped_=nullptr;buffer_=VK_NULL_HANDLE;memory_=VK_NULL_HANDLE;pending_.reset();
    }
    const EarlyCopyDispatch d_;const EarlyCopyDevice dev_;const RifeCaptureEpochTracker& tracker_;
    const LeaseCurrent lease_current_;const TicketCurrent ticket_current_;const Clock clock_;void* const context_;const std::thread::id owner_;
    EarlyCopyState state_=EarlyCopyState::Fresh;bool discarded_=false;uint64_t last_lease_=0,last_commit_=0;
    VkCommandPool pool_=VK_NULL_HANDLE;VkCommandBuffer cmd_=VK_NULL_HANDLE;VkFence fence_=VK_NULL_HANDLE;VkBuffer buffer_=VK_NULL_HANDLE;VkDeviceMemory memory_=VK_NULL_HANDLE;void* mapped_=nullptr;
    std::unique_ptr<EarlyCopyLease> pending_;EarlyCopyTicket ready_{};
    Reduced reduced_;
};
using EarlyPrivateCopy=EarlyCopyOwner<>;
}
