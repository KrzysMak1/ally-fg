#pragma once
#include "async_dmabuf_import.hpp"
#include "dedicated_output_allocator.h"
#include "generated_output_pool.hpp"

namespace allyfg::gamescope_integration {
// The serialized future controller maintains this current identity,
// independently of the output allocation. Not a device/feedback authority.
struct DedicatedImportEpoch {
    zwp_linux_dmabuf_v1* factory=nullptr;
    uint64_t device_epoch=0,connection_epoch=0,feedback_serial=0,output_generation=0;
    uint32_t width=0,height=0;
    friend bool operator==(const DedicatedImportEpoch&,const DedicatedImportEpoch&)=default;
};

class DedicatedImportCoordinator;
// Single move-by-unique_ptr owner; object address stays stable for listener
// userdata and future pool registration. This seam never submits/attaches.
class DedicatedImportedOutput {
public:
    DedicatedImportedOutput(const DedicatedImportedOutput&)=delete;
    DedicatedImportedOutput& operator=(const DedicatedImportedOutput&)=delete;
    DedicatedImportedOutput(DedicatedImportedOutput&&)=delete;
    DedicatedImportedOutput& operator=(DedicatedImportedOutput&&)=delete;
    ~DedicatedImportedOutput(){
        // Unexpected release before any attachment authority is ambiguous.
        // Defensively detach userdata, but retain both actual buffer and
        // allocation rather than interpreting it as retirement. Caller must
        // keep the exact display alive through normal owner destruction.
        if(unexpected_release_||quarantined_){
            if(buffer_) wl_proxy_set_user_data(reinterpret_cast<wl_proxy*>(buffer_),nullptr);
            return;
        }
        if(buffer_) wl_buffer_destroy(buffer_);
        if(allocation_.image)(void)ally_output_destroy_unsubmitted(&dispatch_,&allocation_);
    }
    const AllyDedicatedOutput& allocation() const noexcept {return allocation_;}
    wl_buffer* buffer() const noexcept {return buffer_;}
    DedicatedImportEpoch identity() const noexcept {return identity_;}
    bool unexpected_release() const noexcept {return unexpected_release_;}
    // Only the initial no-command/no-attachment state of this diagnostic.
    // NOT a substitute for the actual pool GPU/host/ref ownership IdleCheck.
    bool initially_unattached() const noexcept {return buffer_&&allocation_.image&&!unexpected_release_&&!quarantined_;}
    // Future pool owner has stopped all dispatch on this exact connection
    // and is about to disconnect it, but GPU retirement is not proved.
    // Destroy only the local proxy and quarantine the actual allocation.
    // This is NOT a normal display teardown/reuse path.
    bool quarantine_before_display_disconnect(DedicatedImportEpoch connection) noexcept {
        if(connection.factory!=identity_.factory||connection.connection_epoch!=identity_.connection_epoch||
           connection.device_epoch!=identity_.device_epoch)return false;
        quarantined_=true;
        if(buffer_){wl_proxy_destroy(reinterpret_cast<wl_proxy*>(buffer_));buffer_=nullptr;}
        return true;
    }
private:
    friend class DedicatedImportCoordinator;
    explicit DedicatedImportedOutput(const AllyOutputDispatch& d,DedicatedImportEpoch identity):dispatch_(d),identity_(identity){}
    static void released(void* data,wl_buffer*) noexcept {
        auto* self=static_cast<DedicatedImportedOutput*>(data);
        // No production attachment or ticket route exists yet; no event may
        // authorize reclamation. Stable owner userdata, no dangling pool ref.
        if(self)self->unexpected_release_=true;
    }
    static constexpr wl_buffer_listener listener_{released};
    AllyOutputDispatch dispatch_;
    const DedicatedImportEpoch identity_;
    AllyDedicatedOutput allocation_=ALLY_DEDICATED_OUTPUT_EMPTY;
    wl_buffer* buffer_=nullptr;
    bool unexpected_release_=false,quarantined_=false;
};
using DedicatedImportedPool=GeneratedOutputPool<std::unique_ptr<DedicatedImportedOutput>>;

class DedicatedImportCoordinator {
public:
    enum class State {Fresh,Rejected,Pending,Ready,Draining,Retired,Transferred};
    DedicatedImportCoordinator()=default;
    DedicatedImportCoordinator(const DedicatedImportCoordinator&)=delete;
    DedicatedImportCoordinator& operator=(const DedicatedImportCoordinator&)=delete;
    DedicatedImportCoordinator(DedicatedImportCoordinator&&)=delete;
    DedicatedImportCoordinator& operator=(DedicatedImportCoordinator&&)=delete;
    ~DedicatedImportCoordinator(){
        // A forgotten pending/ready/failed-transport owner is not a
        // cancellation. Keep entire stable state and actual allocation
        // alive for process lifetime, not a dangling callback or freed FD.
        // The controller must never replace such an abandoned instance.
        if(pending_&&pending_->import.retains_allocation())(void)pending_.release();
    }

