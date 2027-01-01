#pragma once
// Standalone sole-worker adapter from an externally proven completed Stage4 slot.
// This neither owns model inference nor wires any stock Gamescope entry point.
#include "pair_gate.hpp"
#include "snapshot_slots.hpp"
#include <array>
#include <bit>
#include <cstring>
#include <ctime>
#include <limits>
#include <span>
#include <type_traits>

namespace allyfg::gamescope_integration {
struct RifeStage4Authority {
    Domain domain{};
    uint64_t generation=0,npu_admission=0,driver_admission=0,nested_capture_admission=0;
};
struct RifePairIdentity {
    Domain domain{};
    PairTicket ticket{};
    uint64_t pair=0; // external supervisor pair counter, not inferred from slot IDs
    friend bool operator==(const RifePairIdentity&,const RifePairIdentity&)=default;
};
struct RifeCompletedCapture {
    SnapshotSlots::Ticket slot{};
    uint64_t generation=0;
    RealCommit real{};
    uint64_t deadline_ns=0;
    std::span<const uint8_t> bgra; // only actual Stage4 raw BGRA8, while WorkerBusy
    std::optional<RifePairIdentity> expected_pair;
};
enum class RifeCaptureStatus { Idle, Busy, Unqualified, Dropped, Expired, Seed, Ready, Failed };
struct RifeInputView {
    RifePairIdentity identity{};
    SnapshotSlots::Ticket a_capture{},b_capture{};
    std::span<const uint8_t> sc01_header,a,b; // synchronous callback only
};
class RifeStage4Adapter {
public:
    static constexpr size_t pixels=384u*256u,bgra_bytes=pixels*4,nchw_bytes=pixels*3*4;
    static_assert(sizeof(float)==4&&std::numeric_limits<float>::is_iec559);
    RifeStage4Adapter()=default;
    RifeStage4Adapter(const RifeStage4Adapter&)=delete;
    RifeStage4Adapter& operator=(const RifeStage4Adapter&)=delete;
    // Same process CLOCK_MONOTONIC as PairTicket and SC01. No wall-clock fallback.
    static uint64_t monotonic_now() noexcept {
        timespec t{};
        if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0||t.tv_nsec<0||t.tv_nsec>=1'000'000'000||
           uint64_t(t.tv_sec)>(UINT64_MAX-uint64_t(t.tv_nsec))/1'000'000'000)return 0;
        return uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
    }
    bool arm(RifeStage4Authority a) noexcept {
        if(busy_)return false;
        disarm();
        if(!a.generation||a.generation<=generation_watermark_)return false;
        generation_watermark_=a.generation;
        if(failed_||!valid_domain(a.domain)||!a.npu_admission||!a.driver_admission||!a.nested_capture_admission)return false;
        authority_=a;last_id_=last_pts_=last_pair_=0;return true;
    }
    // Single worker owner, disarm may re-enter only to revoke (never overwrites bytes).
    void disarm() noexcept {authority_.reset();clear();}
    bool failed()const noexcept{return failed_;}

