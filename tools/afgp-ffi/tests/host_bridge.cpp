// Test-only C++ fixture. Actual Rust C ABI functions supplied as pointers by
// the unit-test executable; no mock creation symbol in the production ABI.
#include "../include/ally_afgp.h"
#include "../../gamescope-integration/present_clock.hpp"
#include "../../gamescope-integration/pair_gate.hpp"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <thread>
#include <vector>

using namespace allyfg::gamescope_integration;
using Submit = decltype(&ally_afgp_submit);
using Poll = decltype(&ally_afgp_poll);
using namespace std::chrono_literals;

namespace {
constexpr uint64_t period=16'666'667, u=100'000;
uint64_t now_ns() {
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0) return 0;
    return uint64_t(t.tv_sec)*1'000'000'000+uint64_t(t.tv_nsec);
}
#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr,"host bridge fixture failed line %d: %s\n",__LINE__,#expr); return __LINE__; } } while(false)

Domain domain(uint64_t surface_epoch=1) {
    return {42,7,surface_epoch,1,1,384,256,true};
}
RealCommit real(Domain d,uint64_t id,uint64_t time) {
    return {d,id,time,true,true,false,true};
}
HostClockDomain clock_domain(uint64_t epoch) {
    // All clock-domain evidence and timestamps are controlled test fixture
    // values, not proof about a host compositor or physical panel.
    return {epoch,77,42,7,CLOCK_MONOTONIC,true,u,250'000'000};
}
HostFeedback event(uint64_t serial,uint64_t commit,uint64_t ns,uint64_t seq,uint64_t epoch) {
    const auto sec=ns/1'000'000'000;
    return {epoch,77,{{42,7,commit},CLOCK_MONOTONIC,serial},false,
        uint32_t(sec>>32),uint32_t(sec),uint32_t(ns%1'000'000'000),uint32_t(period),
        uint32_t(seq>>32),uint32_t(seq),7,ns+1'000'000,ns+1'010'000};
}
bool matches(const ally_afgp_result& r,const PairTicket& ticket) {
    return r.kind==ALLY_AFGP_READY&&r.texture_bytes==ALLY_AFGP_TEXTURE_BYTES&&r.remaining_ns>0&&
        r.generation==ticket.epoch&&r.first_id==ticket.a_id&&r.second_id==ticket.b_id;
}
bool admit_actual(PairGate& gate,const PairTicket& ticket,const ally_afgp_result& result,
        ClockAdmission clock,bool test_verified_npu,uint64_t now) {
    // A TEST adapter only; this deliberately does not implement a production
    // scheduling policy. No actual mock result qualifies the NPU.
    if(clock.kind!=AdmissionKind::Regular) {
        gate.disarm();return false;
    }
    return gate.finish(ticket,matches(result,ticket),test_verified_npu,now);
}
int submit_bounded(Submit submit,const ally_afgp_handle* handle,uint64_t gen,uint64_t id,
        uint64_t deadline,const std::vector<uint8_t>& input) {
    while(now_ns()<deadline) {
        const auto status=submit(handle,gen,id,deadline,input.data(),input.size());
        if(status!=ALLY_AFGP_BUSY) return status;
        std::this_thread::sleep_for(1ms);
    }
    return ALLY_AFGP_EXPIRED;
}
int receive_bounded(Poll poll,const ally_afgp_handle* handle,ally_afgp_result& result,
        std::vector<uint8_t>& textures,uint64_t deadline) {
    while(now_ns()<deadline) {
        const auto status=poll(handle,&result,textures.data(),textures.size());
        if(status!=ALLY_AFGP_BUSY&&status!=ALLY_AFGP_EMPTY) return status;
        std::this_thread::sleep_for(1ms);
    }
    return ALLY_AFGP_EXPIRED;
}

int normal_case(ally_afgp_handle* h,Submit submit,Poll poll) {
    std::vector<uint8_t> pixels(ALLY_AFGP_FRAME_BYTES,0x31),textures(ALLY_AFGP_TEXTURE_BYTES,0x99);
    ally_afgp_result result{};
    PairGate gate;
    HostClockAdmission clock;
    auto d=domain();
    auto base=now_ns()-100'000'000;
    auto a=real(d,10,base+period-2'000'000);
    auto b=real(d,12,base+2*period);
    auto end=now_ns()+2'000'000'000;
    // Without verified hardware, production policy cannot admit even this seed.
    gate.select(d,false);
    CHECK(!gate.observe(a,end));
    CHECK(!gate.observe(b,end));
    // Exercise true branch using SYNTHETIC policy evidence ONLY.
    constexpr bool fixture_verified_npu=true;
    gate.select(d,fixture_verified_npu);
    CHECK(clock.arm(clock_domain(1)));
    CHECK(clock.observe(event(1,9,base,100,1)).kind==AdmissionKind::Seed);
    auto admitted=clock.observe(event(2,a.commit_id,base+period,101,1));
    CHECK(admitted.kind==AdmissionKind::Regular);
    CHECK(!gate.observe(a,end));
    CHECK(submit_bounded(submit,h,1,a.commit_id,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_PRIMED&&result.generation==1&&result.second_id==10);
    auto ticket=gate.observe(b,end);
    CHECK(ticket&&ticket->epoch==1&&ticket->a_id==10&&ticket->b_id==12);
    CHECK(submit_bounded(submit,h,ticket->epoch,b.commit_id,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(matches(result,*ticket));
    // Exact real ABI output is no authority for a bad clock or unqualified NPU.
    auto no_hw=gate;
    CHECK(!admit_actual(no_hw,*ticket,result,admitted,false,now_ns()));
    auto bad_clock=clock;
    auto conflict=event(3,13,base+2*period,102,1);
    conflict.token.clock_id=CLOCK_BOOTTIME;
    auto rejected=bad_clock.observe(conflict);
    CHECK(rejected.kind==AdmissionKind::Rejected);
    auto no_clock=gate;
    CHECK(!admit_actual(no_clock,*ticket,result,rejected,fixture_verified_npu,now_ns()));
    CHECK(!no_clock.take(now_ns(),a,true,0));
    // A matching mock reply is accepted only within this synthetic policy test.
    CHECK(admit_actual(gate,*ticket,result,admitted,fixture_verified_npu,now_ns()));
    auto late=gate;
    CHECK(!late.take(ticket->deadline_ns+1,a,true,0));
    auto historical=gate;
    CHECK(!historical.take(now_ns(),b,true,0));
    CHECK(!gate.take(now_ns(),a,true,1));
    CHECK(gate.take(now_ns(),a,true,0)==ticket);
    CHECK(!gate.take(now_ns(),a,true,0)); // one shot, never real presentation

    // New selected source generation. Real mock id=2 returns STATIC and
    // DOES NOT advance its actual worker anchor, while observed commits do.
    // Thus host 2->3 must reject actual worker 1->3, never guess adjacency.
    d=domain(2);gate.select(d,fixture_verified_npu);
    CHECK(clock.arm(clock_domain(2)));
    base=now_ns()-100'000'000;
    a=real(d,1,base-1'000'000);
    b=real(d,2,base+period-1'000'000);
    auto c=real(d,3,base+2*period-1'000'000);
    end=now_ns()+2'000'000'000;
    CHECK(clock.observe(event(3,1,base,300,2)).kind==AdmissionKind::Seed);
    admitted=clock.observe(event(4,2,base+period,301,2));
    CHECK(admitted.kind==AdmissionKind::Regular);
    CHECK(!gate.observe(a,end));
    CHECK(submit_bounded(submit,h,2,1,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_PRIMED&&result.generation==2);
    auto static_ticket=gate.observe(b,end);
    CHECK(static_ticket&&static_ticket->epoch==2);
    CHECK(submit_bounded(submit,h,2,2,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_STATIC&&result.first_id==1&&result.second_id==2);
    CHECK(!admit_actual(gate,*static_ticket,result,admitted,fixture_verified_npu,now_ns()));
    ticket=gate.observe(c,end);
    CHECK(ticket&&ticket->a_id==2&&ticket->b_id==3);
    CHECK(submit_bounded(submit,h,2,3,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_READY&&result.generation==2&&result.first_id==1&&result.second_id==3);
    CHECK(!matches(result,*ticket));
    CHECK(!admit_actual(gate,*ticket,result,admitted,fixture_verified_npu,now_ns()));
    CHECK(!gate.take(now_ns(),b,true,0));
    return 0;
}

int slow_case(ally_afgp_handle* h,Submit submit,Poll poll) {
    std::vector<uint8_t> pixels(ALLY_AFGP_FRAME_BYTES,0x42),textures(ALLY_AFGP_TEXTURE_BYTES,0x77);
    ally_afgp_result result{};
    PairGate gate;
    HostClockAdmission clock;
    constexpr bool fixture_verified_npu=true;
    auto d=domain();gate.select(d,fixture_verified_npu);
    auto base=now_ns()-100'000'000;
    auto end=now_ns()+2'000'000'000;
    auto a=real(d,10,base+period-1'000'000);
    auto b=real(d,12,base+2*period-1'000'000);
    CHECK(clock.arm(clock_domain(1)));
    CHECK(clock.observe(event(1,9,base,100,1)).kind==AdmissionKind::Seed);
    CHECK(clock.observe(event(2,10,base+period,101,1)).kind==AdmissionKind::Regular);
    CHECK(!gate.observe(a,end));
    CHECK(submit_bounded(submit,h,1,10,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_PRIMED&&result.generation==1);
    auto cancelled=gate.observe(b,end);
    CHECK(cancelled);
    CHECK(submit_bounded(submit,h,1,12,end,pixels)==ALLY_AFGP_OK);
    // Invalidation while old work may be queued or in flight; never presume
    // whether the mock has read it yet. The generation gate covers both.
    d=domain(2);gate.select(d,fixture_verified_npu);
    CHECK(clock.arm(clock_domain(2)));
    base=now_ns()-100'000'000;
    a=real(d,20,base+period-1'000'000);
    b=real(d,21,base+2*period-1'000'000);
    end=now_ns()+2'000'000'000;
    CHECK(clock.observe(event(3,19,base,300,2)).kind==AdmissionKind::Seed);
    auto admitted=clock.observe(event(4,20,base+period,301,2));
    CHECK(admitted.kind==AdmissionKind::Regular);
    CHECK(!gate.observe(a,end));
    CHECK(submit_bounded(submit,h,2,20,end,pixels)==ALLY_AFGP_OK);
    CHECK(receive_bounded(poll,h,result,textures,end)==ALLY_AFGP_OK);
    CHECK(result.kind==ALLY_AFGP_PRIMED&&result.generation==2&&result.first_id==20&&result.second_id==20);
    CHECK(!gate.finish(*cancelled,true,fixture_verified_npu,now_ns()));

    // Existing slow mock sleeps 120 ms before each reply. An 80 ms deadline
    // expires even if the request is queued instead of dispatched; neither
    // outcome may publish the old/generated completion on the C ABI.
    end=now_ns()+80'000'000;
    auto late=gate.observe(b,end);CHECK(late&&late->epoch==2);
    auto submit_status=submit_bounded(submit,h,2,21,end,pixels);
    CHECK(submit_status==ALLY_AFGP_OK);
    const auto stop=now_ns()+250'000'000;
    while(now_ns()<stop) {
        auto status=poll(h,&result,textures.data(),textures.size());
        CHECK(status==ALLY_AFGP_BUSY||status==ALLY_AFGP_EMPTY||status==ALLY_AFGP_EXPIRED);
        std::this_thread::sleep_for(2ms);
    }
    CHECK(now_ns()>late->deadline_ns);
    CHECK(!gate.take(now_ns(),a,true,0));
    return 0;
}
}

extern "C" int run_host_bridge(ally_afgp_handle* normal,ally_afgp_handle* slow,Submit submit,Poll poll) {
    CHECK(normal&&slow&&submit&&poll&&now_ns()>1'000'000'000);
    int status=normal_case(normal,submit,poll);
    if(status)return status;
    status=slow_case(slow,submit,poll);
    if(status)return status;
    std::puts("PASS C++ host-clock / exact async AFGP ABI bridge (synthetic policy only)");
    return 0;
}