    bool begin(const AllyOutputDispatch& dispatch,const AllyOutputEvidence& evidence,
               DedicatedImportEpoch current,uint32_t width,uint32_t height,
               std::chrono::milliseconds timeout) noexcept {
        if(state_!=State::Fresh)return false;
        state_=State::Rejected;
        // Match the existing future pool's initial dimensions.
        if(!current.factory||zwp_linux_dmabuf_v1_get_version(current.factory)<4||
           !current.device_epoch||!current.connection_epoch||!current.feedback_serial||!current.output_generation||
           width!=current.width||height!=current.height||
           evidence.connection_epoch!=current.connection_epoch||evidence.feedback_serial!=current.feedback_serial||
           width<2||height<2||width>1920||height>1080||timeout.count()<1||timeout.count()>5000)return false;
        auto p=std::unique_ptr<Pending>(new(std::nothrow) Pending());
        if(!p)return false;
        p->owner.reset(new(std::nothrow) DedicatedImportedOutput(dispatch,current));
        if(!p->owner)return false;
        auto& owner=*p->owner;
        allocation_result_=ally_output_allocate_unsubmitted(&owner.dispatch_,&evidence,
            current.connection_epoch,current.feedback_serial,width,height,&owner.allocation_);
        if(allocation_result_!=ALLY_ALLOCATED_UNSUBMITTED)return false;
        const auto& a=owner.allocation_;
        if(!p->import.begin(current.factory,{a.fd,a.width,a.height,a.offset,a.stride,a.allocation_bytes},timeout))
            return false; // Rejected before add/create: owner remains unsubmitted.
        identity_=current;pending_=std::move(p);state_=State::Pending;return true;
    }
    State state() const noexcept {return state_;}
    AllyAllocationResult allocation_result() const noexcept {return allocation_result_;}
    bool retaining_allocation() const noexcept {return pending_&&pending_->owner;}

    State poll(DedicatedImportEpoch current) noexcept {
        if(!pending_)return state_;
        if(current!=identity_)pending_->import.invalidate_unattached();
        return settle();
    }
    // A fatal transport error never implies disconnection.
    bool transport_failed(DedicatedImportEpoch connection) noexcept {
        if(!pending_||!same_connection(connection))return false;
        pending_->import.transport_failed();(void)settle();return true;
    }
    // Exact control owner stops dispatch and destroys local proxies before
    // disconnecting the exact factory display, then confirms actual disconnect.
    bool prepare_display_disconnect(DedicatedImportEpoch connection) noexcept {
        if(!pending_||!same_connection(connection))return false;
        pending_->import.prepare_display_disconnect();disconnect_prepared_=true;state_=State::Draining;return true;
    }
    bool after_display_disconnected(DedicatedImportEpoch connection) noexcept {
        if(!pending_||!disconnect_prepared_||!same_connection(connection))return false;
        pending_->import.after_display_disconnected();(void)settle();return true;
    }
    // Returns a typed initial registration to a FUTURE pool owner, only
    // after an exact timely healthy terminal created event AND listener
    // installation. Does not initialize the pool or grant attachment/GPU work.
    std::optional<DedicatedImportedPool::Registration>
    take_registration(DedicatedImportEpoch current) noexcept {
        if(poll(current)!=State::Ready)return {};
        auto& owner=*pending_->owner;
        auto* buffer=pending_->import.take_unattached(&DedicatedImportedOutput::listener_,&owner);
        if(!buffer){(void)settle();return {};}
        owner.buffer_=buffer;
        const auto width=owner.allocation_.width,height=owner.allocation_.height;
        DedicatedImportedPool::Registration registration{
            std::move(pending_->owner),buffer,width,height};
        pending_.reset();state_=State::Transferred;return registration;
    }
private:
    struct Pending {
        // Destruction order deliberately destroys import before allocation.
        std::unique_ptr<DedicatedImportedOutput> owner;
        AsyncDmabufImport import;
    };
    bool same_connection(DedicatedImportEpoch c) const noexcept {
        return c.factory==identity_.factory&&c.device_epoch==identity_.device_epoch&&
               c.connection_epoch==identity_.connection_epoch;
    }
    State settle() noexcept {
        const auto s=pending_->import.poll();
        if(s==AsyncDmabufImport::State::Ready)state_=State::Ready;
        else if(s==AsyncDmabufImport::State::Pending)state_=State::Pending;
        else if(pending_->import.retains_allocation())state_=State::Draining;
        else {
            // Terminal healthy import failure/expiry (never attached), or
            // confirmed actual disconnect. No pending remote use to infer.
            pending_.reset();state_=State::Retired;
        }
        return state_;
    }
    std::unique_ptr<Pending> pending_;
    DedicatedImportEpoch identity_{};
    State state_=State::Fresh;
    AllyAllocationResult allocation_result_=ALLY_ALLOC_ARGUMENT_HOLD;
    bool disconnect_prepared_=false;
};
}
