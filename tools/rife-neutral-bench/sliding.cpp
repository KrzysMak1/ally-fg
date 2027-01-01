#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "../rife-ffi/control/diagnostic_authority.hpp"
#include <cstdio>
#include <vector>
#include <chrono>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
namespace {
constexpr unsigned width=1920,height=1080,pairs=6;
constexpr uint64_t budget=250'000'000ull;
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
bool permission(void*,const DiagnosticSession& s) noexcept {return s.identity==71;}
uint64_t clock_now(void*) noexcept {return monotonic_ns();}
bool live(uint64_t deadline){auto n=monotonic_ns();return n&&n<deadline;}
void poll_pause(){std::this_thread::sleep_for(1ms);}
bool wait(NeutralControlBridge& b,ControlPhase desired,uint64_t limit){
    while(live(limit)){
        const auto p=b.step();
        if(p==desired)return true;
        if(p==ControlPhase::Quarantined||p==ControlPhase::Retired||p==ControlPhase::Canceling)return false;
        poll_pause();
    }return false;
}
struct Expected {uint8_t a,b;};
bool discard(void* p,const DiagnosticView& v) noexcept {
    const auto& e=*static_cast<Expected*>(p);
    return v.evidence.hardware_verified==0&&v.a_native.front()==e.a&&v.a_native.back()==e.a&&
        v.b_native.front()==e.b&&v.b_native.back()==e.b;
}
}
int main(int argc,char** argv){
    if(argc!=2)return 2;
    RifeCaptureEpochTracker tracker;
    int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,width,height,width,height,60,0,1};
    std::vector<uint8_t> a(size_t(width)*height*4,1),b(a.size(),2),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
    auto n=monotonic_ns();const auto seed=tracker.observe(source,1,n-100,n);
    DiagnosticSession session{71,seed.generation,seed.revocation,seed.real.domain,n+10'000'000'000ull};
    DiagnosticAuthority authority(tracker,session,&permission,&clock_now,nullptr);
    NeutralControlBridge bridge(&DiagnosticAuthority::callback,&authority);
    if(!bridge.start(argv[1],session.generation,session.revocation,ALLY_RIFE_FIXTURE_NORMAL,session.expiry))return 1;
    bool ok=wait(bridge,ControlPhase::Idle,session.expiry);
    n=monotonic_ns();auto first=tracker.observe(source,2,n,n);
    RifeReducedStamp anchor{{0,1},first.generation,11,first.real,first.revocation,first.observed_serial};
    for(unsigned i=1;i<=pairs&&ok;++i){
        if(i>1){a.swap(b);std::fill(b.begin(),b.end(),uint8_t(i+1));}
        n=monotonic_ns();auto second=tracker.observe(source,2+i,n,n);
        RifeReducedStamp next{{i%2,i+1},second.generation,11+i,second.real,second.revocation,second.observed_serial};
        Full view{{anchor,next,second.generation,i,ra,rb},a,b};
        const auto expiry=anchor.real.ready_ns+budget;
        const auto start=monotonic_ns();
        OfferStatus offer=OfferStatus::Invalid;
        std::thread producer([&]{
            if(auto key=authority.map(view.reduced,expiry))offer=bridge.offer(view,*key);
        });producer.join();
        uint64_t ready=0,consumed=0;
        Expected expect{uint8_t(i),uint8_t(i+1)};
        if(offer==OfferStatus::Accepted&&wait(bridge,ControlPhase::ResultReady,expiry)){
            ready=monotonic_ns()-start;
            if(bridge.consume(discard,&expect))consumed=monotonic_ns()-start;
        }
        ok=consumed&&live(expiry)&&wait(bridge,ControlPhase::Idle,session.expiry);
        std::printf("pair,%u,%d,%d,%.3f,%.3f,%.3f,%d,%.3f,%d\n",i,ok,int(offer),ready/1e6,consumed/1e6,
            double(start-anchor.real.ready_ns)/1e6,int(bridge.phase()),double(monotonic_ns()-start)/1e6,live(expiry));std::fflush(stdout);
        anchor=next;
    }
    if(ok)ok=bridge.finish(session.expiry);
    if(!ok)bridge.request_cancel();
    const auto deadline=monotonic_ns()+5'000'000'000ull;bool retried=false;
    while(live(deadline)){
        auto p=bridge.step();
        if(p==ControlPhase::Quarantined)break;
        if(p==ControlPhase::CleanupPending&&!retried){retried=true;(void)bridge.retry_cleanup();}
        if(p==ControlPhase::Retired){
            for(unsigned i=0;i<32&&bridge.handle_live();++i){if(bridge.destroy_retired())break;poll_pause();}
            break;
        }
        poll_pause();
    }
    const bool retired=!bridge.handle_live();
    const bool success=ok&&retired&&bridge.terminal_phase()==ALLY_RIFE_COMPLETE&&bridge.destroy_status()==ALLY_RIFE_OK;
    std::printf("terminal,%d,%d,%u,%d\n",success,retired,bridge.terminal_phase(),bridge.destroy_status());
    return success?0:1;
}
