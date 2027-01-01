#pragma once
// Standalone Stage7 co-recording candidate, not included by any stock patch.
#include "../rendervulkan.hpp"
#include "raw_image_capability.hpp"
#include "raw_sdr_admission.hpp"
#include "rife_stage4_adapter.hpp"
#include <array>
#include <atomic>
#include <bit>
#include <cstring>
#include <memory>
#include <new>
#include <span>

namespace allyfg::gamescope_integration {
struct RifeFullStamp {
    SnapshotSlots::Ticket ticket{};
    uint64_t generation=0,stock_sequence=0;
    RealCommit real{};
    uint64_t revocation=0,observed_serial=0;
    friend bool operator==(const RifeFullStamp& a,const RifeFullStamp& b) noexcept {
        return a.ticket==b.ticket&&a.generation==b.generation&&a.stock_sequence==b.stock_sequence&&a.revocation==b.revocation&&a.observed_serial==b.observed_serial&&a.real.domain==b.real.domain&&
            a.real.commit_id==b.real.commit_id&&a.real.ready_ns==b.real.ready_ns&&a.real.from_real_surface==b.real.from_real_surface&&
            a.real.done==b.real.done&&a.real.abandoned==b.real.abandoned&&a.real.base_plane==b.real.base_plane;
    }
};
// Two independent native-resolution coherent buffers paired by the exact
// Stage7 slot ticket. The existing Stage7 SnapshotSlots remains sole authority
// for worker claim/release. There is no second queue, submission or fence.
class RifeFullSourceCopy {
public:
    static constexpr VkDeviceSize max_bytes=1920ull*1080ull*4ull;
    static constexpr VkDeviceSize max_allocation=16ull*1024ull*1024ull;
    RifeFullSourceCopy()=default;
    RifeFullSourceCopy(const RifeFullSourceCopy&)=delete;
    RifeFullSourceCopy& operator=(const RifeFullSourceCopy&)=delete;
    bool init() noexcept {
        if(attempted_)return false;
        attempted_=true;auto& vk=g_device.vk;
        const auto device=g_device.device();
        if(!device||!g_device.physDev()||!g_device.queue()||std::endian::native!=std::endian::little||
           !vk.GetDeviceProcAddr||!vk.CreateBuffer||!vk.DestroyBuffer||!vk.GetBufferMemoryRequirements||
           !vk.GetPhysicalDeviceMemoryProperties||!vk.AllocateMemory||!vk.FreeMemory||!vk.BindBufferMemory||
           !vk.MapMemory||!vk.UnmapMemory||!vk.CmdPipelineBarrier)return false;
        copy_=reinterpret_cast<PFN_vkCmdCopyImageToBuffer>(vk.GetDeviceProcAddr(device,"vkCmdCopyImageToBuffer"));
        if(!copy_)return false;
        for(auto& slot:slots_)if(!allocate(slot)){release_buffers();return false;}
        initialized_=true;return true;
    }
    // COMPOSITOR THREAD ONLY. Must be called synchronously in the exact
    // Stage7 RIFE record branch after its acquire semaphore dependency,
    // strong release reference and prepareSrcImage/insertBarrier. The caller
    // supplies the actual ticket returned by that slot reservation, not a
    // fabricated serial, and independent current RealCommit/epoch. This
    // method cannot inspect the stock command's private dependency vector.
    // The normal composite must still bind that exact texture, submit once,
    // and later reset before publishing either reduced or full buffers.
    bool record_prepared(const SnapshotSlots& states,SnapshotSlots::Ticket t,CVulkanCmdBuffer& cmd,
            const FrameInfo_t::AllyFgBase& tag,const FrameInfo_t::Layer_t& layer,uint64_t generation,uint64_t revocation,const RealCommit& real,uint64_t observed_serial=0) noexcept {
        if(!initialized_||closed_||fault_.load(std::memory_order_acquire)||!generation||!revocation||!t.serial||t.serial<=last_serial_||
           t.index>=slots_.size()||states.state(t.index)!=SnapshotSlots::State::Recording||!cmd.allyFgTransferWait||
           !tag.app_id||!tag.window_seq||!tag.commit_id||!tag.surface||!layer.tex||tag.texture!=layer.tex.get()||
           tag.acquire.expired()||tag.release.expired()||!raw_image_capability_enabled()||
           !real.from_real_surface||!real.done||real.abandoned||!real.base_plane||!real.ready_ns||real.commit_id!=tag.commit_id||
           real.domain.app_id!=tag.app_id||real.domain.window_seq!=tag.window_seq||!valid_domain(real.domain))return false;
        auto acquire=tag.acquire.lock();auto release=tag.release.lock();
        if(!acquire||!release||!acquire->GetTimeline()||!acquire->GetTimeline()->IsValid()||!release->GetTimeline()||!release->GetTimeline()->IsValid())return false;
        auto* src=layer.tex.get();const auto w=src->width(),h=src->height();const auto& proof=src->AllyRawSampleCapability();
        constexpr auto features=VK_FORMAT_FEATURE_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
        if(!proof||proof->image!=src->vkImage()||!proof->view||proof->view!=src->srgbView()||
           proof->tiling!=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT||proof->image_format!=VK_FORMAT_B8G8R8A8_UNORM||
           proof->view_format!=proof->image_format||!identity_components(proof->components)||(proof->features&features)!=features||
           (proof->usage&(VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT))!=(VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_SAMPLED_BIT)||
           w!=real.domain.width||h!=real.domain.height||src->depth()!=1||src->contentWidth()!=w||src->contentHeight()!=h||
           src->format()!=VK_FORMAT_B8G8R8A8_UNORM||!src->transferSrc()||src->outputImage()||!src->externalImage()||src->isYcbcr()||
           !src->GetBackendFb()||src->allyFgSourceCommit!=tag.commit_id||!raw_sdr_admitted(src->format(),layer.colorspace==GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR,tag.color)||layer.hdr_metadata_blob||std::bit_cast<uint32_t>(layer.opacity)!=0x3f800000u||
           cmd.queue()!=g_device.queue()||cmd.queueFamily()!=g_device.queueFamily()||src->queueFamily!=cmd.queueFamily()||!cmd.rawBuffer())return false;
        auto& slot=slots_[t.index];
        // A new reservation implies the worker finished the old slot, but
        // independently refuse an uncertain old GPU sequence or bad owner.
        if(slot.stamp&&(!slot.stamp->stock_sequence||slot.stamp->stock_sequence>completed_)){fault_.store(true,std::memory_order_release);return false;}
        if(real.commit_id<=last_commit_||generation<last_generation_||revocation<last_revocation_)return false;
        // No fallible operation after attaching the copy. Source refs remain
        // solely in stock command ownership; store no raw app pointer/image.
        VkBufferImageCopy copy{};copy.imageSubresource.aspectMask=VK_IMAGE_ASPECT_COLOR_BIT;
        copy.imageSubresource.layerCount=1;copy.imageExtent={w,h,1};
        copy_(cmd.rawBuffer(),src->vkImage(),VK_IMAGE_LAYOUT_GENERAL,slot.buffer,1,&copy);
        VkBufferMemoryBarrier barrier{};barrier.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
        barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        barrier.srcQueueFamilyIndex=barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.buffer=slot.buffer;barrier.size=VkDeviceSize(w)*h*4;
        g_device.vk.CmdPipelineBarrier(cmd.rawBuffer(),VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
            0,0,nullptr,1,&barrier,0,nullptr);
        slot.stamp=RifeFullStamp{t,generation,0,real,revocation,observed_serial};slot.sealed=false;slot.discarded=false;
        last_serial_=t.serial;last_commit_=real.commit_id;last_generation_=generation;last_revocation_=revocation;
        return true;
    }
    // Same exact stock sequence, AFTER Stage7 states.submitted. Unknown or
    // inconsistent sequence quarantines rather than freeing possibly live memory.
    bool submitted(const SnapshotSlots& states,SnapshotSlots::Ticket t,uint64_t seq) noexcept {
        if(t.index>=slots_.size()||!seq||seq<=last_sequence_||seq<=completed_||states.state(t.index)!=SnapshotSlots::State::GpuPending||
           !slots_[t.index].stamp||slots_[t.index].stamp->ticket!=t||slots_[t.index].stamp->stock_sequence){fault_.store(true,std::memory_order_release);return false;}
        slots_[t.index].stamp->stock_sequence=seq;last_sequence_=seq;return true;
    }
    bool faulted() const noexcept {return fault_.load(std::memory_order_acquire);}
    // Called only after real stock completion and command reset, same queue.
    bool note_completed_after_reset(uint64_t seq) noexcept {
        if(seq<completed_){fault_.store(true,std::memory_order_release);return false;}
        completed_=seq;return true;
    }
    // BEFORE Stage7 states.completed(ticket,publish): stable metadata is
    // published by that release transition; worker never reads mutable state.
    bool seal(const SnapshotSlots& states,SnapshotSlots::Ticket t,uint64_t seq,uint64_t generation,uint64_t revocation,const Domain& current) noexcept {
        if(fault_.load(std::memory_order_acquire)||t.index>=slots_.size()||states.state(t.index)!=SnapshotSlots::State::GpuPending||!seq)return false;
        auto& s=slots_[t.index];
        if(!s.stamp||s.stamp->ticket!=t||s.stamp->stock_sequence!=seq)return false;
        // Observe owner invalidation even before GPU completion. A changed
        // epoch/revocation/domain is terminal for this ticket; reverting to
        // an old token cannot reseal it. Only mere lack of completion may
        // retry. Still retain the allocation until actual completion/reset.
        if(generation>last_generation_)last_generation_=generation;
        if(revocation>last_revocation_)last_revocation_=revocation;
        if(s.discarded||generation<last_generation_||revocation<last_revocation_||
           s.stamp->generation!=generation||s.stamp->revocation!=revocation||s.stamp->real.domain!=current){
            s.discarded=true;s.sealed=false;return false;
        }
        if(seq>completed_)return false;
        s.sealed=true;return true;
    }
    // WORKER THREAD ONLY after exact claim_latest(). The copy completes
    // synchronously before worker_finished(); no mapped pointer escapes.
    std::optional<RifeFullStamp> copy_completed(const SnapshotSlots& states,SnapshotSlots::Ticket t,const RifeFullStamp& expected,std::span<uint8_t> dst) const noexcept {
        if(fault_.load(std::memory_order_acquire)||t.index>=slots_.size()||states.state(t.index)!=SnapshotSlots::State::WorkerBusy)return {};
        const auto& s=slots_[t.index];
        if(s.discarded||!s.sealed||!s.stamp||s.stamp->ticket!=t||*s.stamp!=expected||!s.mapped||!dst.data())return {};
        const size_t bytes=size_t(s.stamp->real.domain.width)*s.stamp->real.domain.height*4u;
        if(!bytes||bytes>max_bytes||dst.size()<bytes)return {};
        std::memcpy(dst.data(),s.mapped,bytes);return s.stamp;
    }
    // COMPOSITOR after the single Stage7 worker is stopped/joined. Do not
    // presume completion on disconnect; quarantine unknown records/stock seq.
    bool shutdown_after_worker_join(const SnapshotSlots& states) noexcept {
        closed_=true;
        if(fault_.load(std::memory_order_acquire))return false;
        for(size_t i=0;i<slots_.size();++i){
            const auto st=states.state(i);const auto& slot=slots_[i];
            if(st==SnapshotSlots::State::WorkerBusy||st==SnapshotSlots::State::Poisoned||
               (slot.stamp&&(!slot.stamp->stock_sequence||slot.stamp->stock_sequence>completed_)))return false;
        }
        release_buffers();return true;
    }
    ~RifeFullSourceCopy(){
        // Initialization-only objects can be safely unwound; once any copy
        // is recorded, explicit shutdown is mandatory. Unknown ownership
        // intentionally retains raw buffers/memory until device shutdown.
        if(!last_serial_)release_buffers();
    }
private:
    struct Slot {VkBuffer buffer=VK_NULL_HANDLE;VkDeviceMemory memory=VK_NULL_HANDLE;void* mapped=nullptr;std::optional<RifeFullStamp> stamp;bool sealed=false,discarded=false;};
    static bool valid_domain(const Domain& d) noexcept {
        return d.app_id&&d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080;
    }
    bool allocate(Slot& s) noexcept {
        auto& vk=g_device.vk;const auto device=g_device.device();VkBufferCreateInfo bi{};bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        bi.size=max_bytes;bi.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        VkBuffer buffer=VK_NULL_HANDLE;if(vk.CreateBuffer(device,&bi,nullptr,&buffer)!=VK_SUCCESS||!buffer)return false;s.buffer=buffer;
        VkMemoryRequirements req{};vk.GetBufferMemoryRequirements(device,buffer,&req);if(req.size<max_bytes||req.size>max_allocation)return false;
        VkPhysicalDeviceMemoryProperties props{};vk.GetPhysicalDeviceMemoryProperties(g_device.physDev(),&props);if(props.memoryTypeCount>VK_MAX_MEMORY_TYPES)return false;
        constexpr auto needed=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        std::optional<uint32_t> index;for(uint32_t i=0;i<props.memoryTypeCount;++i)if((req.memoryTypeBits&(1u<<i))&&(props.memoryTypes[i].propertyFlags&needed)==needed){index=i;break;}
        if(!index)return false;
        VkMemoryAllocateInfo ai{};ai.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;ai.allocationSize=req.size;ai.memoryTypeIndex=*index;
        VkDeviceMemory m=VK_NULL_HANDLE;if(vk.AllocateMemory(device,&ai,nullptr,&m)!=VK_SUCCESS||!m)return false;s.memory=m;
        if(vk.BindBufferMemory(device,buffer,m,0)!=VK_SUCCESS)return false;
        void* mapped=nullptr;
        if(vk.MapMemory(device,m,0,VK_WHOLE_SIZE,0,&mapped)!=VK_SUCCESS)return false;
        if(!mapped){vk.UnmapMemory(device,m);return false;}
        s.mapped=mapped;return true;
    }
    void release_buffers() noexcept {
        auto& vk=g_device.vk;const auto d=g_device.device();
        for(auto& s:slots_){if(s.mapped)vk.UnmapMemory(d,s.memory);if(s.buffer)vk.DestroyBuffer(d,s.buffer,nullptr);if(s.memory)vk.FreeMemory(d,s.memory,nullptr);s={};}
        initialized_=false;
    }
    std::array<Slot,SnapshotSlots::count> slots_{};PFN_vkCmdCopyImageToBuffer copy_=nullptr;
    uint64_t completed_=0,last_sequence_=0,last_serial_=0,last_commit_=0,last_generation_=0,last_revocation_=0;
    std::atomic_bool fault_{false};bool attempted_=false,initialized_=false,closed_=false;
};

inline constexpr size_t rife_input_bytes=384u*256u*3u*4u;
struct RifeReducedCapture {RifeFullStamp stamp{};std::span<const uint8_t> fp32_rgb;};
struct RifeOwnedFullPair {
    RifePairIdentity identity;RifeFullStamp a_stamp,b_stamp;
    std::span<const uint8_t> a_native,b_native,a_reduced,b_reduced;
};
// Sole Stage7 worker, no queues. Two independently-owned native + reduced
// CPU snapshots, separate from both app source and GPU staging buffers.
class RifeFullPairStore {
public:
    RifeFullPairStore()=default;
    RifeFullPairStore(const RifeFullPairStore&)=delete;
    RifeFullPairStore& operator=(const RifeFullPairStore&)=delete;
    bool init() noexcept {
        if(attempted_)return false;
        attempted_=true;if(std::endian::native!=std::endian::little)return false;
        for(auto& b:banks_){b.native.reset(new(std::nothrow) uint8_t[RifeFullSourceCopy::max_bytes]);b.reduced.reset(new(std::nothrow) uint8_t[rife_input_bytes]);if(!b.native||!b.reduced)return false;}
        initialized_=true;return true;
    }
    bool arm(RifeStage4Authority a,uint64_t revocation) noexcept {
        if(busy_)return false;
        disarm();
        if(!initialized_||failed_||!a.generation||a.generation<=generation_watermark_||!revocation||revocation<revocation_watermark_)return false;
        generation_watermark_=a.generation;revocation_watermark_=revocation;
        if(!a.npu_admission||!a.driver_admission||!a.nested_capture_admission||!a.domain.sdr_bgra8||!a.domain.app_id||!a.domain.window_seq||!a.domain.surface_epoch||!a.domain.geometry_epoch||!a.domain.display_epoch||a.domain.width<2||a.domain.height<2||a.domain.width>1920||a.domain.height>1080)return false;
        authority_=a;last_id_=last_pts_=last_pair_=0;return true;
    }
    void disarm() noexcept {authority_.reset();clear();}
    template<class Read,class Current>
    RifeCaptureStatus capture_latest(SnapshotSlots& slots,const RifeFullSourceCopy& full,Read&& read,std::optional<RifePairIdentity> expected,Current&& current) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<std::optional<RifeReducedCapture>,Read&,SnapshotSlots::Ticket>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Current&,const RifePairIdentity&,uint64_t>);
        if(busy_)return RifeCaptureStatus::Busy;
        auto t=slots.claim_latest();if(!t)return RifeCaptureStatus::Idle;
        auto finish=[&]() noexcept {if(slots.worker_finished(*t))return true;failed_=true;disarm();return false;};
        ready_.reset();
        if(!authority_||failed_){clear();return finish()?RifeCaptureStatus::Unqualified:RifeCaptureStatus::Failed;}
        busy_=true;auto reduced=read(*t);busy_=false;
        if(!authority_||failed_){reduced.reset();clear();return finish()?RifeCaptureStatus::Unqualified:RifeCaptureStatus::Failed;}
        const size_t next=anchor_?1-*anchor_:0;auto& b=banks_[next];
        if(!reduced||reduced->stamp.ticket!=*t||!reduced->stamp.stock_sequence||reduced->stamp.generation!=authority_->generation||reduced->stamp.revocation!=revocation_watermark_||reduced->stamp.real.domain!=authority_->domain||reduced->fp32_rgb.size()!=rife_input_bytes||!reduced->fp32_rgb.data()){
            reduced.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;
        }
        auto stamp=full.copy_completed(slots,*t,reduced->stamp,{b.native.get(),RifeFullSourceCopy::max_bytes});
        if(!stamp||stamp->generation!=authority_->generation||stamp->real.domain!=authority_->domain||stamp->real.commit_id<=last_id_){
            reduced.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;
        }
        last_id_=stamp->real.commit_id;const auto n=clock_now();
        if(!n||stamp->real.ready_ns<=last_pts_||stamp->real.ready_ns>n){reduced.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;}
        last_pts_=stamp->real.ready_ns;
        // Stage7 shader FP32 NCHW [0,1] already normalized; never reinterpret
        // as packed BGRA8. Bitwise validation under -ffast-math.
        for(size_t i=0;i<rife_input_bytes;i+=4){uint32_t bits=0;std::memcpy(&bits,reduced->fp32_rgb.data()+i,4);
            if((bits&0x80000000u)?bits!=0x80000000u:bits>0x3f800000u){reduced.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;}}
        std::memcpy(b.reduced.get(),reduced->fp32_rgb.data(),rife_input_bytes);b.stamp=*stamp;
        reduced.reset();if(!finish())return RifeCaptureStatus::Failed;
        if(anchor_&&expected&&valid_pair(*expected,banks_[*anchor_].stamp,b.stamp,n)){
            busy_=true;const bool ok=current(*expected,revocation_watermark_);busy_=false;
            if(!authority_||failed_){clear();return RifeCaptureStatus::Unqualified;}
            const auto after=clock_now();
            if(!after){clear();return RifeCaptureStatus::Failed;}
            if(ok&&after>=n&&after<expected->ticket.deadline_ns){ready_=Ready{*expected,*anchor_,next};last_pair_=expected->pair;}
        }
        anchor_=next;return ready_?RifeCaptureStatus::Ready:RifeCaptureStatus::Seed;
    }
    template<class Current,class Use>
    bool consume(const RifePairIdentity& k,Current&& current,Use&& use) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<bool,Current&,const RifePairIdentity&,uint64_t>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Use&,RifeOwnedFullPair>);
        if(busy_||!authority_||failed_||!ready_||ready_->key!=k)return false;
        const auto item=*ready_;ready_.reset();auto n=clock_now();if(!n||n>=k.ticket.deadline_ns)return false;
        busy_=true;auto ok=current(k,revocation_watermark_);busy_=false;
        if(!ok||!authority_)return false;
        auto& a=banks_[item.a];auto& b=banks_[item.b];const size_t bytes=size_t(k.domain.width)*k.domain.height*4;
        n=clock_now();if(!n||n>=k.ticket.deadline_ns)return false;
        busy_=true;ok=use({k,a.stamp,b.stamp,{a.native.get(),bytes},{b.native.get(),bytes},{a.reduced.get(),rife_input_bytes},{b.reduced.get(),rife_input_bytes}});busy_=false;
        if(!ok||!authority_)return false;
        busy_=true;ok=current(k,revocation_watermark_);busy_=false;n=clock_now();
        return ok&&authority_.has_value()&&n&&n<k.ticket.deadline_ns;
    }
