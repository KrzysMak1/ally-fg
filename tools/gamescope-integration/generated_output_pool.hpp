#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <new>
#include <optional>
#include <utility>

namespace allyfg::gamescope_integration {
// Standalone owner-thread resource retirement only. No queue, Wayland calls,
// frame scheduling, capture, NPU, or backend capability attestation.
// Owner can be Gamescope PrivateRc<CVulkanTexture>; both dedicated resources
// must already have been independently allocated/imported and verified idle.
template<class Owner> class GeneratedOutputPool {
public:
    using Texture=typename Owner::element_type;
    // Additional conservative check, never a substitute for GPU/host events.
    // For CVulkanTexture this is a checked wrapper around !IsInUse().
    using IdleCheck=bool(*)(Texture*) noexcept;
    static constexpr size_t count=2;
    struct Registration {
        Owner owner;
        const void* host_buffer=nullptr;
        uint32_t width=0,height=0;
    };
    struct Pair {
        uint64_t generation=0,first=0,second=0;
        friend bool operator==(const Pair&,const Pair&)=default;
    };
    struct Ticket {
        size_t slot=0;
        uint64_t serial=0;
        Pair pair{};
        friend bool operator==(const Ticket&,const Ticket&)=default;
    };
    struct HostAttachment {
        Ticket ticket{};
        uint64_t connection_epoch=0;
        const void* texture=nullptr;
        const void* buffer=nullptr;
        friend bool operator==(const HostAttachment&,const HostAttachment&)=default;
    };
    enum class State { Unregistered,Free,Reserved,Recording,GpuPending,Ready,HostArmed,HostOutstanding,Quarantined };

    GeneratedOutputPool()=default;
    GeneratedOutputPool(const GeneratedOutputPool&)=delete;
    GeneratedOutputPool& operator=(const GeneratedOutputPool&)=delete;
    // Dropping an unsafe owner could free memory still in a GPU or host's use.
    // Keep its entire slot/owner on heap until process exit instead. The
    // external callback owner must independently detach/guard callbacks
    // before destroying this pool; this class does not install callbacks.
    ~GeneratedOutputPool(){
        stop_accepting();
        for(auto& slot:slots_)if(slot&&(slot->state!=State::Free||!idle(*slot)))(void)slot.release();
    }

    bool initialize(std::array<Registration,count>&& resources,uint64_t device_epoch,
                    uint64_t connection_epoch,uint64_t generation,IdleCheck idle_check) {
        if(initialized_||!device_epoch||!connection_epoch||!generation||!idle_check)return false;
        const auto w=resources[0].width,h=resources[0].height;
        if(w<2||h<2||w>1920||h>1080)return false;
        for(const auto& r:resources)
            if(!r.owner.get()||!r.host_buffer||r.width!=w||r.height!=h||!idle_check(r.owner.get()))return false;
        if(resources[0].owner.get()==resources[1].owner.get()||resources[0].host_buffer==resources[1].host_buffer)return false;
        // Allocate the two wrappers before taking ownership; failures leave
        // the idle input registrations untouched. No per-use allocation.
        for(auto& slot:slots_){
            slot.reset(new(std::nothrow) Slot());
            if(!slot){for(auto& old:slots_)old.reset();return false;}
        }
        for(size_t i=0;i<count;++i){
            slots_[i]->owner=std::move(resources[i].owner);
            slots_[i]->buffer=resources[i].host_buffer;
            slots_[i]->state=State::Free;
        }
        device_epoch_=device_epoch;connection_epoch_=connection_epoch;generation_=generation;
        idle_check_=idle_check;width_=w;height_=h;initialized_=true;accepting_=true;
        return true;
    }
    State state(size_t i) const noexcept {return i<count&&slots_[i]?slots_[i]->state:State::Unregistered;}
    uint32_t width() const noexcept {return width_;}
    uint32_t height() const noexcept {return height_;}
    bool accepting() const noexcept {return accepting_&&!faulted_;}

    std::optional<Ticket> reserve(Pair pair) noexcept {
        if(!accepting()||pair.generation!=generation_||!pair.first||pair.first>=pair.second||serial_==std::numeric_limits<uint64_t>::max())return {};
        // One active host attachment plus at most one prepared/recording/GPU
        // candidate. Do not retain a queue of completed generated textures.
        for(const auto& s:slots_)
            if(s&&(s->state==State::Reserved||s->state==State::Recording||s->state==State::GpuPending||s->state==State::Ready))return {};
        for(size_t i=0;i<count;++i){
            auto& s=*slots_[i];if(s.state!=State::Free)continue;
            if(!idle(s)){quarantine(s);return {};}
            s.ticket={i,++serial_,pair};s.state=State::Reserved;return s.ticket;
        }
        return {};
    }
    // No texture reference escapes until the recording state is marked.
    Texture* begin_recording(Ticket t) noexcept {
        auto* s=find(t);
        if(!s||s->state!=State::Reserved||!accepting()||t.pair.generation!=generation_)return nullptr;
        if(!idle(*s)){quarantine(*s);return nullptr;}
        s->state=State::Recording;return s->owner.get();
    }
    bool cancel_reserved(Ticket t) noexcept {
        auto* s=find(t);if(!s||s->state!=State::Reserved)return false;
        return reclaim_if_idle(*s);
    }
    // Caller must prove the command was never submitted AND has been reset/
    // released; absence of a sequence or a timeout is not such proof.
    bool abort_recording_after_reset(Ticket t) noexcept {
        auto* s=find(t);if(!s||s->state!=State::Recording)return false;
        return reclaim_if_idle(*s);
    }
    bool gpu_submitted(Ticket t,uint64_t device_epoch,uint64_t sequence) noexcept {
        auto* s=find(t);if(!s)return false; // Old ticket must not poison newer owner.
        if(s->state!=State::Recording||device_epoch!=device_epoch_||!sequence||sequence<=last_submitted_||sequence<=gpu_retired_){
            quarantine(*s);return false;
        }
        s->sequence=sequence;last_submitted_=sequence;s->state=State::GpuPending;return true;
    }
    // Only actual same-device timeline completion AFTER stock command reset
    // can call this method. No polling, waiting or inferred completion here.
    bool retire_gpu_after_reset(uint64_t device_epoch,uint64_t sequence) noexcept {
        if(!initialized_||device_epoch!=device_epoch_)return false;
        if(sequence<gpu_retired_){
            // The completion authority regressed. Do not rely on any of
            // its earlier retirement observations to destroy an owner.
            faulted_=true;accepting_=false;
            for(auto& s:slots_)quarantine(*s);
            return false;
        }
        gpu_retired_=sequence;
        for(auto& s:slots_){
            if(s->state!=State::GpuPending||!s->sequence||s->sequence>sequence)continue;
            if(!idle(*s)){quarantine(*s);return false;}
            if(accepting()&&s->ticket.pair.generation==generation_)s->state=State::Ready;
            else make_free(*s); // stale GPU-only result, never attached.
        }
        return true;
    }
    bool discard_ready(Ticket t) noexcept {
        auto* s=find(t);if(!s||s->state!=State::Ready)return false;
        return reclaim_if_idle(*s);
    }
    // Resource-ownership intent, NOT permission to schedule/present. Caller
    // must independently obtain exact backend admission and ordered slot.
    // Set state before any possible host attach. An uncertain attempt must
    // remain armed/quarantined, not return to Free by timeout or feedback.
    std::optional<HostAttachment> arm_host_attachment(Ticket t) noexcept {
        auto* s=find(t);
        if(!s||s->state!=State::Ready||!accepting()||t.pair.generation!=generation_)return {};
        for(const auto& other:slots_)
            if(other->state==State::HostArmed||other->state==State::HostOutstanding)return {};
        if(!idle(*s)){quarantine(*s);return {};}
        s->state=State::HostArmed;
        return HostAttachment{t,connection_epoch_,s->owner.get(),s->buffer};
    }
    // Must run in the serialized owner action immediately after actual
    // attach+commit, before pumping host events. A host commit is not
    // cancellable by this class. Stale source generation does not release it.
    bool host_committed(const HostAttachment& a) noexcept {
        auto* s=find_attachment(a);if(!s)return false;
        if(s->state!=State::HostArmed){quarantine(*s);return false;}
        s->state=State::HostOutstanding;return true;
    }
    // Only when no host request could have consumed the buffer, not merely
    // a missing feedback/flush failure or a discarded presentation.
    bool abort_host_before_wire(const HostAttachment& a) noexcept {
        auto* s=find_attachment(a);if(!s||s->state!=State::HostArmed)return false;
        return reclaim_if_idle(*s);
    }
    // Must be relayed by the exact wl_buffer.release listener after stock
    // host ownership is released, never by wp_presentation feedback. A
    // correct listener keeps the unique ticket until that one release.
    bool host_buffer_released(const HostAttachment& a,const void* released_buffer,uint64_t connection_epoch) noexcept {
        auto* s=find_attachment(a);
        if(!s||released_buffer!=a.buffer||connection_epoch!=a.connection_epoch)return false;
        if(s->state!=State::HostOutstanding){quarantine(*s);return false;}
        return reclaim_if_idle(*s); // GPU already retired before host arm.
    }
    bool abandon_uncertain(Ticket t) noexcept {
        auto* s=find(t);if(!s)return false;quarantine(*s);return true;
    }
    // Focus/geometry/model change invalidates source eligibility, never
    // GPU or host leases. Old actual completion/release can still retire.
    bool advance_generation(uint64_t generation) noexcept {
        if(!initialized_||generation<=generation_)return false;
        generation_=generation;
        drop_unattached();return true;
    }
    // Fixed device/display connection epoch: do not repurpose these owners
    // after a disconnect/device loss. Retire on old evidence or quarantine.
    void stop_accepting() noexcept {accepting_=false;drop_unattached();}
    bool all_retired() const noexcept {
        for(const auto& s:slots_)if(s&&(s->state!=State::Free||!idle(*s)))return false;
        return true;
    }
private:
    struct Slot {
        Owner owner{};
        const void* buffer=nullptr;
        State state=State::Free;
        Ticket ticket{};
        uint64_t sequence=0;
    };
    Slot* find(Ticket t) noexcept {
        if(t.slot>=count||!t.serial||!slots_[t.slot]||slots_[t.slot]->ticket!=t)return nullptr;
        return slots_[t.slot].get();
    }
    Slot* find_attachment(const HostAttachment& a) noexcept {
        auto* s=find(a.ticket);
        return s&&a.connection_epoch==connection_epoch_&&a.texture==s->owner.get()&&a.buffer==s->buffer?s:nullptr;
    }
    bool idle(const Slot& s) const noexcept {return idle_check_&&s.owner.get()&&idle_check_(s.owner.get());}
    static void make_free(Slot& s) noexcept {s.ticket={};s.sequence=0;s.state=State::Free;}
    bool reclaim_if_idle(Slot& s) noexcept {
        if(!idle(s)){quarantine(s);return false;}
        make_free(s);return true;
    }
    void quarantine(Slot& s) noexcept {s.state=State::Quarantined;faulted_=true;accepting_=false;}
    void drop_unattached() noexcept {
        for(auto& s:slots_)if(s&&(s->state==State::Reserved||s->state==State::Ready))(void)reclaim_if_idle(*s);
    }
    std::array<std::unique_ptr<Slot>,count> slots_{};
    IdleCheck idle_check_=nullptr;
    bool initialized_=false,accepting_=false,faulted_=false;
    uint64_t device_epoch_=0,connection_epoch_=0,generation_=0,serial_=0,last_submitted_=0,gpu_retired_=0;
    uint32_t width_=0,height_=0;
};
}
