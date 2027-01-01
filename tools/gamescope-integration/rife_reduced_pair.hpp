#pragma once
#include "pair_gate.hpp"
#include "snapshot_slots.hpp"
#include "rife_capture_profile.hpp"
#include <array>
#include <atomic>
#include <cstring>
#include <ctime>
#include <limits>
#include <span>
#include <type_traits>

namespace allyfg::gamescope_integration {
// Owner-thread-only comparisons. Never publish pointer values or client refs.
struct RifeObservedKey {
    uint32_t app=0;
    uint64_t window=0,focus_serial=0;
    const void* surface=nullptr;
    const void* connector=nullptr;
    uint64_t connector_key=0;
    uint32_t width=0,height=0,output_width=0,output_height=0,refresh=0,rotation=0,color_origin=0;
    friend bool operator==(const RifeObservedKey&,const RifeObservedKey&)=default;
};
inline bool rife_real_equal(const RealCommit& a,const RealCommit& b) noexcept {
    return a.domain==b.domain&&a.commit_id==b.commit_id&&a.ready_ns==b.ready_ns&&
        a.from_real_surface==b.from_real_surface&&a.done==b.done&&a.abandoned==b.abandoned&&a.base_plane==b.base_plane;
}
struct RifeFrameIdentity {
    uint64_t generation=0,revocation=0;
    RealCommit real{};
    uint64_t observed_serial=0;
    explicit operator bool() const noexcept {return generation&&revocation&&real.commit_id&&real.ready_ns&&observed_serial;}
    friend bool operator==(const RifeFrameIdentity& a,const RifeFrameIdentity& b) noexcept {
        return a.generation==b.generation&&a.revocation==b.revocation&&a.observed_serial==b.observed_serial&&rife_real_equal(a.real,b.real);
    }
};
struct RifeCurrentStamp {
    uint64_t generation=0,revocation=0,commit=0,ready_ns=0,observed_serial=0;
    friend bool operator==(const RifeCurrentStamp&,const RifeCurrentStamp&)=default;
};
// Conservative observed diagnostic generation, NOT independent physical
// connector/device admission or a scheduler clock. Single owner publishes
// numeric current state; any thread can revoke, workers never read key_.
class RifeCaptureEpochTracker {
public:
    // One lock-free atomic encodes both active focus transitions and
    // revocation. A reader cannot sample an inactive count from after a
    // transition while sampling its revocation from before that transition.
    static_assert(std::atomic<uint64_t>::is_always_lock_free);
    void cancel() noexcept {
        auto old=gate_.load();
        if(old==UINT64_MAX)return;
        if(!can_advance(old)){gate_.store(UINT64_MAX);return;}
        // A colliding successful update also advances revocation.
        (void)gate_.compare_exchange_strong(old,old+gate_step);
    }
    bool begin_focus_transition() noexcept {
        auto old=gate_.load();
        if(old==UINT64_MAX)return false;
        if(!can_advance(old)||(old&transition_mask)==transition_mask||
           !gate_.compare_exchange_strong(old,old+gate_step+1)){
            // Do not spin on the timing path or lose an uncounted transition.
            gate_.store(UINT64_MAX);return false;
        }
        return true;
    }
    void end_focus_transition(bool counted) noexcept {
        if(!counted)return;
        auto old=gate_.load();
        if(old==UINT64_MAX)return;
        if(!can_advance(old)||!(old&transition_mask)||
           !gate_.compare_exchange_strong(old,old+gate_step-1))
            gate_.store(UINT64_MAX);
    }
    uint64_t observation_revocation() const noexcept {
        const auto gate=gate_.load();
        return gate==UINT64_MAX||(gate&transition_mask)?UINT64_MAX:gate>>transition_bits;
    }
    RifeFrameIdentity observe(RifeObservedKey key,uint64_t commit,uint64_t ready_ns,uint64_t now_ns,
                              uint64_t observed_revocation=0) noexcept {
        const auto gate=gate_.load();
        if(gate==UINT64_MAX||(gate&transition_mask))return {};
        const auto revoke=gate>>transition_bits;
        if((observed_revocation&&observed_revocation!=revoke)||!valid_key(key)||!commit||!ready_ns||!now_ns||ready_ns>now_ns){
            clear();return {};
        }
        if(blocked_key_){
            if(*blocked_key_==key&&(commit<=blocked_commit_||ready_ns<=blocked_ready_)){
                clear();return {};
            }
            blocked_key_.reset();
        }
        const bool changed=!key_||*key_!=key||revoke!=owner_revoke_;
        if(changed){
            if(generation_==UINT64_MAX){clear();return {};}
            ++generation_;key_=key;owner_revoke_=revoke;last_commit_=last_ready_=observed_serial_=0;
        }
        if(commit<last_commit_||ready_ns<last_ready_||
           (commit==last_commit_&&ready_ns!=last_ready_)||
           (commit>last_commit_&&ready_ns==last_ready_)){
            blocked_key_=key;blocked_commit_=last_commit_;blocked_ready_=last_ready_;
            cancel();clear();return {};
        }
        if(commit!=last_commit_){
            if(observed_serial_==UINT64_MAX){cancel();clear();return {};}
            ++observed_serial_;
        }
        last_commit_=commit;last_ready_=ready_ns;
        RifeCurrentStamp stamp{generation_,revoke,commit,ready_ns,observed_serial_};
        if(gate_.load()!=gate)return {};
        if(!publish(stamp))return {};
        // A transition racing publication makes this stamp ineligible;
        // current() independently refuses throughout the bracket.
        if(gate_.load()!=gate)return {};
        // One conservative generation for all observed transitions. These
        // IDs are not independently qualified surface/geometry/DRM epochs.
        Domain d{key.app,key.window,generation_,generation_,generation_,key.width,key.height,true};
        return {generation_,revoke,{d,commit,ready_ns,true,true,false,true},observed_serial_};
    }
    std::optional<RifeCurrentStamp> current() const noexcept {
        // All atomics seq_cst. No plain cross-thread reads, no spinning.
        const auto gate=gate_.load();
        if(gate==UINT64_MAX||(gate&transition_mask))return {};
        const auto first=publication_.load();
        if(!first||(first&1))return {};
        RifeCurrentStamp s{published_generation_.load(),published_revocation_.load(),
                           published_commit_.load(),published_ready_.load(),published_observed_serial_.load()};
        if(publication_.load()!=first||!s.generation||!s.revocation||!s.observed_serial||
           (gate>>transition_bits)!=s.revocation||gate_.load()!=gate)return {};
        return s;
    }
private:
    static bool valid_key(const RifeObservedKey& k) noexcept {
        return k.app&&k.window&&k.surface&&k.connector&&k.width>=2&&k.height>=2&&
            k.width<=1920&&k.height<=1080&&k.output_width&&k.output_height&&k.refresh&&
            !k.rotation&&(k.color_origin==1||k.color_origin==2);
    }
    bool publish(RifeCurrentStamp s) noexcept {
        if(s==owner_published_)return !exhausted_;
        const auto old=publication_.load();
        if(exhausted_||old>UINT64_MAX-2){exhausted_=true;gate_.store(UINT64_MAX);return false;}
        publication_.store(old+1);
        published_generation_.store(s.generation);published_revocation_.store(s.revocation);
        published_commit_.store(s.commit);published_ready_.store(s.ready_ns);published_observed_serial_.store(s.observed_serial);
        publication_.store(old+2);owner_published_=s;return true;
    }
    void clear() noexcept {key_.reset();last_commit_=last_ready_=observed_serial_=0;(void)publish({});}
    static constexpr unsigned transition_bits=16;
    static constexpr uint64_t gate_step=uint64_t(1)<<transition_bits;
    static constexpr uint64_t transition_mask=gate_step-1;
    static constexpr bool can_advance(uint64_t gate) noexcept {
        return (gate>>transition_bits)<((UINT64_MAX>>transition_bits)-1);
    }
    std::atomic<uint64_t> gate_{gate_step},publication_{0},published_generation_{0},
        published_revocation_{0},published_commit_{0},published_ready_{0},published_observed_serial_{0};
    std::optional<RifeObservedKey> key_,blocked_key_;
    uint64_t blocked_commit_=0,blocked_ready_=0;
    RifeCurrentStamp owner_published_{};
    uint64_t generation_=0,owner_revoke_=0,last_commit_=0,last_ready_=0,observed_serial_=0;
    bool exhausted_=false;
};
inline RifeCaptureEpochTracker& rife_capture_epoch_tracker(){static RifeCaptureEpochTracker tracker;return tracker;}
inline uint64_t rife_diagnostic_now() noexcept {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0||t.tv_nsec<0||t.tv_nsec>=1'000'000'000||
       uint64_t(t.tv_sec)>(UINT64_MAX-uint64_t(t.tv_nsec))/1'000'000'000)return 0;
    return uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
}

struct RifeReducedStamp {
    SnapshotSlots::Ticket ticket{};
    uint64_t generation=0,stock_sequence=0;
    RealCommit real{};
    uint64_t revocation=0,observed_serial=0;
};
struct RifeReducedPairView {
    RifeReducedStamp a,b;
    uint64_t generation=0,serial=0;
    std::span<const uint8_t> a_fp32,b_fp32; // only during synchronous diagnostic callback
};
enum class RifeReducedStatus {Dropped,Seed,Pair};
// Single CPU worker owns two fixed FP32 banks (allocated with its containing
// owner once). No captured pointer, queue, process, model or output frame.
class RifeReducedPairStore {
public:
    RifeReducedPairStore()=default;
    RifeReducedPairStore(const RifeReducedPairStore&)=delete;
    RifeReducedPairStore& operator=(const RifeReducedPairStore&)=delete;
    template<class Current,class Clock,class Deliver>
    RifeReducedStatus accept(const RifeReducedStamp& s,std::span<const uint8_t> src,
                             Current&& current,Clock&& clock,Deliver&& deliver) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<std::optional<RifeCurrentStamp>,Current&>);
        static_assert(std::is_nothrow_invocable_r_v<uint64_t,Clock&>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Deliver&,RifeReducedPairView>);
        if(busy_)return RifeReducedStatus::Dropped;
        struct Guard {bool& busy;~Guard(){busy=false;}} guard{busy_};busy_=true;
        auto drop=[&]() noexcept {anchor_.reset();return RifeReducedStatus::Dropped;};
        const auto before=current();const auto time=clock();
        if(!valid_stamp(s)||!matches(before,s)||!fresh(s,time)||src.size()!=rife_capture_bytes||!src.data())
            return drop();
        if(s.generation<generation_||s.ticket.serial<=last_serial_||s.stock_sequence<=last_seq_)return drop();
        if(s.generation>generation_){anchor_.reset();generation_=s.generation;last_commit_=last_ready_=0;}
        if(s.real.commit_id<=last_commit_||s.real.ready_ns<=last_ready_)return drop();
        last_serial_=s.ticket.serial;last_seq_=s.stock_sequence;last_commit_=s.real.commit_id;last_ready_=s.real.ready_ns;
        const unsigned bank=anchor_?1-anchor_bank_:0;
        std::memcpy(banks_[bank].data(),src.data(),rife_capture_bytes);
        for(size_t i=0;i<rife_capture_bytes;i+=4){
            uint32_t word=0;std::memcpy(&word,banks_[bank].data()+i,4);
            if(!rife_capture_word_valid(word))return drop();
        }
        auto after=current();auto later=clock();
        if(after!=before||later<time||!fresh(s,later))return drop();
        if(!anchor_||anchor_->generation!=s.generation||anchor_->real.domain!=s.real.domain||
           !fresh(*anchor_,later)||anchor_->observed_serial==UINT64_MAX||s.observed_serial!=anchor_->observed_serial+1||
           s.real.ready_ns-anchor_->real.ready_ns<2||
           s.real.ready_ns-anchor_->real.ready_ns>freshness_ns){
            anchor_=s;anchor_bank_=bank;return RifeReducedStatus::Seed;
        }
        if(pair_serial_==UINT64_MAX)return drop();
        const uint64_t serial=++pair_serial_;
        if(!deliver({*anchor_,s,s.generation,serial,banks_[anchor_bank_],banks_[bank]}))return drop();
        auto end=clock();auto checked=current();
        if(checked!=before||end<later||!fresh(s,end)||!fresh(*anchor_,end))return drop();
        anchor_=s;anchor_bank_=bank;return RifeReducedStatus::Pair;
    }
