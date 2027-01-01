#pragma once
#include "neutral_control.hpp"
#include "../../gamescope-integration/rife_reduced_pair.hpp"
#include <optional>

namespace allyfg::rife_neutral_control {
namespace gs=allyfg::gamescope_integration;
// Trusted local control owner's explicit, immutable diagnostic permission.
// This neither authenticates a Steam launch nor establishes physical NPU,
// host presentation timing, or permission to display a generated frame.
struct DiagnosticSession {
    uint64_t identity=0,generation=0,revocation=0;
    gs::Domain domain{};
    uint64_t expiry=0; // CLOCK_MONOTONIC diagnostic session expiry only
};
class DiagnosticAuthority {
public:
    using Current=bool(*)(void*,const DiagnosticSession&) noexcept;
    using Clock=uint64_t(*)(void*) noexcept;
    DiagnosticAuthority(const gs::RifeCaptureEpochTracker& tracker,DiagnosticSession session,
                        Current authority,Clock clock,void* context) noexcept:
        tracker_(tracker),session_(session),authority_(authority),clock_(clock),context_(context){}
    DiagnosticAuthority(const DiagnosticAuthority&)=delete;
    DiagnosticAuthority& operator=(const DiagnosticAuthority&)=delete;
    // Any thread may revoke. External authority callback and clock must be
    // thread-safe, bounded, and alive until producer/control work quiesces.
    void revoke() noexcept {revoked_.store(true);}
    bool session_current() const noexcept {
        const auto before=tracker_.current();
        if(!session_check(before))return false;
        // Session permission binds the immutable source generation/revocation,
        // not one B. Ordinary real progression while idle is allowed; map()
        // and current(id) independently require the exact B throughout.
        const auto after=tracker_.current();
        return after&&after->generation==session_.generation&&after->revocation==session_.revocation&&!revoked_.load();
    }
    // Sole existing Stage9 capture worker calls map synchronously in its
    // owned-pair callback. No pixel read, FFI, allocation, or lock. Failed
    // or busy offers may consume an identity; they may never be retried.
    std::optional<ally_rife_pair_v1> map(const gs::RifeReducedPairView& p,uint64_t expiry) noexcept {
        const auto before=tracker_.current();
        const auto now=clock_?clock_(context_):0;
        const auto& a=p.a;const auto& b=p.b;
        if(!session_check(before)||!matches(before,b)||!valid(a)||!valid(b)||
           p.generation!=session_.generation||!p.serial||p.serial<=serial_||
           b.real.commit_id<=last_b_commit_||b.real.ready_ns<=last_b_ready_||b.observed_serial<=last_b_observed_||
           b.ticket.serial<=last_b_ticket_||b.stock_sequence<=last_b_sequence_||
           a.real.commit_id>=b.real.commit_id||a.real.ready_ns>=b.real.ready_ns||
           b.real.ready_ns-a.real.ready_ns<2||a.ticket.serial>=b.ticket.serial||
           a.stock_sequence>=b.stock_sequence||a.observed_serial==UINT64_MAX||
           b.observed_serial!=a.observed_serial+1||!live(a.real.ready_ns,b.real.ready_ns,expiry,now))return {};
        if(pair_id_==UINT64_MAX||publication_.load()>UINT64_MAX-2){revoke();return {};}
        const auto& d=session_.domain;
        ExactPair id{{p.generation,pair_id_+1,a.real.commit_id,b.real.commit_id,d.width,d.height,a.real.ready_ns,b.real.ready_ns,expiry},
            b.revocation,p.serial,d.app_id,d.window_seq,d.surface_epoch,d.geometry_epoch,d.display_epoch,
            {a.ticket.index,a.ticket.serial,a.stock_sequence,a.observed_serial},{b.ticket.index,b.ticket.serial,b.stock_sequence,b.observed_serial}};
        if(!session_check(before)||tracker_.current()!=before||!live(id.key.a_pts,id.key.b_pts,expiry,clock_(context_))||revoked_.load())return {};
        publish(id);serial_=p.serial;++pair_id_;
        last_b_commit_=b.real.commit_id;last_b_ready_=b.real.ready_ns;last_b_observed_=b.observed_serial;
        last_b_ticket_=b.ticket.serial;last_b_sequence_=b.stock_sequence;
        if(!current(id))return {};
        return id.key;
    }
    // Stage10 Current callback. Revalidates exact issued identity and
    // current B, external authority, absolute diagnostic expiry and epoch.
    // A newer real C immediately makes prior pair diagnostic work stale.
    bool current(const ExactPair& id) const noexcept {
        const auto before=tracker_.current();
        if(!session_check(before)||!before||
           *before!=gs::RifeCurrentStamp{id.key.generation,id.revocation,id.key.second,id.key.b_pts,id.b.observed}||
           !issued(id)||!live(id.key.a_pts,id.key.b_pts,id.key.deadline,clock_(context_)))return false;
        return tracker_.current()==before&&!revoked_.load();
    }
    // Neutral v2 drop candidate ONLY: exact previously issued pair, still
    // within original deadline and independently current same epoch, but
    // strictly newer selected real B. Not permission to consume or render.
    // Missing/current-conflicted/revoked/expired authority remains cancel.
    bool drop_current(const ExactPair& id) const noexcept {
        const auto before=tracker_.current();
        if(!session_check(before)||!before||!issued(id)||
           id.key.generation!=session_.generation||id.revocation!=session_.revocation||
           before->commit<=id.key.second||before->ready_ns<=id.key.b_pts||before->observed_serial<=id.b.observed||
           !live(id.key.a_pts,id.key.b_pts,id.key.deadline,clock_(context_)))return false;
        return tracker_.current()==before&&!revoked_.load();
    }
    static bool drop_callback(void* context,const ExactPair& id) noexcept {
        return context&&static_cast<const DiagnosticAuthority*>(context)->drop_current(id);
    }
    static bool callback(void* context,const ExactPair& id) noexcept {
        return context&&static_cast<const DiagnosticAuthority*>(context)->current(id);
    }
private:
    static constexpr uint64_t freshness=250'000'000ull;
    bool session_check(const std::optional<gs::RifeCurrentStamp>& stamp) const noexcept {
        if(revoked_.load()||!authority_||!clock_||!stamp||!session_.identity||!session_.generation||!session_.revocation||
           stamp->generation!=session_.generation||stamp->revocation!=session_.revocation)return false;
        const auto& d=session_.domain;const auto now=clock_(context_);
        if(!d.app_id||!d.window_seq||!d.sdr_bgra8||d.width<2||d.height<2||d.width>1920||d.height>1080||
           d.surface_epoch!=session_.generation||d.geometry_epoch!=session_.generation||d.display_epoch!=session_.generation||
           !session_live(now)||!authority_(context_,session_))return false;
        // The independently trusted callback is bounded, not instantaneous.
        // Recheck the absolute expiry even on the admission/idle path.
        const auto after=clock_(context_);
        return after>=now&&session_live(after);
    }
    bool session_live(uint64_t now) const noexcept {
        return now&&session_.expiry>now&&session_.expiry-now<=max_ns;
    }
    bool valid(const gs::RifeReducedStamp& s) const noexcept {
        const auto& r=s.real;
        return s.generation==session_.generation&&s.revocation==session_.revocation&&r.domain==session_.domain&&
            s.ticket.index<gs::SnapshotSlots::count&&s.ticket.serial&&s.stock_sequence&&s.observed_serial&&
            r.commit_id&&r.ready_ns&&r.from_real_surface&&r.done&&!r.abandoned&&r.base_plane;
    }
    static bool matches(const std::optional<gs::RifeCurrentStamp>& c,const gs::RifeReducedStamp& s) noexcept {
        return c&&*c==gs::RifeCurrentStamp{s.generation,s.revocation,s.real.commit_id,s.real.ready_ns,s.observed_serial};
    }
    bool live(uint64_t a,uint64_t b,uint64_t expiry,uint64_t now) const noexcept {
        return a&&a<b&&b<=now&&expiry>now&&expiry<=session_.expiry&&expiry-a<=freshness;
    }
    // One writer, no cross-thread plain reads. All exact issued fields in
    // one seqlock publication; readers never spin or use a torn snapshot.
    static constexpr size_t words=24;
    static std::array<uint64_t,words> encode(const ExactPair& p) noexcept {
        const auto& k=p.key;
        return {k.generation,k.pair,k.first,k.second,k.width,k.height,k.a_pts,k.b_pts,k.deadline,
            p.revocation,p.diagnostic_serial,p.app,p.window,p.surface_epoch,p.geometry_epoch,p.display_epoch,
            p.a.index,p.a.serial,p.a.sequence,p.a.observed,p.b.index,p.b.serial,p.b.sequence,p.b.observed};
    }
    void publish(const ExactPair& p) noexcept {
        const auto old=publication_.load();const auto encoded=encode(p);
        publication_.store(old+1);
        for(size_t i=0;i<words;++i)issued_[i].store(encoded[i]);
        publication_.store(old+2);
    }
    bool issued(const ExactPair& p) const noexcept {
        const auto first=publication_.load();if(!first||(first&1))return false;
        const auto encoded=encode(p);
        for(size_t i=0;i<words;++i)if(issued_[i].load()!=encoded[i])return false;
        return publication_.load()==first;
    }
    static_assert(std::atomic<uint64_t>::is_always_lock_free&&std::atomic<bool>::is_always_lock_free);
    const gs::RifeCaptureEpochTracker& tracker_;
    const DiagnosticSession session_;
    const Current authority_;
    const Clock clock_;
    void* const context_;
    std::atomic<bool> revoked_{false};
    uint64_t pair_id_=0,serial_=0; // sole capture worker
    uint64_t last_b_commit_=0,last_b_ready_=0,last_b_observed_=0,last_b_ticket_=0,last_b_sequence_=0;
    std::atomic<uint64_t> publication_{0};
    std::array<std::atomic<uint64_t>,words> issued_{};
};
}
