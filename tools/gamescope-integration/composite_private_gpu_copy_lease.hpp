#pragma once
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
#if !defined(ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED) || !defined(ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY)
#error composite GPU pair lease requires both earlier overlays
#endif
#endif
#include "../rendervulkan.hpp"
#include "composite_gpu_copy_stamp.hpp"
#include "stock_downscale.hpp"
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
#include "composite_reduced_compute.hpp"
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
#include "composite_gpu_pair_lease.hpp"
#include <memory>
#endif
#include <cstdlib>
#endif
#include <array>
#include <cstdio>
#include <limits>
#include <new>
#include <optional>
namespace allyfg::gamescope_integration {
// Alternative compile-only Stage4 diagnostic: same existing AppID/raw gates
// and explicit metadata/sample switches, never selected by ordinary builds.
inline bool composite_gpu_copy_selected() {
    return downscale_target_app_id() && viewport_sample_requested();
}
inline bool composite_gpu_copy_requested() {
    return composite_gpu_copy_selected() && viewport_metadata_enabled();
}
inline bool composite_gpu_copy_identity_viewport(const ViewportCommitMetadata& metadata,uint32_t w,uint32_t h) noexcept {
    auto g=viewport_geometry(metadata);if(!g||w>1920||h>1080||w<2||h<2)return false;
    const auto& m=metadata.value();
    // The displayed stock path is not a viewport-aware compositor. Only
    // exact raw==logical identity can be admitted to this output copy.
    return m.transform==0&&m.buffer_width==int(w)&&m.buffer_height==int(h)&&g->logical_width==int(w)&&g->logical_height==int(h)&&
        g->origin.x==0&&g->origin.y==0&&g->horizontal.x==w&&g->horizontal.y==0&&g->vertical.x==0&&g->vertical.y==h&&
        g->buffer_source.x==0&&g->buffer_source.y==0&&g->buffer_source.width==w&&g->buffer_source.height==h;
}
struct CompositeGpuCopyTicket {size_t slot=0;uint64_t serial=0;friend bool operator==(const CompositeGpuCopyTicket&,const CompositeGpuCopyTicket&)=default;};
// Sole compositor command owner. Two private, nonexported GPU images only.
// No raw app image/pointer retained, CPU map/readback, worker, exported view,
// source lease or generated/presentation integration. Stock command refs are
// the only GPU lifetime proof until its actual completion and reset.
class CompositePrivateGpuCopy final {
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
    enum class State {Idle,Recording,Pending,Completed,Ready,Leased};
#else
    enum class State {Idle,Recording,Pending,Completed,Ready};
#endif
    struct Slot {gamescope::Rc<CVulkanTexture> image;State state=State::Idle;CompositeGpuCopyTicket ticket{};
        CompositeGpuCopyStamp stamp{};uint64_t sequence=0;bool discarded=false;};
public:
    static constexpr VkDeviceSize allocation_cap=composite_gpu_copy_allocation_cap;
    static CompositePrivateGpuCopy* create() noexcept {return new(std::nothrow) CompositePrivateGpuCopy();}
    static bool destroy_after_reset(CompositePrivateGpuCopy*& owner) noexcept {
        if(!owner)return true;
        if(!owner->shutdown())return false;
        delete owner;owner=nullptr;return true;
    }
    CompositePrivateGpuCopy(const CompositePrivateGpuCopy&)=delete;
    CompositePrivateGpuCopy& operator=(const CompositePrivateGpuCopy&)=delete;
    std::optional<CompositeGpuCopyTicket> record(CVulkanCmdBuffer& cmd,const gamescope::Rc<CVulkanTexture>& composite,
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
            const CVulkanTexture* exact_base,CompositeGpuCopyStamp stamp,const uint32_t* code=nullptr,size_t bytes=0) noexcept {
#else
            const CVulkanTexture* exact_base,CompositeGpuCopyStamp stamp) noexcept {
#endif
        if(fault_||closed_||!stamp.valid()||stamp.commit<=last_commit_||stamp.ready_ns<=last_ready_ns_||serial_==std::numeric_limits<uint64_t>::max()||
           !composite||composite->width()!=stamp.width||composite->height()!=stamp.height||
           !cmd.AllyPreparedCompositeSource(composite.get(),exact_base))return {};
        if(!attempted_&&!initialize(stamp.width,stamp.height))return {};
        // No repeated allocation or resize on the render thread. A change
        // of output extent disables this bounded diagnostic, not stock output.
        if(!initialized_||width_!=stamp.width||height_!=stamp.height){closed_=true;return {};}
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
        if(reduced_requested()&&!reduced_attempted_){
            reduced_attempted_=true;
            if(!reduced_.init(code,bytes)){closed_=true;return {};}
        }
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
        if(reduced_requested()&&pair_lease_requested()){
            if(!lease_){lease_.reset(new(std::nothrow) CompositeGpuPairLease);if(!lease_){closed_=true;return {};}}
            // Do not publish a staged pair from a record call. A new
            // offered frame can revoke it, but only owner poll can publish.
            if(!lease_->idle()){lease_->revoke();retire_pair_lease(stamp,composite_lease_now());if(fault_||!lease_->idle())return {};}
        }
#endif
        if(reduced_requested()){revoke_anchor(stamp);if(fault_)return {};}
#endif
        for(size_t i=0;i<slots_.size();++i){auto& s=slots_[i];
            if(s.state!=State::Idle&&s.state!=State::Ready)continue;
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
            if(reduced_requested()&&anchor_&&anchor_->slot==i)continue;
            if(reduced_requested()&&(!s.image||!reduced_.can_record(i,*s.image))){fault_=true;return {};}
#endif
            if(!s.image||s.image->GetRefCount()!=1){fault_=true;return {};}
            // Every refusal from this check is prior to command modification.
            if(!cmd.AllyCopyPreparedComposite(composite,s.image,exact_base))return {};
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
            if(reduced_requested())reduced_.record_after_copy(i,cmd,*s.image);
#endif
            s.state=State::Recording;s.ticket={i,++serial_};s.stamp=stamp;s.sequence=0;s.discarded=false;
            last_commit_=stamp.commit;last_ready_ns_=stamp.ready_ns;++recorded_;return s.ticket;
        }
        return {}; // both bounded slots in flight, no wait
    }
    bool submitted(CompositeGpuCopyTicket t,uint64_t seq) noexcept {
        if(fault_||t.slot>=slots_.size()||!seq||seq<=last_sequence_||seq<=completed_||
           slots_[t.slot].state!=State::Recording||slots_[t.slot].ticket!=t){fault_=true;return false;}
        slots_[t.slot].sequence=seq;slots_[t.slot].state=State::Pending;last_sequence_=seq;return true;
    }
    // ONLY after stock scratch timeline completion and actual resetCmdBuffers.
    void note_completed_after_reset(uint64_t seq) noexcept {
        if(fault_)return;
        if(seq<completed_){fault_=true;return;}
        completed_=seq;
        for(auto& s:slots_){
            if(s.state!=State::Pending||!s.sequence||s.sequence>completed_)continue;
            // Do not infer reset from numeric completion alone. The stock
            // copy added a public ref, and none must remain at retirement.
            if(!s.image||s.image->GetRefCount()!=1){fault_=true;return;}
            s.state=State::Completed;
        }
    }
    // Owner-thread focus/real-commit recheck; only metadata accounting, no
    // private image handle leaves this owner. Discard is irreversible per ticket.
    void poll(CompositeGpuCopyStamp current) noexcept {
        if(fault_)return;
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
        if(reduced_requested()){poll_reduced(current);return;}
#endif
        for(auto& s:slots_){
            if(s.state==State::Idle)continue;
            if(closed_||!current.valid()||current!=s.stamp)s.discarded=true;
            if(s.state==State::Completed){
                if(s.discarded||closed_){s.state=State::Idle;++discarded_;}
                else{s.state=State::Ready;++ready_;}
            }else if(s.state==State::Ready&&s.discarded)s.state=State::Idle;
        }
    }
    uint64_t recorded()const noexcept{return recorded_;}
    uint64_t ready()const noexcept{return ready_;}
    uint64_t discarded()const noexcept{return discarded_;}
    bool faulted()const noexcept{return fault_;}
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
    uint64_t reduced_pairs()const noexcept{return pairs_;}
    uint64_t reduced_seeds()const noexcept{return seeds_;}
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
    uint64_t lease_staged()const noexcept{return lease_staged_;}
    uint64_t lease_retired()const noexcept{return lease_retired_;}
    uint64_t lease_accepted()const noexcept{return lease_accepted_;}
#endif
#endif
    bool shutdown() noexcept {
        closed_=true;
        if(fault_)return false;
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
        if(lease_&&!lease_->idle()){
            lease_->revoke();retire_pair_lease({},composite_lease_now());
            if(fault_||!lease_->idle())return false;
        }
#endif
        for(auto& s:slots_)if(s.state==State::Recording||s.state==State::Pending||
            (s.image&&s.image->GetRefCount()!=1))return false;
        for(auto& s:slots_)s={};
        initialized_=false;return true;
    }
private:
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
    static bool reduced_requested() noexcept {
        static const bool enabled=[] {const char* p=std::getenv("ALLYFG_COMPOSITE_REDUCED");return p&&p[0]=='1'&&!p[1];}();
        return enabled;
    }
    void revoke_anchor(CompositeGpuCopyStamp current) noexcept {
        if(!anchor_)return;
        if(!closed_&&(current==anchor_->stamp||composite_later(anchor_->stamp,current)))return;
        auto& old=slots_[anchor_->slot];
        if(old.state!=State::Ready||old.ticket.serial!=anchor_->serial||old.stamp!=anchor_->stamp){fault_=true;return;}
        old.state=State::Idle;anchor_.reset();
    }
    void poll_reduced(CompositeGpuCopyStamp current) noexcept {
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
        if(lease_&&!lease_->idle()){
            auto now=composite_lease_now();
            lease_->observe(closed_?CompositeGpuCopyStamp{}:current,now);
            retire_pair_lease(closed_?CompositeGpuCopyStamp{}:current,now);
            if(fault_||!lease_->idle())return;
        }
#endif
        revoke_anchor(current);if(fault_)return;
        for(size_t i=0;i<slots_.size();++i){auto& s=slots_[i];
            if(s.state==State::Idle||(anchor_&&anchor_->slot==i))continue;
            if(closed_||!current.valid()||current!=s.stamp)s.discarded=true;
            if(s.state!=State::Completed)continue;
            if(s.discarded||closed_){s.state=State::Idle;++discarded_;continue;}
            // Both buffers are permanently mapped, coherent and private.
            // Only after actual stock reset/refcount check; preserve A slot
            // until the exact current B completes. No pointer leaves owner.
            auto digest=composite_reduced_digest(reduced_.retired(i));if(!digest){fault_=true;return;}
            if(anchor_){
                auto& a=slots_[anchor_->slot];
                if(a.state!=State::Ready||a.ticket.serial!=anchor_->serial||a.stamp!=anchor_->stamp||
                   !composite_later(anchor_->stamp,s.stamp)||a.image->GetRefCount()!=1){fault_=true;return;}
                auto old=composite_reduced_digest(reduced_.retired(anchor_->slot));
                if(!old||*old!=anchor_digest_){fault_=true;return;}
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
                if(lease_){
                    const CompositeLeaseSlot ai{anchor_->slot,a.ticket.serial,a.sequence,a.stamp};
                    const CompositeLeaseSlot bi{i,s.ticket.serial,s.sequence,s.stamp};
                    auto now=composite_lease_now();
                    if(lease_->stage(ai,bi,current,now,reduced_.retired(ai.index),reduced_.retired(bi.index))){
                        a.state=s.state=State::Leased;anchor_.reset();lease_b_digest_=*digest;++lease_staged_;++pairs_;++ready_;
                        return; // exactly two owned slots; next actual poll publishes
                    }
                    // Oldest frame no longer qualifies the lease budget;
                    // retain neither bank as an admitted pair.
                    a.state=s.state=State::Idle;anchor_.reset();++discarded_;continue;
                }
#endif
                ++pairs_;last_pair_digest_=*old^std::rotl(*digest,1);a.state=State::Idle;
            }else ++seeds_;
            s.state=State::Ready;++ready_;anchor_=CompositeReducedAnchor{i,s.stamp,s.ticket.serial};anchor_digest_=*digest;
        }
    }
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
    static bool pair_lease_requested() noexcept {
        static const bool enabled=[] {const char* p=std::getenv("ALLYFG_COMPOSITE_GPU_PAIR_LEASE");return p&&p[0]=='1'&&!p[1];}();
        return enabled;
    }
    void retire_pair_lease(CompositeGpuCopyStamp current,uint64_t now) noexcept {
        auto result=lease_->reclaim(current,now);if(!result)return;
        const auto& token=result->token;
        const auto valid=[&](const CompositeLeaseSlot& id){
            if(id.index>=slots_.size())return false;
            const auto& s=slots_[id.index];
            return s.state==State::Leased&&s.ticket.serial==id.ticket&&s.sequence==id.sequence&&s.stamp==id.stamp&&
                s.image&&s.image->GetRefCount()==1;
        };
        if(token.a.index==token.b.index||!valid(token.a)||!valid(token.b)){fault_=true;return;}
        auto& a=slots_[token.a.index];auto& b=slots_[token.b.index];
        ++lease_retired_;a.state=b.state=State::Idle;anchor_.reset();
        if(result->accepted&&!closed_&&current==token.b.stamp){
            // Acceptance remains diagnostic only; B's actual private bank
            // has not been reused. Revalidate it before next anchor use.
            auto digest=composite_reduced_digest(reduced_.retired(token.b.index));
            if(!digest||*digest!=lease_b_digest_){fault_=true;return;}
            b.state=State::Ready;anchor_=CompositeReducedAnchor{token.b.index,b.stamp,b.ticket.serial};anchor_digest_=*digest;
            ++lease_accepted_;
        }
    }
    std::unique_ptr<CompositeGpuPairLease> lease_;
    uint64_t lease_staged_=0,lease_retired_=0,lease_accepted_=0,lease_b_digest_=0;
#endif
    CompositeReducedCompute reduced_;
    std::optional<CompositeReducedAnchor> anchor_;
    bool reduced_attempted_=false;
    uint64_t pairs_=0,seeds_=0,anchor_digest_=0,last_pair_digest_=0;
#endif
    CompositePrivateGpuCopy()=default;
    ~CompositePrivateGpuCopy()=default; // only destroy_after_reset may delete
    bool initialize(uint32_t w,uint32_t h) noexcept {
        attempted_=true;width_=w;height_=h;
        CVulkanTexture::createFlags flags;flags.bSampled=true;flags.bTransferSrc=true;flags.bTransferDst=true;
        for(auto& s:slots_){
            gamescope::Rc<CVulkanTexture> image=new(std::nothrow) CVulkanTexture();
            if(!image||!image->BInit(w,h,1,DRM_FORMAT_ARGB8888,flags,nullptr,0,0,nullptr,nullptr,allocation_cap)||
               !image->AllyPrivateCompositeCopyTarget()||!image->vkImage()||!image->srgbView()||!image->linearView()||
               image->format()!=VK_FORMAT_B8G8R8A8_UNORM||image->width()!=w||image->height()!=h||image->depth()!=1||
               image->outputImage()||image->externalImage()||image->GetBackendFb()||image->mappedData()||
               image->totalSize()>allocation_cap||image->totalSize()<VkDeviceSize(w)*h*4u){
                for(auto& old:slots_)old.image=nullptr;
                closed_=true;return false;
            }
            for(const auto& old:slots_)if(old.image&&old.image->vkImage()==image->vkImage()){
                // Unexpected duplicate live Vulkan handle: never double-free
                // ambiguous ownership; retain bounded allocations quarantined.
                s.image=std::move(image);fault_=true;closed_=true;return false;
            }
            s.image=std::move(image);
        }
        initialized_=true;return true;
    }
    std::array<Slot,2> slots_{};uint32_t width_=0,height_=0;
    uint64_t serial_=0,last_commit_=0,last_ready_ns_=0,last_sequence_=0,completed_=0,recorded_=0,ready_=0,discarded_=0;
    bool attempted_=false,initialized_=false,fault_=false,closed_=false;
};
// Process-lifetime quarantine on unresolved GPU ownership. No static Vulkan
// destructor; only explicit successful stock-reset shutdown may delete.
inline CompositePrivateGpuCopy*& composite_gpu_copy_instance(){static CompositePrivateGpuCopy* p=nullptr;return p;}
inline std::optional<CompositeGpuCopyTicket> composite_gpu_copy_record(CVulkanCmdBuffer& cmd,const gamescope::Rc<CVulkanTexture>& output,
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
    const CVulkanTexture* exact_base,CompositeGpuCopyStamp stamp,const uint32_t* code=nullptr,size_t bytes=0) noexcept {
#else
    const CVulkanTexture* exact_base,CompositeGpuCopyStamp stamp) noexcept {
#endif
    static bool allocation_failed=false;
    if(allocation_failed||!stamp.valid()||!output||!cmd.AllyPreparedCompositeSource(output.get(),exact_base))return {};
    auto*& p=composite_gpu_copy_instance();if(!p){p=CompositePrivateGpuCopy::create();if(!p){allocation_failed=true;return {};}}
#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
    return p->record(cmd,output,exact_base,stamp,code,bytes);
#else
    return p->record(cmd,output,exact_base,stamp);
#endif
}
inline void composite_gpu_copy_submitted(CompositeGpuCopyTicket t,uint64_t seq) noexcept {
    if(auto* p=composite_gpu_copy_instance())(void)p->submitted(t,seq);
}
inline void composite_gpu_copy_note_completed(uint64_t seq) noexcept {
    if(auto* p=composite_gpu_copy_instance())p->note_completed_after_reset(seq);
}
}
