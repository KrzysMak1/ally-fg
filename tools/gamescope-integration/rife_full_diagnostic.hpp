#pragma once
// Diagnostic only. Stage8's observed identity is not NPU or scheduler admission.
#include "stock_rife_full_source.hpp"
#include "rife_reduced_pair.hpp"

namespace allyfg::gamescope_integration {
struct RifeFullDiagnosticView {
    RifeReducedPairView reduced;
    std::span<const uint8_t> a_native,b_native;
};
inline RifeFullStamp rife_full_stamp(const RifeReducedStamp& s) noexcept {
    return {s.ticket,s.generation,s.stock_sequence,s.real,s.revocation,s.observed_serial};
}
inline bool rife_diagnostic_current(const std::optional<RifeCurrentStamp>& c,const RifeReducedStamp& s) noexcept {
    return c&&*c==RifeCurrentStamp{s.generation,s.revocation,s.real.commit_id,s.real.ready_ns,s.observed_serial};
}
// Sole Stage7 worker. Reuses Stage8's exact adjacent-observation/freshness
// and immutable reduced store, with two independently owned native banks.
// This type has no model/process/FFI/export or presentation authority.
class RifeFullDiagnosticStore {
public:
    RifeFullDiagnosticStore()=default;
    RifeFullDiagnosticStore(const RifeFullDiagnosticStore&)=delete;
    RifeFullDiagnosticStore& operator=(const RifeFullDiagnosticStore&)=delete;
    bool init() noexcept {
        if(attempted_)return false;
        attempted_=true;
        for(auto& b:native_){b.reset(new(std::nothrow) uint8_t[RifeFullSourceCopy::max_bytes]);if(!b)return false;}
        initialized_=true;return true;
    }
    template<class Current,class Clock,class Deliver>
    RifeReducedStatus accept(const SnapshotSlots& states,const RifeFullSourceCopy& copy,const RifeReducedStamp& s,
            std::span<const uint8_t> reduced,Current&& current,Clock&& clock,Deliver&& deliver) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<std::optional<RifeCurrentStamp>,Current&>);
        static_assert(std::is_nothrow_invocable_r_v<uint64_t,Clock&>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Deliver&,RifeFullDiagnosticView>);
        if(!initialized_||busy_)return RifeReducedStatus::Dropped;
        struct Guard{bool& busy;~Guard(){busy=false;}}guard{busy_};busy_=true;
        auto drop=[&]() noexcept {
            anchor_.reset();
            // Fail-closed empty input through the real Stage8 store clears
            // its anchor too. No previous reduced frame survives a missing
            // full snapshot or revoked/malformed input.
            (void)reduced_.accept(s,{},current,clock,[](RifeReducedPairView) noexcept{return false;});
            return RifeReducedStatus::Dropped;
        };
        const auto before=current();const auto time=clock();
        const auto& d=s.real.domain;
        if(!rife_diagnostic_current(before,s)||s.ticket.index>=SnapshotSlots::count||!s.ticket.serial||!s.stock_sequence||!s.generation||
           !s.observed_serial||!s.revocation||!s.real.commit_id||!s.real.ready_ns||!time||time<s.real.ready_ns||time-s.real.ready_ns>250'000'000||
           !d.app_id||!d.window_seq||!d.sdr_bgra8||d.surface_epoch!=s.generation||d.geometry_epoch!=s.generation||d.display_epoch!=s.generation||
           d.width<2||d.height<2||d.width>1920||d.height>1080||!s.real.from_real_surface||!s.real.done||s.real.abandoned||!s.real.base_plane||
           reduced.size()!=rife_capture_bytes||!reduced.data())return drop();
        const unsigned bank=anchor_?1-anchor_bank_:0;
        const auto native_stamp=copy.copy_completed(states,s.ticket,rife_full_stamp(s),{native_[bank].get(),RifeFullSourceCopy::max_bytes});
        if(!native_stamp||*native_stamp!=rife_full_stamp(s)||current()!=before)return drop();
        const auto after=clock();if(after<time||after-s.real.ready_ns>250'000'000)return drop();
        const size_t native_bytes=size_t(d.width)*d.height*4u;
        const auto status=reduced_.accept(s,reduced,current,clock,[&](RifeReducedPairView pair) noexcept {
            // Exact Stage8 owned A/B identity and both source snapshots.
            // No app client pointer, stale slot or partial pair is accepted.
            if(!anchor_||*anchor_!=rife_full_stamp(pair.a)||*native_stamp!=rife_full_stamp(pair.b))return false;
            return deliver({pair,{native_[anchor_bank_].get(),native_bytes},{native_[bank].get(),native_bytes}});
        });
        if(status==RifeReducedStatus::Dropped){anchor_.reset();return status;}
        anchor_=*native_stamp;anchor_bank_=bank;return status;
    }
private:
    RifeReducedPairStore reduced_;
    std::array<std::unique_ptr<uint8_t[]>,2> native_;
    std::optional<RifeFullStamp> anchor_;
    unsigned anchor_bank_=0;
    bool attempted_=false,initialized_=false,busy_=false;
};
}
