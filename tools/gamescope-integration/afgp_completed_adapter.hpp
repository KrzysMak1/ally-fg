#pragma once
// Standalone candidate for the sole CPU worker consuming completed Stage4
// slots. NOT included by any stock Gamescope patch or executable.
#include "pair_gate.hpp"
#include "snapshot_slots.hpp"
#include "../afgp-ffi/include/ally_afgp.h"
#include <array>
#include <cstring>
#include <ctime>
#include <span>
#include <type_traits>
#include <utility>

namespace allyfg::gamescope_integration {

struct AfgpAuthority {
    Domain domain{};
    uint64_t generation=0;
    // Independently verified by the owner; never inferred from an AFGP
    // status, a worker's self-report, or a compile/software probe.
    // Evidence identifiers, not self-certifying booleans. The adapter cannot
    // verify them; the future audited owner must provide and revoke them.
    uint64_t npu_admission=0,driver_admission=0,nested_capture_admission=0;
};

struct CompletedCapture {
    RealCommit real{};
    uint64_t generation=0,deadline_ns=0;
    // Optional on a seed. A READY reply without an exact expected pair is
    // never usable. This is the host policy's pair, not worker history guessed
    // from adjacent IDs.
    std::optional<PairTicket> expected_pair;
    std::span<const uint8_t> bgra;
};

enum class AfgpAdapterStatus { Idle, Unqualified, Dropped, Expired, Busy, Captured, Submitted, Ready, Failed };

struct AfgpResultView {
    PairTicket pair{};
    uint64_t capture_serial=0;
    std::span<const uint8_t> textures; // only during synchronous consume callback
};

class AfgpCompletedAdapter {
    static_assert(ALLY_AFGP_FRAME_BYTES==384u*256u*4u);
    static_assert(ALLY_AFGP_TEXTURE_BYTES==589824u);
public:
    using Submit=decltype(&ally_afgp_submit);
    using Poll=decltype(&ally_afgp_poll);
    // Handle lifetime belongs to the off-render control thread. Adapter
    // does not create, stop or own a worker; quiesce/disarm before its stop.
    AfgpCompletedAdapter(const ally_afgp_handle* handle,Submit submit,Poll poll) noexcept
        :handle_(handle),submit_(submit),poll_(poll) {}
    AfgpCompletedAdapter(const AfgpCompletedAdapter&)=delete;
    AfgpCompletedAdapter& operator=(const AfgpCompletedAdapter&)=delete;

    bool arm(const AfgpAuthority& authority) noexcept {
        if(borrowing_)return false;
        disarm();
        if(!authority.generation||authority.generation<=generation_watermark_) return false;
        generation_watermark_=authority.generation;
        if(failed_||!handle_||!submit_||!poll_||!authority.npu_admission||
            !authority.driver_admission||!authority.nested_capture_admission||!valid_domain(authority.domain))
            return false;
        authority_=authority;
        last_capture_serial_=last_frame_id_=last_ready_ns_=0;
        return true;
    }
    void disarm() noexcept {
        authority_.reset();clear_work();
    }
    bool failed() const noexcept {return failed_;}

