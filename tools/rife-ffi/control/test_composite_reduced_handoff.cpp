#include "composite_reduced_handoff.hpp"
#include <cassert>
#include <latch>
#include <thread>
#include <memory>
#include <vector>
#include <cstdio>
using namespace allyfg::rife_reduced_diagnostic;
using namespace allyfg::gamescope_integration;
struct Context {
    Session session{};
    CompositeLeaseToken current{};
    std::atomic<bool> live=true;
    std::atomic<uint64_t> now=0;
};
static bool current(void* c,Session s,const CompositeLeaseToken& t)noexcept{
    auto& x=*static_cast<Context*>(c);return x.live&&x.session==s&&x.current==t;
}
static uint64_t clock_now(void* c)noexcept{return static_cast<Context*>(c)->now.load();}
static ReducedHash hash_hex(const char* hex){
    ReducedHash out{};
    auto nibble=[](char c){return unsigned(c>='a'?c-'a'+10:c-'0');};
    for(size_t i=0;i<32;++i)out[i]=uint8_t(nibble(hex[2*i])*16+nibble(hex[2*i+1]));
    return out;
}
struct SinkState {
    Context* ctx=nullptr;
    unsigned calls=0;
    int mode=0;
    std::latch* entered=nullptr;std::latch* leave=nullptr;
    CompositeReducedHandoff* adapter=nullptr;CompositeGpuPairLease* lease=nullptr;
};
static std::optional<ReducedAck> sink(void* p,ReducedOffer offer) noexcept {
    auto& x=*static_cast<SinkState*>(p);++x.calls;
    const auto& id=offer.identity;const auto& t=x.ctx->current;
    assert(id.lease==t&&id.key.generation==x.ctx->session.generation&&id.key.generation!=t.generation);
    assert(id.key.pair==t.serial&&id.key.first==t.a.stamp.commit&&id.key.second==t.b.stamp.commit&&
           id.key.width==t.b.stamp.width&&id.key.height==t.b.stamp.height&&id.key.a_pts==t.a.stamp.ready_ns&&
           id.key.b_pts==t.b.stamp.ready_ns&&id.key.deadline==t.deadline);
    assert(offer.a.size()==rife_capture_bytes&&offer.b.size()==rife_capture_bytes);
    const auto expected_a=hash_hex("a76c77fe203db862b48214c88fbdc1d5560655ccba2f7a2c7166baf6f846e856");
    const auto expected_b=hash_hex("5ef78644d49ece2916a59f3aee5d3466f08a933fff7f77fb3ff2c3c254ca2cca");
    assert(id.sha_a==expected_a&&id.sha_b==expected_b);
    if(x.mode==1){auto forged=id;forged.sha_b[0]^=1;return ReducedAck{forged,true};}
    if(x.mode==2){x.ctx->live=false;return ReducedAck{id,true};}
    if(x.mode==3){x.ctx->now=t.deadline;return ReducedAck{id,true};}
    if(x.mode==4){x.entered->count_down();x.leave->wait();return ReducedAck{id,true};}
    if(x.mode==5){assert(!x.adapter->consume(*x.lease,t,sink,&x));return ReducedAck{id,true};}
    if(x.mode==6)return ReducedAck{id,false};
    if(x.mode==7){auto forged=id;forged.key.generation++;return ReducedAck{forged,true};}
    return ReducedAck{id,true};
}
int main(){
    auto lease=std::make_unique<CompositeGpuPairLease>();
    const uint64_t now=1000000000;
    Context ctx;ctx.session={57,now+1000000000};ctx.now=now+3;
    CompositeGpuCopyStamp a{42,4,2,60000,3,7,now-30,11,1},b=a,c=a;
    b.commit=8;b.ready_ns=now-20;c.commit=9;c.ready_ns=now-10;
    CompositeLeaseSlot sa{0,7,20,a},sb{1,8,21,b};
    std::vector<uint8_t> av(rife_capture_bytes),bv(rife_capture_bytes);
    for(size_t i=0;i<bv.size();i+=4){bv[i+2]=0x80;bv[i+3]=0x3f;}
    CompositeReducedHandoff control(ctx.session,current,clock_now,&ctx);
    SinkState state{&ctx};state.adapter=&control;state.lease=lease.get();
    auto offer=[&]{
        ctx.live=true;ctx.now=now+3;
        assert(lease->stage(sa,sb,b,now,av,bv));lease->observe(b,now+1);
        auto token=lease->offered_token();assert(token);ctx.current=*token;return *token;};
    auto token=offer();
    assert(control.consume(*lease,token,sink,&state));assert(state.calls==1);
    auto result=lease->reclaim(b,now+4);assert(result&&result->accepted);
    assert(!control.consume(*lease,token,sink,&state)&&state.calls==1);
    for(int mode:{1,2,3,5,6,7}){
        token=offer();state.mode=mode;const bool ok=control.consume(*lease,token,sink,&state);
        assert(ok==(mode==5));result=lease->reclaim(b,ctx.now);
        assert(result&&result->accepted==(mode==5));
    }
    // Wrong external current never calls the sink, regardless of offered bytes.
    token=offer();ctx.live=false;auto calls=state.calls;
    assert(!control.consume(*lease,token,sink,&state)&&state.calls==calls);lease->revoke();
    result=lease->reclaim({},now+4);assert(result&&!result->accepted);
    // Session and lease generation independent, no rewritten deadline.
    token=offer();assert(!key_for({ctx.session.generation,token.deadline-1},token,now+3));
    auto forged=token;forged.deadline++;
    assert(!key_for(ctx.session,forged,now+3));
    forged=token;forged.a.sequence=forged.b.sequence;assert(!key_for(ctx.session,forged,now+3));
    std::latch entered(1),leave(1);state.mode=4;state.entered=&entered;state.leave=&leave;
    std::atomic<bool> accepted=true;
    std::thread worker([&]{accepted=control.consume(*lease,token,sink,&state);});
    entered.wait();control.revoke();lease->revoke();assert(!lease->reclaim(c,now+4));
    leave.count_down();worker.join();assert(!accepted);
    result=lease->reclaim(c,now+4);assert(result&&!result->accepted);
    token=offer();assert(!control.consume(*lease,token,sink,&state));lease->revoke();assert(lease->reclaim({},now+4));
    std::puts("PASS exact reduced-only mapping and hashes, synchronous acknowledgment/current/expiry, stale/reentrant/revoke refusal");
}
