#include "rife_stage4_adapter.hpp"
#include <cassert>
#include <cstdio>
#include <memory>
#include <vector>
using namespace allyfg::gamescope_integration;
static constexpr Domain domain{17,2,3,4,5,1280,720,true};
static constexpr uint64_t gen=7;
static const auto accept=[](const RifePairIdentity&) noexcept{return true;};
static std::vector<uint8_t> pixels(unsigned seed){
    std::vector<uint8_t> p(RifeStage4Adapter::bgra_bytes);
    for(size_t i=0;i<p.size()/4;++i){p[4*i]=(3*i+seed*11+19)%256;p[4*i+1]=(7*i+seed*13+2)%256;
        p[4*i+2]=(11*i+seed*17+201)%256;p[4*i+3]=(i+seed)%256;}
    return p;
}
static SnapshotSlots::Ticket ready(SnapshotSlots& slots){auto t=slots.reserve();assert(t&&slots.submitted(*t)&&slots.completed(*t,true));return *t;}
static RifeCompletedCapture frame(SnapshotSlots::Ticket t,uint64_t id,uint64_t pts,uint64_t deadline,std::span<const uint8_t> p,
                                  std::optional<RifePairIdentity> pair={}){
    return {t,gen,{domain,id,pts,true,true,false,true},deadline,p,pair};
}
int main(int argc,char** argv){
    auto adapter=std::make_unique<RifeStage4Adapter>();SnapshotSlots slots;
    auto a=pixels(1),b=pixels(2);auto a_copy=a,b_copy=b;
    uint64_t n=RifeStage4Adapter::monotonic_now();assert(n>300000000);uint64_t t0=n-20000000,t1=n-10000000,d=n+10000000000ull;
    auto ta=ready(slots);bool read=false;
    auto wrong=[&](auto) noexcept -> std::optional<RifeCompletedCapture>{read=true;return {};};
    assert(adapter->capture_latest(slots,wrong,accept)==RifeCaptureStatus::Unqualified&&!read);
    assert(slots.reclaim(ta.index));
    assert(adapter->arm({domain,gen,11,12,13}));
    ta=ready(slots);auto ra=frame(ta,10,t0,d,a);
    auto read_a=[&](auto t) noexcept -> std::optional<RifeCompletedCapture>{assert(t==ta&&slots.state(t.index)==SnapshotSlots::State::WorkerBusy);return ra;};
    assert(adapter->capture_latest(slots,read_a,accept)==RifeCaptureStatus::Seed);assert(slots.reclaim(ta.index));
    std::fill(a.begin(),a.end(),0); // reclaimed mapped buffer overwritten
    RifePairIdentity pair{domain,{gen,10,11,t0,t1,t0+(t1-t0)/2,d},1};
    auto tb=ready(slots);auto rb=frame(tb,11,t1,d,b,pair);
    auto read_b=[&](auto t) noexcept -> std::optional<RifeCompletedCapture>{assert(t==tb&&slots.state(t.index)==SnapshotSlots::State::WorkerBusy);return rb;};
    assert(adapter->capture_latest(slots,read_b,accept)==RifeCaptureStatus::Ready);assert(slots.reclaim(tb.index));
    std::fill(b.begin(),b.end(),0);
    bool delivered=false;
    auto deliver=[&](RifeInputView v) noexcept {assert(v.identity==pair&&v.a_capture==ta&&v.b_capture==tb);
        assert(v.a.size()==1179648&&v.b.size()==1179648&&v.sc01_header.size()==84);
        if(argc==2){FILE* out=std::fopen(argv[1],"wb");assert(out);assert(std::fwrite(v.sc01_header.data(),1,84,out)==84);
            assert(std::fwrite(v.a.data(),1,v.a.size(),out)==v.a.size());assert(std::fwrite(v.b.data(),1,v.b.size(),out)==v.b.size());assert(std::fclose(out)==0);}
        delivered=true;return true;};
    auto stale=pair;stale.pair=2;assert(!adapter->consume(stale,accept,deliver)&&!delivered);
    assert(adapter->consume(pair,accept,deliver)&&delivered);delivered=false;
    assert(!adapter->consume(pair,accept,deliver)&&!delivered);
    // New B seeds only on exact provenance; source truncation clears anchor.
    auto tc=ready(slots);auto rc=frame(tc,12,t1+1,d,std::span<const uint8_t>(b_copy).first(3));
    auto read_c=[&](auto) noexcept -> std::optional<RifeCompletedCapture>{return rc;};
    assert(adapter->capture_latest(slots,read_c,accept)==RifeCaptureStatus::Dropped);assert(slots.reclaim(tc.index));
    tc=ready(slots);auto wrong_pair=RifePairIdentity{domain,{gen,11,13,t1,t1+2,t1+1,d},2};
    rc=frame(tc,13,t1+2,d,a_copy,wrong_pair);
    assert(adapter->capture_latest(slots,read_c,accept)==RifeCaptureStatus::Seed);assert(slots.reclaim(tc.index));
    auto td=ready(slots);auto next=RifePairIdentity{domain,{gen,13,14,t1+2,t1+4,t1+3,d},3};
    auto rd=frame(td,14,t1+4,d,b_copy,next);
    auto read_d=[&](auto) noexcept -> std::optional<RifeCompletedCapture>{return rd;};
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Ready);assert(slots.reclaim(td.index));
    auto reject=[](const RifePairIdentity&) noexcept{return false;};
    assert(!adapter->consume(next,reject,deliver));assert(!adapter->consume(next,accept,deliver));
    // A real newer capture with malformed data invalidates an unconsumed pair.
    auto t4=ready(slots);auto p4=RifePairIdentity{domain,{gen,14,15,t1+4,t1+6,t1+5,d},4};
    rd=frame(t4,15,t1+6,d,a_copy,p4);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Ready);assert(slots.reclaim(t4.index));
    auto t5=ready(slots);rd=frame(t5,16,t1+8,d,std::span<const uint8_t>(b_copy).first(7));
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Dropped);assert(slots.reclaim(t5.index));
    assert(!adapter->consume(p4,accept,deliver));
    // Wrong slot serial, stale timestamps, expired input cannot seed.
    auto t6=ready(slots);rd=frame({t6.index,t6.serial+1},17,t1+10,d,a_copy);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Dropped);assert(slots.reclaim(t6.index));
    auto t7=ready(slots);rd=frame(t7,18,t1+10,n-1,a_copy);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Expired);assert(slots.reclaim(t7.index));
    auto t8=ready(slots);rd=frame(t8,19,t1+9,d,a_copy);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Dropped);assert(slots.reclaim(t8.index));
    auto t9=ready(slots);rd=frame(t9,20,t1+12,d,a_copy);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Seed);assert(slots.reclaim(t9.index));
    auto t10=ready(slots);auto p5=RifePairIdentity{domain,{gen,20,21,t1+12,t1+14,t1+13,d},5};
    rd=frame(t10,21,t1+14,d,b_copy,p5);
    assert(adapter->capture_latest(slots,read_d,accept)==RifeCaptureStatus::Ready);assert(slots.reclaim(t10.index));
    unsigned partial=0;auto fail_copy=[&](RifeInputView v) noexcept {assert(v.identity==p5);++partial;return false;};
    assert(!adapter->consume(p5,accept,fail_copy)&&partial==1);assert(!adapter->consume(p5,accept,fail_copy)&&partial==1);
    // Revocation during read prevents borrowing/retaining mapped bytes.
    auto te=ready(slots);auto read_e=[&](auto t) noexcept -> std::optional<RifeCompletedCapture>{adapter->disarm();return frame(t,22,t1+16,d,a_copy);};
    assert(adapter->capture_latest(slots,read_e,accept)==RifeCaptureStatus::Unqualified);assert(slots.reclaim(te.index));
    assert(!adapter->arm({domain,gen,11,12,13}));
}