    // sole worker consumer of these slots; no concurrent calls to this
    // adapter. read(ticket) must return the actual immutable view of that
    // exact claimed completed slot while it is WorkerBusy, or nullopt.
    // No read callback at all for unqualified generations.
    template<class Read>
    AfgpAdapterStatus capture_latest(SnapshotSlots& slots,Read&& read) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<std::optional<CompletedCapture>,Read&,SnapshotSlots::Ticket>);
        if(borrowing_)return AfgpAdapterStatus::Busy;
        auto ticket=slots.claim_latest();
        if(!ticket)return failed_?AfgpAdapterStatus::Failed:AfgpAdapterStatus::Idle;
        auto finish_slot=[&]() noexcept {
            if(slots.worker_finished(*ticket))return true;
            fail();return false;
        };
        if(!authority_||failed_) {
            if(!finish_slot())return AfgpAdapterStatus::Failed;
            return failed_?AfgpAdapterStatus::Failed:AfgpAdapterStatus::Unqualified;
        }
        const uint64_t before=clock_now();
        if(!before){finish_slot();fail();return AfgpAdapterStatus::Failed;}
        borrowing_=true;
        auto frame=read(*ticket);
        borrowing_=false;
        if(!authority_||failed_) {
            frame.reset();
            if(!finish_slot())return AfgpAdapterStatus::Failed;
            return failed_?AfgpAdapterStatus::Failed:AfgpAdapterStatus::Unqualified;
        }
        if(slots.state(ticket->index)!=SnapshotSlots::State::WorkerBusy){
            frame.reset();fail();return AfgpAdapterStatus::Failed;
        }
        if(!frame||frame->generation!=authority_->generation||
            frame->real.domain!=authority_->domain||ticket->serial<=last_capture_serial_||
            !frame->real.commit_id||frame->real.commit_id<=last_frame_id_) {
            frame.reset();
            return finish_slot()?AfgpAdapterStatus::Dropped:AfgpAdapterStatus::Failed;
        }
        // A newer selected real frame supersedes the older pending, accepted
        // and ready slots even if this newer frame is malformed/expired.
        last_capture_serial_=ticket->serial;last_frame_id_=frame->real.commit_id;
        clear_work();
        const bool time_valid=frame->real.ready_ns>last_ready_ns_&&frame->real.ready_ns<=before;
        if(time_valid)last_ready_ns_=frame->real.ready_ns;
        if(!time_valid||!eligible(frame->real)||!valid_pair(*frame)||
            frame->bgra.size()!=input_.size()||!frame->bgra.data()) {
            frame.reset();
            return finish_slot()?AfgpAdapterStatus::Dropped:AfgpAdapterStatus::Failed;
        }
        if(frame->deadline_ns<=before||frame->deadline_ns-before>300'000'000'000ull) {
            frame.reset();
            return finish_slot()?AfgpAdapterStatus::Expired:AfgpAdapterStatus::Failed;
        }
        // Read while the slot is owned, then release; no pointer from the
        // mapped Stage4 source survives the call. AFGP submit later copies
        // this owned buffer into Rust, not the mapped GPU allocation.
        std::memcpy(input_.data(),frame->bgra.data(),input_.size());
        const Metadata owned{frame->generation,frame->real.commit_id,frame->deadline_ns,ticket->serial,frame->expected_pair};
        frame.reset();
        if(!finish_slot())return AfgpAdapterStatus::Failed;
        const uint64_t after=clock_now();
        if(!after){fail();return AfgpAdapterStatus::Failed;}
        if(after>=owned.deadline)return AfgpAdapterStatus::Expired;
        pending_=owned;return AfgpAdapterStatus::Captured;
    }

    AfgpAdapterStatus submit_latest() noexcept {
        if(borrowing_)return AfgpAdapterStatus::Busy;
        if(failed_)return AfgpAdapterStatus::Failed;
        if(!authority_)return AfgpAdapterStatus::Unqualified;
        if(!pending_)return AfgpAdapterStatus::Idle;
        const auto now=clock_now();
        if(!now){fail();return AfgpAdapterStatus::Failed;}
        if(now>=pending_->deadline){pending_.reset();return AfgpAdapterStatus::Expired;}
        const int32_t status=submit_(handle_,pending_->generation,pending_->id,pending_->deadline,input_.data(),input_.size());
        if(status==ALLY_AFGP_BUSY)return AfgpAdapterStatus::Busy;
        if(status==ALLY_AFGP_EXPIRED){pending_.reset();return AfgpAdapterStatus::Expired;}
        if(status!=ALLY_AFGP_OK){fail();return AfgpAdapterStatus::Failed;}
        accepted_=pending_;pending_.reset();
        const auto after=clock_now();
        if(!after){fail();return AfgpAdapterStatus::Failed;}
        if(after>=accepted_->deadline){accepted_.reset();return AfgpAdapterStatus::Expired;}
        return AfgpAdapterStatus::Submitted;
    }

    AfgpAdapterStatus poll_latest() noexcept {
        if(borrowing_)return AfgpAdapterStatus::Busy;
        if(failed_)return AfgpAdapterStatus::Failed;
        if(!authority_)return AfgpAdapterStatus::Unqualified;
        const auto now=clock_now();
        if(!now){fail();return AfgpAdapterStatus::Failed;}
        if(ready_) {
            if(now<ready_->deadline)return AfgpAdapterStatus::Ready; // don't overwrite owned output
            ready_.reset();return AfgpAdapterStatus::Expired;
        }
        ally_afgp_result result{};
        const int32_t status=poll_(handle_,&result,output_.data(),output_.size());
        if(status==ALLY_AFGP_BUSY)return AfgpAdapterStatus::Busy;
        if(status==ALLY_AFGP_EMPTY||status==ALLY_AFGP_EXPIRED) {
            if(accepted_&&now>=accepted_->deadline)accepted_.reset();
            return status==ALLY_AFGP_EXPIRED?AfgpAdapterStatus::Expired:AfgpAdapterStatus::Idle;
        }
        if(status!=ALLY_AFGP_OK){fail();return AfgpAdapterStatus::Failed;}
        const auto after=clock_now();
        if(!after){fail();return AfgpAdapterStatus::Failed;}
        // Old replies are drained but never published. In particular a newer
        // capture that has not submitted yet still invalidated old results.
        if(!accepted_||result.generation!=accepted_->generation||result.second_id!=accepted_->id)
            return AfgpAdapterStatus::Dropped;
        auto accepted=*accepted_;accepted_.reset();
        if(after>=accepted.deadline||!result.remaining_ns)return AfgpAdapterStatus::Expired;
        if(result.kind!=ALLY_AFGP_READY||result.texture_bytes!=output_.size()||!accepted.expected||
            result.first_id!=accepted.expected->a_id||result.second_id!=accepted.expected->b_id||
            result.generation!=accepted.expected->epoch)return AfgpAdapterStatus::Dropped;
        ready_=accepted;return AfgpAdapterStatus::Ready;
    }

    // One-shot borrow of owned output, synchronous only. Caller must not
    // retain the span; later poll/arm/capture can reuse storage. This does
    // not imply a generated frame was composed or presented.
    template<class Use>
    bool consume_result(const PairTicket& ticket,Use&& use) noexcept {
        static_assert(std::is_nothrow_invocable_v<Use&,AfgpResultView>);
        if(borrowing_||!authority_||failed_||!ready_||!ready_->expected||*ready_->expected!=ticket)return false;
        const auto now=clock_now();
        if(!now){fail();return false;}
        if(now>=ready_->deadline){ready_.reset();return false;}
        const AfgpResultView view{ticket,ready_->serial,output_};
        ready_.reset(); // consumed once
        borrowing_=true;use(view);borrowing_=false;return true;
    }