private:
    static constexpr uint64_t freshness_ns=250'000'000; // diagnostic only, never presentation deadline
    static bool valid_stamp(const RifeReducedStamp& s) noexcept {
        const auto& d=s.real.domain;
        return s.ticket.index<SnapshotSlots::count&&s.ticket.serial&&s.stock_sequence&&s.generation&&s.revocation&&s.observed_serial&&
           d.app_id&&d.window_seq&&d.surface_epoch==s.generation&&d.geometry_epoch==s.generation&&
           d.display_epoch==s.generation&&d.sdr_bgra8&&d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080&&
           s.real.commit_id&&s.real.ready_ns&&s.real.from_real_surface&&s.real.done&&!s.real.abandoned&&s.real.base_plane;
    }
    static bool matches(const std::optional<RifeCurrentStamp>& c,const RifeReducedStamp& s) noexcept {
        return c&&*c==RifeCurrentStamp{s.generation,s.revocation,s.real.commit_id,s.real.ready_ns,s.observed_serial};
    }
    static bool fresh(const RifeReducedStamp& s,uint64_t now) noexcept {
        return now>=s.real.ready_ns&&now-s.real.ready_ns<=freshness_ns;
    }
    std::array<std::array<uint8_t,rife_capture_bytes>,2> banks_{};
    std::optional<RifeReducedStamp> anchor_;
    unsigned anchor_bank_=0;
    uint64_t generation_=0,last_serial_=0,last_seq_=0,last_commit_=0,last_ready_=0,pair_serial_=0;
    bool busy_=false;
};
}
