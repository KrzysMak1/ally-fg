#pragma once
#include "present_identity.hpp"
#include <ctime>

// Standalone diagnostic admission policy; does not schedule or present.
// The owner must bind each event to its exact connector/connection epoch.
// A reported clock ID or parsed stderr line is NOT proof of that provenance.
namespace allyfg::gamescope_integration {
struct HostClockDomain {
    uint64_t epoch,connector;
    uint32_t app;
    uint64_t window;
    uint32_t clock_id;
    // Trusted external evidence: same Linux kernel AND time namespace, clock
    // continuity, and a justified bound on host timestamp error. None is
    // established by this module or by wp_presentation alone.
    bool same_clock_domain_verified;
    uint64_t timestamp_uncertainty_ns,max_age_ns;
};
struct HostFeedback {
    uint64_t epoch,connector;
    PresentToken token;
    bool discarded;
    uint32_t sec_hi,sec_lo,nsec,refresh_ns,seq_hi,seq_lo,flags;
    // Trusted local CLOCK_MONOTONIC samples bracketing callback processing.
    uint64_t received_before_ns,received_after_ns;
};
enum class AdmissionKind {Rejected,Seed,Regular};
struct ClockAdmission {
    AdmissionKind kind=AdmissionKind::Rejected;
    // Inclusive interval in the independently verified local monotonic domain.
    // Only the reported timestamp is bounded, not actual physical scanout.
    uint64_t lower_ns=0,upper_ns=0;
};
class HostClockAdmission {
public:
    // Called on the compositor owner thread. Explicitly disarm before focus,
    // connection, output, namespace, clock or geometry changes. Epochs never
    // go backwards or wrap. Invalid selection fails closed.
    bool arm(HostClockDomain d) noexcept {
        disarm();
        if(!d.epoch||d.epoch<=last_epoch_||!d.connector||!d.app||!d.window||
           d.clock_id!=uint32_t(CLOCK_MONOTONIC)||!d.same_clock_domain_verified||
           !d.timestamp_uncertainty_ns||d.timestamp_uncertainty_ns>250'000||
           !d.max_age_ns||d.max_age_ns>250'000'000) return false;
        last_epoch_=d.epoch;selected_=d;return true;
    }
    void disarm() noexcept {
        selected_.reset();anchor_.reset();last_commit_=last_time_=last_seq_=last_received_after_=0;
        // Token serial is process-wide; preserve the high water mark.
    }
    ClockAdmission observe(const HostFeedback& f) noexcept {
        if(!selected_||f.epoch!=selected_->epoch||f.connector!=selected_->connector||
           f.token.identity.app!=selected_->app||f.token.identity.window!=selected_->window)
            return {}; // foreign/stale epoch has no authority over current cadence
        // The connection's clock ID is immutable. A conflict in this exact
        // epoch/source disarms even if the feedback token is duplicate/stale.
        // Consume a valid fresh conflict serial before disarming so re-arm
        // cannot make that token eligible again.
        if(f.token.clock_id!=selected_->clock_id) {
            if(f.token.identity&&f.token.serial>last_serial_) last_serial_=f.token.serial;
            disarm();return {};
        }
        // Every same-domain callback has a trusted sequential local bracket,
        // even a discarded, stale or otherwise rejected feedback record.
        const bool valid_bracket=f.received_before_ns>=last_received_after_&&
            f.received_after_ns>=f.received_before_ns&&
            f.received_after_ns-f.received_before_ns<=1'000'000;
        if(valid_bracket) last_received_after_=f.received_after_ns;
        if(f.token.serial<=last_serial_||!f.token.identity) return break_cadence();
        last_serial_=f.token.serial;
        if(f.token.identity.commit<=last_commit_) return break_cadence();
        last_commit_=f.token.identity.commit;
        if(!valid_bracket||f.discarded) return break_cadence(); // no timestamp/sequence implied
        if(f.nsec>=1'000'000'000u) return break_cadence();
        const uint64_t sec=(uint64_t(f.sec_hi)<<32)|f.sec_lo;
        const uint64_t seq=(uint64_t(f.seq_hi)<<32)|f.seq_lo;
        constexpr auto max=std::numeric_limits<uint64_t>::max();
        constexpr uint64_t billion=1'000'000'000;
        if(sec>(max-f.nsec)/billion) return break_cadence();
        const uint64_t ns=sec*billion+f.nsec,u=selected_->timestamp_uncertainty_ns;
        if(ns<=last_time_||ns<=u||ns>max-u) return break_cadence();
        const uint64_t lo=ns-u,hi=ns+u;
        if(hi>f.received_before_ns||f.received_after_ns-lo>selected_->max_age_ns)
            return break_cadence();
        // Local time and sequence watermarks cannot be lowered by an invalid
        // event. The next valid sample can only seed a fresh cadence interval.
        last_time_=ns;
        if(!seq||seq<=last_seq_) return break_cadence();
        last_seq_=seq;
        // wp_presentation v1 flags: require vsync, hw_clock, hw_completion;
        // allow zero_copy but do not infer physical panel or actual VRR.
        if((f.flags&7u)!=7u||(f.flags&~15u)||f.refresh_ns<1'000'000||
           f.refresh_ns>250'000'000) return break_cadence();
        if(!anchor_) {
            anchor_=Sample{ns,hi,seq,f.refresh_ns};return {AdmissionKind::Seed,lo,hi};
        }
        const uint64_t delta=ns-anchor_->time_ns;
        const uint64_t refresh=anchor_->refresh_ns;
        const uint64_t error=delta>refresh?delta-refresh:refresh-delta;
        // Strict consecutive reported refresh counts, stable nonzero period,
        // distinct bounded intervals. Two timestamp error bounds plus one ns
        // integer rounding; no rate estimation, no synthetic clock ticks.
        if(seq-anchor_->seq!=1||f.refresh_ns!=refresh||lo<=anchor_->upper_ns||error>2*u+1)
            return break_cadence();
        anchor_=Sample{ns,hi,seq,f.refresh_ns};return {AdmissionKind::Regular,lo,hi};
    }
private:
    struct Sample {uint64_t time_ns,upper_ns,seq,refresh_ns;};
    ClockAdmission break_cadence() noexcept {anchor_.reset();return {};}
    std::optional<HostClockDomain> selected_;
    std::optional<Sample> anchor_;
    uint64_t last_epoch_=0,last_serial_=0,last_commit_=0,last_time_=0,last_seq_=0,last_received_after_=0;
};
}