private:
    struct Metadata {
        uint64_t generation,id,deadline,serial;
        std::optional<PairTicket> expected;
    };
    static bool valid_domain(const Domain& d) noexcept {
        return d.app_id&&d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
            d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080;
    }
    static bool eligible(const RealCommit& r) noexcept {
        return r.commit_id&&r.ready_ns&&r.from_real_surface&&r.done&&!r.abandoned&&r.base_plane;
    }
    static bool valid_pair(const CompletedCapture& c) noexcept {
        if(!c.expected_pair)return true;
        const auto& p=*c.expected_pair;
        if(p.epoch!=c.generation||p.b_id!=c.real.commit_id||!p.a_id||p.a_id>=p.b_id||
            p.b_ns!=c.real.ready_ns||!p.a_ns||p.a_ns>=p.b_ns||p.deadline_ns!=c.deadline_ns)return false;
        const auto gap=p.b_ns-p.a_ns;
        return gap>=2&&gap<=250'000'000&&p.midpoint_ns==p.a_ns+gap/2;
    }
    uint64_t clock_now() noexcept {
        timespec t{};
        if(clock_gettime(CLOCK_MONOTONIC,&t)!=0||t.tv_sec<0||t.tv_nsec<0||t.tv_nsec>=1'000'000'000||
            uint64_t(t.tv_sec)>(UINT64_MAX-uint64_t(t.tv_nsec))/1'000'000'000)return 0;
        const uint64_t now=uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
        if(!now||now<last_now_)return 0;
        last_now_=now;return now;
    }
    void clear_work() noexcept {pending_.reset();accepted_.reset();ready_.reset();}
    void fail() noexcept {failed_=true;disarm();}
    const ally_afgp_handle* handle_;
    Submit submit_;
    Poll poll_;
    std::optional<AfgpAuthority> authority_;
    std::optional<Metadata> pending_,accepted_,ready_;
    std::array<uint8_t,ALLY_AFGP_FRAME_BYTES> input_{};
    std::array<uint8_t,ALLY_AFGP_TEXTURE_BYTES> output_{};
    uint64_t generation_watermark_=0,last_capture_serial_=0,last_frame_id_=0,last_ready_ns_=0,last_now_=0;
    bool failed_=false,borrowing_=false;
};
}