private:
    struct Bank {std::unique_ptr<uint8_t[]> native,reduced;RifeFullStamp stamp;};
    struct Ready {RifePairIdentity key;size_t a,b;};
    bool valid_pair(const RifePairIdentity& k,const RifeFullStamp& a,const RifeFullStamp& b,uint64_t n)const noexcept {
        const auto& p=k.ticket;
        if(k.domain!=authority_->domain||k.pair<=last_pair_||p.epoch!=a.generation||p.epoch!=b.generation||a.revocation!=revocation_watermark_||b.revocation!=revocation_watermark_||
           p.a_id!=a.real.commit_id||p.b_id!=b.real.commit_id||p.a_ns!=a.real.ready_ns||p.b_ns!=b.real.ready_ns||p.b_id<=p.a_id||p.b_ns<=p.a_ns||
           p.deadline_ns<=n||p.deadline_ns-n>30'000'000'000ull||b.stock_sequence<=a.stock_sequence)return false;
        const auto gap=p.b_ns-p.a_ns;return gap>=2&&gap<=250'000'000&&p.midpoint_ns==p.a_ns+gap/2;
    }
    uint64_t clock_now() noexcept {
        const auto n=RifeStage4Adapter::monotonic_now();
        if(!n||n<last_now_){failed_=true;disarm();return 0;}
        last_now_=n;return n;
    }
    void clear() noexcept {anchor_.reset();ready_.reset();}
    std::array<Bank,2> banks_{};std::optional<size_t> anchor_;std::optional<Ready> ready_;std::optional<RifeStage4Authority> authority_;
    uint64_t generation_watermark_=0,revocation_watermark_=0,last_id_=0,last_pts_=0,last_pair_=0,last_now_=0;
    bool attempted_=false,initialized_=false,busy_=false,failed_=false;
};
}
