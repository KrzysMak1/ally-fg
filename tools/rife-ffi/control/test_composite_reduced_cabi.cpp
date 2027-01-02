// Actual synchronous C++ lease -> scoped Rust ABI -> neutral RS/RA/SA diagnostic.
#include "composite_reduced_cabi.hpp"
#include <cassert>
#include <memory>
#include <vector>
#include <thread>
using namespace allyfg::rife_reduced_diagnostic;
using namespace allyfg::gamescope_integration;
struct FixtureContext {
    Session session{};CompositeLeaseToken token{};std::atomic<bool> live{true};
    void* bridge=nullptr;ally_reduced_exchange_v1 exchange=nullptr;uint32_t mode=0;
    std::atomic<unsigned> calls{0};
};
static bool current(void* p,Session s,const CompositeLeaseToken& t)noexcept {
    auto& x=*static_cast<FixtureContext*>(p);return x.live.load()&&s==x.session&&t==x.token;
}
static uint64_t clock_now(void*)noexcept{return composite_lease_now();}
static std::optional<ReducedAck> sink(void* p,ReducedOffer offer)noexcept {
    auto& x=*static_cast<FixtureContext*>(p);
    if(x.mode==0||x.mode==4||x.mode==5||x.mode==8||x.mode==9){
        if(x.mode==8){
            // A foreign calling thread cannot spend the original owner scope.
            std::thread foreign([&]{assert(!call_reduced_cabi(x.bridge,x.exchange,offer,x.session,current,p));});foreign.join();
        }
        auto ack=call_reduced_cabi(x.bridge,x.exchange,offer,x.session,current,p);
        if(x.mode==5&&ack){ // exact same call-context is one-shot
            auto duplicate=call_reduced_cabi(x.bridge,x.exchange,offer,x.session,current,p);
            assert(!duplicate);
        }
        if(x.mode==9&&ack)x.live=false; // post-ABI tentative claim refusal
        return ack;
    }
    auto wire=encode_reduced_identity(offer.identity);
    // Explicit test-only fault injection; current is still the exact owner
    // predicate, except wrong-hash input is independently rechecked by Rust.
    if(x.mode==1)wire.version++;
    if(x.mode==2)wire.sha_a[0]^=1;
    if(x.mode==7)wire.key.generation++;
    struct Check{FixtureContext* x;ally_reduced_identity_v1 expected;};
    Check check{&x,wire};
    auto verify=[](void* opaque,const ally_reduced_identity_v1* got) noexcept -> int32_t {
        auto& c=*static_cast<Check*>(opaque);
        if(c.x->mode==3&&c.x->calls.fetch_add(1)>=1)c.x->live=false;
        return got&&equal_reduced_identity(*got,c.expected)&&current(c.x,c.x->session,c.x->token)?1:0;
    };
    ally_reduced_ack_v1 output{};std::memset(&output,0x5a,sizeof(output));
    const ally_reduced_identity_v1* input=&wire;
    alignas(ally_reduced_identity_v1) std::array<uint8_t,sizeof(wire)+1> unaligned{};
    if(x.mode==10){output.identity=wire;input=&output.identity;}
    if(x.mode==11){std::memcpy(unaligned.data()+1,&wire,sizeof(wire));input=reinterpret_cast<const ally_reduced_identity_v1*>(unaligned.data()+1);}
    auto before=output;
    auto n=offer.a.size()-(x.mode==6?1:0);
    ally_reduced_current_v1 callback=x.mode==12?nullptr:+verify;
    auto rc=x.exchange(x.bridge,input,sizeof(wire),offer.a.data(),n,offer.b.data(),offer.b.size(),
        callback,&check,&output,sizeof(output));
    assert(rc!=0&&std::memcmp(&before,&output,sizeof(output))==0);
    if(x.mode==13||x.mode==14)assert(rc==-4); // trapped Rust panic, no C unwind
    return {};
}
extern "C" int32_t ally_reduced_cabi_fixture_v1(void* bridge,ally_reduced_exchange_v1 exchange,
    uint64_t generation,uint64_t expiry,uint32_t mode) noexcept {
    if(!bridge||!exchange||!generation||!expiry||mode>14)return -1;
    auto lease=std::make_unique<CompositeGpuPairLease>();
    FixtureContext ctx;ctx.session={generation,expiry};ctx.bridge=bridge;ctx.exchange=exchange;ctx.mode=mode;
    CompositeReducedHandoff handoff(ctx.session,current,clock_now,&ctx);
    std::vector<uint8_t> av(rife_capture_bytes),bv(rife_capture_bytes);
    const uint64_t t=composite_lease_now();if(t<5000000)return -2;
    CompositeGpuCopyStamp a{42,641,361,60000,3,7,t-5000000,11,1},b=a;
    b.commit=8;b.ready_ns=t-1000000;
    CompositeLeaseSlot sa{0,7,20,a},sb{1,8,21,b};
    if(!lease->stage(sa,sb,b,t,av,bv))return -3;
    lease->observe(b,composite_lease_now());auto token=lease->offered_token();if(!token)return -4;ctx.token=*token;
    const bool accepted=handoff.consume(*lease,*token,sink,&ctx);
    auto done=lease->reclaim(b,composite_lease_now());
    const bool expected=mode==0||mode==5||mode==8;
    return done&&done->accepted==expected&&accepted==expected?(accepted?1:0):-5;
}
