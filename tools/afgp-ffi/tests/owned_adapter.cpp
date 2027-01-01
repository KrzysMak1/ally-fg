// Test-only controlled storage and ABI fixture. No compositor or NPU.
#include "../../gamescope-integration/afgp_completed_adapter.hpp"
#include <chrono>
#include <cstdio>
#include <memory>
#include <thread>

using namespace allyfg::gamescope_integration;
using S=AfgpAdapterStatus;
using Submit=decltype(&ally_afgp_submit);
using Poll=decltype(&ally_afgp_poll);
using namespace std::chrono_literals;

namespace {
uint64_t now_ns() {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0)return 0;
    return uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
}
#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr,"owned adapter fixture failed line %d: %s\n",__LINE__,#expr); return __LINE__; } } while(false)

Domain domain(uint64_t surface=1) {return {42,7,surface,1,1,1920,1080,true};}
AfgpAuthority synthetic_authority(uint64_t generation,Domain d=domain()) {
    // All evidence IDs are synthetic in this isolated test only.
    return {d,generation,11,22,33};
}
RealCommit real(Domain d,uint64_t id,uint64_t ns) {return {d,id,ns,true,true,false,true};}
PairTicket pair(uint64_t gen,const RealCommit& a,const RealCommit& b,uint64_t deadline) {
    return {gen,a.commit_id,b.commit_id,a.ready_ns,b.ready_ns,a.ready_ns+(b.ready_ns-a.ready_ns)/2,deadline};
}
struct SyntheticSlots {
    SnapshotSlots slots;
    struct Storage {
        SnapshotSlots::Ticket ticket{};
        RealCommit real{};
        uint64_t generation=0,deadline=0;
        std::optional<PairTicket> expected;
        std::array<uint8_t,ALLY_AFGP_FRAME_BYTES> bytes{};
    };
    std::array<Storage,2> storage{};
    unsigned reads=0;
    std::optional<SnapshotSlots::Ticket> publish(RealCommit r,uint64_t gen,uint64_t deadline,
            std::optional<PairTicket> expected,uint8_t value) {
        auto ticket=slots.reserve();
        if(!ticket)return {};
        auto& s=storage[ticket->index];
        s.ticket=*ticket;s.real=r;s.generation=gen;s.deadline=deadline;s.expected=expected;s.bytes.fill(value);
        if(!slots.submitted(*ticket)||!slots.completed(*ticket,true))return {};
        return ticket;
    }
    std::optional<CompletedCapture> read(SnapshotSlots::Ticket t) noexcept {
        ++reads;
        if(t.index>=storage.size()||slots.state(t.index)!=SnapshotSlots::State::WorkerBusy||
            storage[t.index].ticket!=t)return {};
        auto& s=storage[t.index];
        return CompletedCapture{s.real,s.generation,s.deadline,s.expected,s.bytes};
    }
    bool reclaim_overwrite(SnapshotSlots::Ticket t,uint8_t value) {
        if(!slots.reclaim(t.index))return false;
        // A compositor producer is now legally allowed to reuse/overwrite
        // the mapped bytes: the adapter must have detached its input.
        storage[t.index].bytes.fill(value);
        return true;
    }
    auto reader() {return [this](SnapshotSlots::Ticket t) noexcept {return read(t);};}
};