    template<class Read,class Current>
    RifeCaptureStatus capture_latest(SnapshotSlots& slots,Read&& read,Current&& current) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<std::optional<RifeCompletedCapture>,Read&,SnapshotSlots::Ticket>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Current&,const RifePairIdentity&>);
        if(busy_)return RifeCaptureStatus::Busy;
        auto t=slots.claim_latest();
        if(!t)return failed_?RifeCaptureStatus::Failed:RifeCaptureStatus::Idle;
        auto finish=[&]() noexcept {if(slots.worker_finished(*t))return true;fail();return false;};
        ready_.reset(); // any newer capture invalidates old candidate; no pending queue
        if(!authority_||failed_){clear();return finish()?(failed_?RifeCaptureStatus::Failed:RifeCaptureStatus::Unqualified):RifeCaptureStatus::Failed;}
        const auto before=now();
        if(!before){finish();fail();return RifeCaptureStatus::Failed;}
        busy_=true;auto f=read(*t);busy_=false;
        if(!authority_||failed_){f.reset();clear();return finish()?RifeCaptureStatus::Unqualified:RifeCaptureStatus::Failed;}
        if(slots.state(t->index)!=SnapshotSlots::State::WorkerBusy){f.reset();fail();return RifeCaptureStatus::Failed;}
        if(!f||f->slot!=*t||f->generation!=authority_->generation||f->real.domain!=authority_->domain||
           !f->real.commit_id||f->real.commit_id<=last_id_){f.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;}
        last_id_=f->real.commit_id;
        const bool time_ok=f->real.ready_ns>last_pts_&&f->real.ready_ns<=before;
        if(time_ok)last_pts_=f->real.ready_ns;
        if(!time_ok||!eligible(f->real)||f->bgra.size()!=bgra_bytes||!f->bgra.data()){
            f.reset();clear();return finish()?RifeCaptureStatus::Dropped:RifeCaptureStatus::Failed;
        }
        if(f->deadline_ns<=before||f->deadline_ns-before>30'000'000'000ull){
            f.reset();clear();return finish()?RifeCaptureStatus::Expired:RifeCaptureStatus::Failed;
        }
        // Copy exact bytes while slot owned. No mapped pointer survives WorkerDone.
        std::memcpy(scratch_.data(),f->bgra.data(),bgra_bytes);
        const Anchor next{f->real,*t,f->deadline_ns};const auto requested=f->expected_pair;
        f.reset();if(!finish())return RifeCaptureStatus::Failed;
        const auto after=now();
        if(!after){fail();return RifeCaptureStatus::Failed;}
        if(after>=next.deadline){clear();return RifeCaptureStatus::Expired;}
        bool pair_ok=anchor_&&requested&&anchor_->deadline>after&&valid_pair(*requested,*anchor_,next);
        if(pair_ok){busy_=true;pair_ok=current(*requested);busy_=false;}
        if(!authority_||failed_){clear();return RifeCaptureStatus::Unqualified;}
        if(pair_ok){
            encode(anchor_bytes_,a_);encode(scratch_,b_);make_header(*requested);
            auto done=now();if(!done){fail();return RifeCaptureStatus::Failed;}
            busy_=true;pair_ok=done<requested->ticket.deadline_ns&&current(*requested);busy_=false;
            if(!authority_||failed_){clear();return RifeCaptureStatus::Unqualified;}
            if(pair_ok){
                const auto checked=now();if(!checked){fail();return RifeCaptureStatus::Failed;}
                if(checked<requested->ticket.deadline_ns){ready_=Ready{*requested,anchor_->slot,next.slot};last_pair_=requested->pair;}
            }
        }
        anchor_=next;anchor_bytes_.swap(scratch_);
        return ready_?RifeCaptureStatus::Ready:RifeCaptureStatus::Seed;
    }
    // Exact one-shot handoff of *owned* inputs. Callback must synchronously
    // copy all bytes/accept all or return false, never retain a span. It must not
    // perform blocking pipe writes here. Rust owner reconstructs SC01 itself.
    template<class Current,class Deliver>
    bool consume(const RifePairIdentity& key,Current&& current,Deliver&& deliver) noexcept {
        static_assert(std::is_nothrow_invocable_r_v<bool,Current&,const RifePairIdentity&>);
        static_assert(std::is_nothrow_invocable_r_v<bool,Deliver&,RifeInputView>);
        if(busy_||!authority_||failed_||!ready_||ready_->key!=key)return false;
        const auto n=now();if(!n){fail();return false;}
        auto item=*ready_;ready_.reset(); // no retries even on partial acceptance
        if(n>=key.ticket.deadline_ns)return false;
        busy_=true;bool ok=current(key);busy_=false;
        if(!ok||!authority_||failed_)return false;
        const auto start=now();if(!start){fail();return false;}
        if(start>=key.ticket.deadline_ns)return false;
        busy_=true;ok=deliver({key,item.a,item.b,header_,a_,b_});busy_=false;
        const auto end=now();if(!end){fail();return false;}
        if(!ok||!authority_||failed_||end>=key.ticket.deadline_ns)return false;
        busy_=true;ok=current(key);busy_=false;
        const auto checked=now();if(!checked){fail();return false;}
        return ok&&authority_.has_value()&&!failed_&&checked<key.ticket.deadline_ns;
    }
