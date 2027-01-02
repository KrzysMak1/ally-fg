#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_authority.hpp"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <vector>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
static bool authority(void*,const DiagnosticSession& s) noexcept {return s.identity==71;}
static uint64_t clock_now(void*) noexcept {return monotonic_ns();}
static void await(NeutralControlBridge& b,ControlPhase expected,uint64_t limit,const char* stage,unsigned pair=0){
    const auto start=monotonic_ns();unsigned steps=0;
    auto phase=b.phase();
    while(monotonic_ns()<limit){
        phase=b.step();++steps;if(phase==expected)return;
        if(phase==ControlPhase::Quarantined||phase==ControlPhase::Retired||phase==ControlPhase::Canceling)break;
        std::this_thread::sleep_for(1ms);
    }
    const auto end=monotonic_ns();
    std::fprintf(stderr,"neutral drop: pair=%u stage=%s expected=%d observed=%d terminal=%u steps=%u elapsed_ms=%.3f remaining_ms=%.3f\n",
                 pair,stage,int(expected),int(phase),unsigned(b.terminal_phase()),steps,
                 double(end-start)/1e6,(double(limit)-double(end))/1e6);
    std::abort();
}
int main(int argc,char** argv){
    assert(argc==3);RifeCaptureEpochTracker tracker;int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto now=monotonic_ns();auto first=tracker.observe(source,1,now-100,now);
    DiagnosticSession session{71,first.generation,first.revocation,first.real.domain,now+10'000'000'000ull};
    DiagnosticAuthority mapper(tracker,session,&authority,&clock_now,nullptr);
    {
        NeutralControlBridge refused(&DiagnosticAuthority::callback,&mapper,&DiagnosticAuthority::drop_callback);
        assert(!refused.start(argv[2],session.generation,session.revocation,ALLY_RIFE_FIXTURE_NORMAL,session.expiry));
        assert(!refused.handle_live());
    }
    NeutralControlBridge bridge(&DiagnosticAuthority::callback,&mapper,&DiagnosticAuthority::drop_callback);
    assert(bridge.start(argv[1],session.generation,session.revocation,ALLY_RIFE_FIXTURE_NORMAL,session.expiry));
    await(bridge,ControlPhase::Idle,session.expiry,"admission");
    std::vector<uint8_t> native_a(64,0x31),native_b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
    uint64_t commit=1,ticket=0,serial=0;
    auto pair=[&](){
        const auto n=monotonic_ns();auto a=tracker.observe(source,++commit,n-100,n);auto b=tracker.observe(source,++commit,n-50,n);
        const auto at=++ticket,bt=++ticket;
        return Full{{{{0,at},a.generation,at+10,a.real,a.revocation,a.observed_serial},
                    {{1,bt},b.generation,bt+10,b.real,b.revocation,b.observed_serial},b.generation,++serial,ra,rb},native_a,native_b};
    };
    unsigned delivered=0;
    auto delivery=[](void* p,const DiagnosticView& view) noexcept {
        assert(view.evidence.hardware_verified==0&&view.flow.size()==ALLY_RIFE_FLOW_BYTES);
        assert(view.pair.key.pair!=2);++*static_cast<unsigned*>(p);return true;
    };
    for(unsigned index=0;index<3;++index){
        auto v=pair();const auto deadline=v.reduced.a.real.ready_ns+250'000'000ull;
        std::thread producer([&]{auto key=mapper.map(v.reduced,deadline);assert(key);assert(bridge.offer(v,*key)==OfferStatus::Accepted);});producer.join();
        await(bridge,ControlPhase::InFlight,deadline,"submitted",index+1); // exact native submission accepted
        if(index==1){
            // No control step can take between this same owner observing
            // accepted native submission and tracker publishing newer B.
            const auto n=monotonic_ns();tracker.observe(source,++commit,n-10,n);
            await(bridge,ControlPhase::Dropped,deadline,"discard-confirm-idle",index+1);
            assert(!bridge.consume(delivery,&delivered)&&delivered==1);
            assert(!bridge.finish(session.expiry)); // not reopened before post-confirm Idle
        }else{
            await(bridge,ControlPhase::ResultReady,deadline,"result-ready",index+1);
            assert(bridge.consume(delivery,&delivered));
        }
        await(bridge,ControlPhase::Idle,deadline,"post-consume-idle",index+1);
    }
    assert(delivered==2&&bridge.finish(session.expiry));
    // Terminal retirement is exact native FINISH/DONE/EOF, not generated output.
    const auto limit=monotonic_ns()+5'000'000'000ull;
    while(bridge.step()!=ControlPhase::Retired&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
    assert(bridge.phase()==ControlPhase::Retired&&bridge.terminal_phase()==ALLY_RIFE_COMPLETE);
    while(!bridge.destroy_retired()&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
    assert(!bridge.handle_live()&&bridge.destroy_status()==ALLY_RIFE_OK);
}