// Controlled fake ABI ONLY for ownership/BUSY assertions, not a model worker.
// Actual Rust FFI mock subprocess exercised separately below.
struct ProbeApi {
    unsigned submits=0,polls=0;
    uint64_t gen=0,id=0,deadline=0;
    uint8_t first=0,last=0;
    bool busy=false;
    int32_t poll_status=ALLY_AFGP_EMPTY;
    ally_afgp_result next{};
    static int32_t submit(const ally_afgp_handle* handle,uint64_t generation,uint64_t frame,
            uint64_t end,const uint8_t* bytes,size_t size) {
        auto* p=reinterpret_cast<ProbeApi*>(const_cast<ally_afgp_handle*>(handle));
        if(size!=ALLY_AFGP_FRAME_BYTES||!bytes)return ALLY_AFGP_INVALID;
        ++p->submits;p->gen=generation;p->id=frame;p->deadline=end;
        p->first=bytes[0];p->last=bytes[size-1];
        return p->busy?ALLY_AFGP_BUSY:ALLY_AFGP_OK;
    }
    static int32_t poll(const ally_afgp_handle* handle,ally_afgp_result* out,uint8_t* texture,size_t size) {
        auto* p=reinterpret_cast<ProbeApi*>(const_cast<ally_afgp_handle*>(handle));
        ++p->polls;
        if(size!=ALLY_AFGP_TEXTURE_BYTES||!texture||!out)return ALLY_AFGP_INVALID;
        const auto status=p->poll_status;p->poll_status=ALLY_AFGP_EMPTY;
        if(status!=ALLY_AFGP_OK)return status;
        *out=p->next;
        if(out->kind==ALLY_AFGP_READY)std::memset(texture,0x55,size);
        return status;
    }
    void reply(uint32_t kind,uint64_t generation,uint64_t first_id,uint64_t second_id) {
        next={generation,first_id,second_id,100'000'000,kind,kind==ALLY_AFGP_READY?ALLY_AFGP_TEXTURE_BYTES:0};
        poll_status=ALLY_AFGP_OK;
    }
};
int ownership_case() {
    ProbeApi fake;
    auto h=reinterpret_cast<ally_afgp_handle*>(&fake);
    auto adapter=std::make_unique<AfgpCompletedAdapter>(h,ProbeApi::submit,ProbeApi::poll);
    auto source=std::make_unique<SyntheticSlots>();
    auto d=domain();
    auto a=real(d,10,now_ns()-100'000'000);
    auto b=real(d,12,a.ready_ns+10'000'000);
    auto c=real(d,13,b.ready_ns+10'000'000);
    auto end=now_ns()+2'000'000'000;
    auto unqualified=synthetic_authority(1);unqualified.npu_admission=0;
    CHECK(!adapter->arm(unqualified));
    auto t=source->publish(a,1,end,{},0x11);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Unqualified);
    CHECK(source->reads==0&&source->reclaim_overwrite(*t,0xEE)&&fake.submits==0);
    CHECK(!adapter->arm(synthetic_authority(1))); // failed generation consumed
    CHECK(adapter->arm(synthetic_authority(2)));
    t=source->publish(a,2,end,{},0x11);CHECK(t);
    bool guarded_reader=false;
    CHECK(adapter->capture_latest(source->slots,[&](SnapshotSlots::Ticket claimed) noexcept {
        guarded_reader=adapter->poll_latest()==S::Busy&&adapter->submit_latest()==S::Busy;
        return source->read(claimed);
    })==S::Captured);
    CHECK(guarded_reader&&source->reclaim_overwrite(*t,0xEE));
    CHECK(adapter->submit_latest()==S::Submitted);
    CHECK(fake.id==10&&fake.first==0x11&&fake.last==0x11);
    fake.reply(ALLY_AFGP_PRIMED,2,10,10);
    CHECK(adapter->poll_latest()==S::Dropped);

    auto p=pair(2,a,b,end);
    t=source->publish(b,2,end,p,0x22);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured);
    CHECK(source->reclaim_overwrite(*t,0xEE));
    fake.busy=true;
    CHECK(adapter->submit_latest()==S::Busy);
    CHECK(fake.id==12&&fake.first==0x22&&fake.last==0x22);
    // BUSY retains owned pending bytes; a more recent completed slot replaces
    // them. No second pending heap allocation or mapped pointer retention.
    auto newer=pair(2,a,c,end);
    t=source->publish(c,2,end,newer,0x33);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured);
    const auto serial=t->serial;
    CHECK(source->reclaim_overwrite(*t,0xEE));
    fake.busy=false;
    CHECK(adapter->submit_latest()==S::Submitted);
    CHECK(fake.id==13&&fake.first==0x33&&fake.last==0x33);
    fake.reply(ALLY_AFGP_READY,2,10,12);
    CHECK(adapter->poll_latest()==S::Dropped); // stale reply can't overwrite latest identity
    fake.reply(ALLY_AFGP_READY,2,10,13);
    CHECK(adapter->poll_latest()==S::Ready);
    CHECK(!adapter->consume_result(p,[](AfgpResultView) noexcept{}));
    bool consumed=false,blocked_reentry=false;
    CHECK(adapter->consume_result(newer,[&](AfgpResultView view) noexcept {
        consumed=view.pair==newer&&view.capture_serial==serial&&
                 view.textures.size()==ALLY_AFGP_TEXTURE_BYTES&&view.textures.front()==0x55&&view.textures.back()==0x55;
        blocked_reentry=adapter->poll_latest()==S::Busy&&adapter->submit_latest()==S::Busy;
    }));
    CHECK(consumed&&blocked_reentry);
    CHECK(!adapter->consume_result(newer,[](AfgpResultView) noexcept{}));

    // Two READY GPU slots: only latest is copied and older can be reclaimed,
    // no old ticket can later refer to borrowed bytes.
    auto e=real(d,14,c.ready_ns+10'000'000);
    auto f=real(d,15,e.ready_ns+10'000'000);
    const auto expiry=now_ns()+80'000'000;
    auto oldest=source->publish(e,2,expiry,pair(2,c,e,expiry),0x44);
    auto latest=source->publish(f,2,expiry,pair(2,c,f,expiry),0x66);
    CHECK(oldest&&latest);
    const auto count=source->reads;
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured);
    CHECK(source->reads==count+1&&source->reclaim_overwrite(*oldest,0xEE)&&source->reclaim_overwrite(*latest,0xEE));
    CHECK(adapter->submit_latest()==S::Submitted&&fake.id==15&&fake.first==0x66);
    while(now_ns()<=expiry)std::this_thread::sleep_for(2ms);
    fake.reply(ALLY_AFGP_READY,2,13,15);
    CHECK(adapter->poll_latest()==S::Expired);
    CHECK(!adapter->consume_result(pair(2,c,f,expiry),[](AfgpResultView) noexcept{}));

    auto g=real(d,16,f.ready_ns+10'000'000);
    end=now_ns()+2'000'000'000;
    t=source->publish(g,2,end,pair(2,f,g,end),0x77);CHECK(t);
    const auto submitted_count=fake.submits;
    CHECK(adapter->capture_latest(source->slots,[&](SnapshotSlots::Ticket claimed) noexcept {
        auto view=source->read(claimed);
        if(view)view->bgra=view->bgra.first(ALLY_AFGP_FRAME_BYTES-1);
        return view;
    })==S::Dropped);
    CHECK(source->reclaim_overwrite(*t,0xEE)&&adapter->submit_latest()==S::Idle&&fake.submits==submitted_count);
    auto hframe=real(d,17,g.ready_ns+10'000'000);
    const auto output_expiry=now_ns()+80'000'000;
    auto output_pair=pair(2,g,hframe,output_expiry);
    t=source->publish(hframe,2,output_expiry,output_pair,0x88);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(adapter->submit_latest()==S::Submitted);
    fake.reply(ALLY_AFGP_READY,2,16,17);
    CHECK(adapter->poll_latest()==S::Ready);
    while(now_ns()<=output_expiry)std::this_thread::sleep_for(2ms);
    CHECK(!adapter->consume_result(output_pair,[](AfgpResultView) noexcept{}));

    adapter->disarm();
    const auto old_polls=fake.polls;
    CHECK(adapter->poll_latest()==S::Unqualified&&fake.polls==old_polls);
    CHECK(adapter->arm(synthetic_authority(3,domain(2))));
    end=now_ns()+2'000'000'000;
    auto old=source->publish(real(d,16,now_ns()-1'000'000),2,end,{},0x77);
    CHECK(old&&adapter->capture_latest(source->slots,source->reader())==S::Dropped&&source->reclaim_overwrite(*old,0xEE));
    fake.poll_status=ALLY_AFGP_FAILED;
    CHECK(adapter->poll_latest()==S::Failed&&adapter->failed());
    CHECK(!adapter->arm(synthetic_authority(4,domain(2)))); // fresh handle required after failure
    return 0;
}
S await_reply(AfgpCompletedAdapter& adapter,uint64_t until) {
    while(now_ns()<until) {
        const auto s=adapter.poll_latest();
        if(s!=S::Idle&&s!=S::Busy)return s;
        std::this_thread::sleep_for(2ms);
    }
    return S::Expired;
}
S submit_bounded(AfgpCompletedAdapter& adapter,uint64_t until) {
    while(now_ns()<until) {
        const auto s=adapter.submit_latest();
        if(s!=S::Busy)return s;
        std::this_thread::sleep_for(1ms);
    }
    return S::Expired;
}
int actual_case(ally_afgp_handle* h,Submit submit,Poll poll) {
    auto adapter=std::make_unique<AfgpCompletedAdapter>(h,submit,poll);
    auto source=std::make_unique<SyntheticSlots>();
    const auto d=domain();auto base=now_ns()-100'000'000;
    const auto a=real(d,1,base),b=real(d,2,base+10'000'000),c=real(d,3,base+20'000'000),e=real(d,4,base+30'000'000);
    const auto deadline=now_ns()+2'000'000'000;
    CHECK(adapter->arm(synthetic_authority(1)));
    auto send=[&](RealCommit frame,std::optional<PairTicket> expected,uint8_t value) {
        auto t=source->publish(frame,1,deadline,expected,value);
        return t&&adapter->capture_latest(source->slots,source->reader())==S::Captured&&
            source->reclaim_overwrite(*t,0xEE)&&submit_bounded(*adapter,deadline)==S::Submitted;
    };
    CHECK(send(a,{},0x11));
    CHECK(await_reply(*adapter,deadline)==S::Dropped); // actual PRIMED
    CHECK(send(b,pair(1,a,b,deadline),0x22));
    CHECK(await_reply(*adapter,deadline)==S::Dropped); // actual STATIC
    auto mismatch=pair(1,b,c,deadline);
    CHECK(send(c,mismatch,0x33));
    CHECK(await_reply(*adapter,deadline)==S::Dropped); // actual READY uses 1->3, not 2->3
    CHECK(!adapter->consume_result(mismatch,[](AfgpResultView) noexcept{}));
    auto expected=pair(1,c,e,deadline);
    CHECK(send(e,expected,0x44));
    CHECK(await_reply(*adapter,deadline)==S::Ready); // actual anchor advanced to 3
    bool match=false;
    CHECK(adapter->consume_result(expected,[&](AfgpResultView view) noexcept {
        match=view.pair==expected&&view.capture_serial&&view.textures.size()==ALLY_AFGP_TEXTURE_BYTES&&
            view.textures.front()==0&&view.textures.back()==0;
    }));
    CHECK(match&&!adapter->consume_result(expected,[](AfgpResultView) noexcept{}));
    return 0;
}
int actual_cancel_case(ally_afgp_handle* h,Submit submit,Poll poll) {
    auto adapter=std::make_unique<AfgpCompletedAdapter>(h,submit,poll);
    auto source=std::make_unique<SyntheticSlots>();
    auto d=domain();auto base=now_ns()-100'000'000;
    const auto a=real(d,10,base),b=real(d,12,base+10'000'000);
    auto deadline=now_ns()+2'000'000'000;
    CHECK(adapter->arm(synthetic_authority(1,d)));
    auto t=source->publish(a,1,deadline,{},0x11);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(submit_bounded(*adapter,deadline)==S::Submitted&&await_reply(*adapter,deadline)==S::Dropped);
    auto cancelled=pair(1,a,b,deadline);
    t=source->publish(b,1,deadline,cancelled,0x22);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(submit_bounded(*adapter,deadline)==S::Submitted);
    adapter->disarm();
    CHECK(adapter->poll_latest()==S::Unqualified);
    d=domain(2);CHECK(adapter->arm(synthetic_authority(2,d)));
    const auto next=real(d,20,now_ns()-1'000'000);
    deadline=now_ns()+2'000'000'000;
    t=source->publish(next,2,deadline,{},0x33);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(submit_bounded(*adapter,deadline)==S::Submitted);
    CHECK(await_reply(*adapter,deadline)==S::Dropped); // no old generation READY published
    CHECK(!adapter->consume_result(cancelled,[](AfgpResultView) noexcept{}));
    auto next_b=real(d,21,next.ready_ns+16'666'667);
    auto expected=pair(2,next,next_b,deadline);
    t=source->publish(next_b,2,deadline,expected,0x44);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(submit_bounded(*adapter,deadline)==S::Submitted&&await_reply(*adapter,deadline)==S::Ready);
    CHECK(adapter->consume_result(expected,[](AfgpResultView) noexcept{})); // exact new generation survives
    auto later=real(d,22,next_b.ready_ns+16'666'667);
    const auto expiry=now_ns()+80'000'000; // existing slow mock delay is 120 ms
    auto expiring=pair(2,next_b,later,expiry);
    t=source->publish(later,2,expiry,expiring,0x55);CHECK(t);
    CHECK(adapter->capture_latest(source->slots,source->reader())==S::Captured&&source->reclaim_overwrite(*t,0xEE));
    CHECK(submit_bounded(*adapter,expiry)==S::Submitted);
    const auto wait_until=now_ns()+250'000'000;
    while(now_ns()<wait_until) {
        auto status=adapter->poll_latest();
        CHECK(status==S::Idle||status==S::Busy||status==S::Expired||status==S::Dropped);
        std::this_thread::sleep_for(2ms);
    }
    CHECK(!adapter->consume_result(expiring,[](AfgpResultView) noexcept{}));
    return 0;
}
}
extern "C" int run_owned_adapter(ally_afgp_handle* normal,ally_afgp_handle* slow,Submit submit,Poll poll) {
    CHECK(normal&&slow&&submit&&poll&&now_ns()>1'000'000'000);
    if(auto status=ownership_case())return status;
    if(auto status=actual_case(normal,submit,poll))return status;
    if(auto status=actual_cancel_case(slow,submit,poll))return status;
    std::puts("PASS bounded completed-slot -> actual async C ABI adapter (synthetic authority only)");
    return 0;
}