private:
    using Raw=std::array<uint8_t,bgra_bytes>;
    using Nchw=std::array<uint8_t,nchw_bytes>;
    struct Anchor { RealCommit real;SnapshotSlots::Ticket slot;uint64_t deadline; };
    struct Ready { RifePairIdentity key;SnapshotSlots::Ticket a,b; };
    static bool valid_domain(const Domain& d) noexcept {
        return d.app_id&&d.window_seq&&d.surface_epoch&&d.geometry_epoch&&d.display_epoch&&d.sdr_bgra8&&
            d.width>=2&&d.height>=2&&d.width<=1920&&d.height<=1080;
    }
    static bool eligible(const RealCommit& r) noexcept {return r.from_real_surface&&r.done&&!r.abandoned&&r.base_plane;}
    bool valid_pair(const RifePairIdentity& k,const Anchor& a,const Anchor& b)const noexcept {
        const auto& p=k.ticket;
        if(k.domain!=authority_->domain||k.pair<=last_pair_||p.epoch!=authority_->generation||
            p.a_id!=a.real.commit_id||p.b_id!=b.real.commit_id||p.a_ns!=a.real.ready_ns||p.b_ns!=b.real.ready_ns||
            p.b_id<=p.a_id||p.b_ns<=p.a_ns||p.b_ns>=UINT64_MAX-1||p.deadline_ns!=b.deadline)return false;
        const auto gap=p.b_ns-p.a_ns;
        return gap>=2&&gap<=250'000'000&&p.midpoint_ns==p.a_ns+gap/2;
    }
    static void put(uint8_t* dst,uint64_t value,size_t bytes) noexcept {
        for(size_t i=0;i<bytes;++i)dst[i]=uint8_t(value>>(8*i));
    }
    // Constant evaluated normalization avoids -ffast-math reciprocal changes.
    static constexpr auto normalize=[] {
        std::array<uint32_t,256> bits{};
        for(size_t i=0;i<bits.size();++i)bits[i]=std::bit_cast<uint32_t>(float(i)/255.0f);
        return bits;
    }();
    static void encode(const Raw& raw,Nchw& out) noexcept {
        for(size_t c=0;c<3;++c)for(size_t i=0;i<pixels;++i)
            put(out.data()+(c*pixels+i)*4,normalize[raw[i*4+2-c]],4);
    }
    void make_header(const RifePairIdentity& k) noexcept {
        const auto& p=k.ticket;std::memcpy(header_.data(),"SC01",4);
        put(header_.data()+4,1,2);put(header_.data()+6,1,2);put(header_.data()+8,2*nchw_bytes,4);
        put(header_.data()+12,p.epoch,8);put(header_.data()+20,k.pair,8);put(header_.data()+28,p.a_id,8);put(header_.data()+36,p.b_id,8);
        put(header_.data()+44,k.domain.width,4);put(header_.data()+48,k.domain.height,4);
        put(header_.data()+52,p.a_ns,8);put(header_.data()+60,p.b_ns,8);put(header_.data()+68,p.midpoint_ns,8);put(header_.data()+76,p.deadline_ns,8);
    }
    uint64_t now() noexcept {auto n=monotonic_now();if(!n||n<last_now_)return 0;last_now_=n;return n;}
    void clear() noexcept {anchor_.reset();ready_.reset();}
    void fail() noexcept {failed_=true;disarm();}
    std::optional<RifeStage4Authority> authority_;
    std::optional<Anchor> anchor_;
    std::optional<Ready> ready_;
    Raw anchor_bytes_{},scratch_{};
    Nchw a_{},b_{};
    std::array<uint8_t,84> header_{};
    uint64_t generation_watermark_=0,last_id_=0,last_pts_=0,last_pair_=0,last_now_=0;
    bool busy_=false,failed_=false;
};
}
