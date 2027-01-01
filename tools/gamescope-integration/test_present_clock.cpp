#include "present_clock.hpp"
#include <cassert>
#include <limits>
using namespace allyfg::gamescope_integration;
static constexpr uint64_t base=10'000'000'000ull, period=16'666'667;
static HostClockDomain domain(uint64_t epoch=1){return {epoch,77,42,7,CLOCK_MONOTONIC,true,100'000,50'000'000};}
static HostFeedback event(uint64_t serial,uint64_t commit,uint64_t ns,uint64_t seq,uint64_t epoch=1){
    const auto sec=ns/1'000'000'000;
    return {epoch,77,{{42,7,commit},CLOCK_MONOTONIC,serial},false,
        uint32_t(sec>>32),uint32_t(sec),uint32_t(ns%1'000'000'000),uint32_t(period),
        uint32_t(seq>>32),uint32_t(seq),7,ns+1'000'000,ns+1'010'000};
}
int main(){
    HostClockAdmission a;
    auto d=domain();d.same_clock_domain_verified=false;assert(!a.arm(d));
    d=domain();d.clock_id=CLOCK_REALTIME;assert(!a.arm(d));
    assert(a.arm(domain()));
    auto x=event(1,10,base,100);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(2,11,base+period,101);auto result=a.observe(x);
    assert(result.kind==AdmissionKind::Regular&&result.lower_ns==base+period-100'000&&result.upper_ns==base+period+100'000);
    // Duplicate/out-of-order callbacks cannot move time/sequence back or admit a pair.
    assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(3,12,base+2*period,102);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(4,13,base+3*period,103);x.discarded=true;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(5,14,base+4*period,104);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(6,15,base+5*period,105);x.refresh_ns=0;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(7,16,base+6*period,106);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(8,17,base+8*period,108);assert(a.observe(x).kind==AdmissionKind::Rejected); // missed refresh
    x=event(9,18,base+9*period,109);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(10,19,base+10*period+2'000'000,110);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(11,20,base+11*period,111);x.received_before_ns=x.received_after_ns=base;assert(a.observe(x).kind==AdmissionKind::Rejected); // future/clock mismatch
    x=event(12,21,base+12*period,112);x.received_before_ns+=60'000'000;x.received_after_ns+=60'000'000;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(13,22,base+13*period,113);x.received_after_ns+=2'000'000;assert(a.observe(x).kind==AdmissionKind::Rejected); // overwide receive bracket
    x=event(14,23,base+14*period,114);x.nsec=1'000'000'000;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(15,24,base+15*period,115);x.sec_hi=UINT32_MAX;x.sec_lo=UINT32_MAX;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(16,25,base+16*period,116);x.seq_hi=x.seq_lo=0;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(17,26,base+17*period,117);x.connector=78;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(18,27,base+18*period,118);x.flags=0;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(19,28,base+19*period,119);x.token.clock_id=CLOCK_BOOTTIME;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(20,29,base+20*period,120);assert(a.observe(x).kind==AdmissionKind::Rejected); // rearm required after clock conflict
    assert(a.arm(domain(2)));assert(!a.arm(domain(1))); // failed rearm disarms
    x=event(21,30,base+21*period,121,2);assert(a.observe(x).kind==AdmissionKind::Rejected);
    assert(a.arm(domain(3)));
    x=event(22,31,base+22*period,122,2);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(23,32,base+23*period,123,3);assert(a.observe(x).kind==AdmissionKind::Seed);
    x=event(24,33,base+24*period,124,3);assert(a.observe(x).kind==AdmissionKind::Regular);
    // Regressing timestamp preserves last valid high-water across later samples.
    x=event(25,34,base+23*period,125,3);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(26,35,base+23*period+1000,126,3);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(27,36,base+25*period,127,3);assert(a.observe(x).kind==AdmissionKind::Seed);
    // A newer repeated commit consumes its token; an older callback cannot reenter.
    x=event(29,36,base+26*period,128,3);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(28,37,base+27*period,129,3);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(30,38,base+28*period,130,3);x.refresh_ns=0;assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(31,39,base+27*period+1000,131,3);assert(a.observe(x).kind==AdmissionKind::Rejected);
    x=event(32,40,base+29*period,132,3);assert(a.observe(x).kind==AdmissionKind::Seed);
    // Clock-ID conflict from a duplicate or older callback is still a
    // connection contract failure, even though its token is stale.
    HostClockAdmission conflict;
    assert(conflict.arm(domain()));
    x=event(1,1,base,100);assert(conflict.observe(x).kind==AdmissionKind::Seed);
    x.token.clock_id=CLOCK_BOOTTIME;assert(conflict.observe(x).kind==AdmissionKind::Rejected);
    x=event(2,2,base+period,101);assert(conflict.observe(x).kind==AdmissionKind::Rejected);
    assert(conflict.arm(domain(2)));
    x=event(3,3,base+2*period,102,2);assert(conflict.observe(x).kind==AdmissionKind::Seed);
    x=event(4,4,base+3*period,103,2);assert(conflict.observe(x).kind==AdmissionKind::Regular);
    x=event(3,3,base+2*period,102,2);x.token.clock_id=CLOCK_BOOTTIME;
    assert(conflict.observe(x).kind==AdmissionKind::Rejected);
    x=event(5,5,base+4*period,104,2);assert(conflict.observe(x).kind==AdmissionKind::Rejected);
    assert(conflict.arm(domain(3)));
    x=event(6,6,base+5*period,105,3);x.token.clock_id=CLOCK_BOOTTIME;
    assert(conflict.observe(x).kind==AdmissionKind::Rejected);
    assert(conflict.arm(domain(4)));
    x=event(6,6,base+5*period,105,4);assert(conflict.observe(x).kind==AdmissionKind::Rejected); // fresh conflict token consumed
    x=event(7,7,base+6*period,106,4);assert(conflict.observe(x).kind==AdmissionKind::Seed);
    // Sequential callback brackets cannot overlap even when both individual
    // callbacks are timely and their reported timestamps are regular.
    HostClockAdmission brackets;
    assert(brackets.arm(domain()));
    x=event(1,1,base,100);x.received_before_ns=base+period+1'000'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(brackets.observe(x).kind==AdmissionKind::Seed);
    x=event(2,2,base+period,101);x.received_before_ns=base+period+1'050'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(brackets.observe(x).kind==AdmissionKind::Rejected);
    x=event(3,3,base+2*period,102);assert(brackets.observe(x).kind==AdmissionKind::Seed);
    HostClockAdmission touching;
    assert(touching.arm(domain()));
    x=event(1,1,base,100);x.received_before_ns=base+period+1'000'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(touching.observe(x).kind==AdmissionKind::Seed);
    x=event(2,2,base+period,101);x.received_before_ns=base+period+1'100'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(touching.observe(x).kind==AdmissionKind::Regular); // touching brackets are allowed
    HostClockAdmission discarded_bracket;
    assert(discarded_bracket.arm(domain()));
    x=event(1,1,base,100);assert(discarded_bracket.observe(x).kind==AdmissionKind::Seed);
    x=event(2,2,base+period,101);x.discarded=true;x.received_before_ns=base+2*period+1'000'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(discarded_bracket.observe(x).kind==AdmissionKind::Rejected);
    x=event(3,3,base+2*period,102);x.received_before_ns=base+2*period+1'050'000;
    x.received_after_ns=x.received_before_ns+100'000;
    assert(discarded_bracket.observe(x).kind==AdmissionKind::Rejected);
    x=event(4,4,base+3*period,103);assert(discarded_bracket.observe(x).kind==AdmissionKind::Seed);
    // Checked conversion boundary and epoch exhaustion.
    assert(a.arm(domain(std::numeric_limits<uint64_t>::max())));
    x=event(33,41,UINT64_MAX-500,133,UINT64_MAX);x.received_before_ns=x.received_after_ns=UINT64_MAX;
    assert(a.observe(x).kind==AdmissionKind::Rejected);
    assert(!a.arm(domain(4)));
    // Real 64-bit sec/sequence split assembly, including low-word rollover.
    HostClockAdmission wide;
    auto bad=domain();bad.timestamp_uncertainty_ns=250'001;assert(!wide.arm(bad));
    bad=domain();bad.max_age_ns=0;assert(!wide.arm(bad));
    assert(wide.arm(domain()));
    constexpr uint64_t far=(1ull<<32)*1'000'000'000ull;
    x=event(1,1,far,UINT32_MAX);assert(x.sec_hi==1&&wide.observe(x).kind==AdmissionKind::Seed);
    x=event(2,2,far+period,1ull<<32);assert(x.seq_hi==1&&wide.observe(x).kind==AdmissionKind::Regular);
    x=event(3,3,far+2*period,(1ull<<32)+1);x.refresh_ns+=1000;assert(wide.observe(x).kind==AdmissionKind::Rejected);
    x=event(4,4,far+3*period,(1ull<<32)+2);assert(wide.observe(x).kind==AdmissionKind::Seed);
    wide.disarm();assert(wide.arm(domain(2)));
    x=event(5,5,far+4*period,UINT64_MAX,2);assert(wide.observe(x).kind==AdmissionKind::Seed);
    x=event(6,6,far+5*period,1,2);assert(wide.observe(x).kind==AdmissionKind::Rejected); // no sequence wrap
}
