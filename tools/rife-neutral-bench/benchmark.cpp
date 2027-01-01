#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "../rife-ffi/control/diagnostic_lifecycle.hpp"
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <vector>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
namespace {
constexpr unsigned width=1920,height=1080,samples=16;
constexpr uint64_t budget=250'000'000ull;
constexpr uint64_t session_budget=10'000'000'000ull;
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
bool permission(void*,const DiagnosticSession& s) noexcept {return s.identity==71;}
uint64_t clock_now(void*) noexcept {return monotonic_ns();}
bool live(uint64_t deadline){const auto n=monotonic_ns();return n&&n<deadline;}
void pause(){std::this_thread::sleep_for(1ms);}
struct Fixture {
    int surface=0,connector=0;
    RifeCaptureEpochTracker tracker;
    RifeObservedKey source{42,11,1,&surface,&connector,1,width,height,width,height,60,0,1};
    std::vector<uint8_t> a,b,ra,rb;
    DiagnosticSession session{};
    Full full{};
    uint64_t start=0,expiry=0;
    Fixture():a(size_t(width)*height*4,0x31),b(a.size(),0x72),
        ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES){
        const auto n=monotonic_ns();
        const auto seed=tracker.observe(source,1,n-100,n);
        session={71,seed.generation,seed.revocation,seed.real.domain,n+session_budget};
    }
    void capture(){
        start=monotonic_ns();auto first=tracker.observe(source,2,start,start);
        auto n=monotonic_ns();
        for(unsigned i=0;i<16&&n>=start&&n-start<2;++i)n=monotonic_ns();
        auto second=tracker.observe(source,3,n,n);
        expiry=start+budget;
        full={{{{0,1},first.generation,11,first.real,first.revocation,first.observed_serial},
               {{1,2},second.generation,12,second.real,second.revocation,second.observed_serial},
               second.generation,1,ra,rb},a,b};
    }
};
struct Observation {
    uint64_t admission=0,offer=0,ready=0,consume=0,completed=0,terminal=0;
    bool success=false,retired=false;
};
bool discard(void*,const DiagnosticView& v) noexcept {return v.evidence.hardware_verified==0;}
Observation stage10(const char* lib){
    Fixture f;DiagnosticAuthority authority(f.tracker,f.session,&permission,&clock_now,nullptr);
    NeutralControlBridge bridge(&DiagnosticAuthority::callback,&authority);
    Observation o;
    const auto admission_start=monotonic_ns();
    if(!bridge.start(lib,f.session.generation,f.session.revocation,ALLY_RIFE_FIXTURE_NORMAL,f.session.expiry))return o;
    while(live(f.session.expiry)){
        auto p=bridge.step();
        if(p==ControlPhase::Idle){o.admission=monotonic_ns()-admission_start;break;}
        if(p==ControlPhase::Quarantined||p==ControlPhase::Retired)break;
        pause();
    }
    if(o.admission){
        // Already allocated all caller spans; separately measure map+offer.
        f.capture();OfferStatus offered=OfferStatus::Invalid;
        std::thread producer([&]{
            const auto t=monotonic_ns();const auto key=authority.map(f.full.reduced,f.expiry);
            if(key)offered=bridge.offer(f.full,*key);
            o.offer=monotonic_ns()-t;
        });producer.join();
        if(offered==OfferStatus::Accepted){
            while(live(f.expiry)){
                auto p=bridge.step();
                if(p==ControlPhase::ResultReady){
                    auto n=monotonic_ns();o.ready=n-f.start;
                    if(bridge.consume(&discard,nullptr)){
                        auto end=monotonic_ns();o.consume=end-n;o.completed=end-f.start;
                        if(end<f.expiry&&bridge.step()==ControlPhase::Idle&&bridge.finish(f.session.expiry))
                            o.success=true;
                    }
                    break;
                }
                if(p==ControlPhase::Canceling||p==ControlPhase::Quarantined||p==ControlPhase::Retired)break;
                pause();
            }
        }
    }
    if(!o.success)bridge.request_cancel();
    const auto cleanup_deadline=monotonic_ns()+5'000'000'000ull;
    bool retried=false;
    while(live(cleanup_deadline)){
        auto p=bridge.step();
        if(p==ControlPhase::Quarantined)break;
        if(p==ControlPhase::CleanupPending&&!retried){retried=true;(void)bridge.retry_cleanup();}
        if(p==ControlPhase::Retired){
            for(unsigned i=0;i<32&&bridge.handle_live();++i){if(bridge.destroy_retired())break;pause();}
            o.retired=!bridge.handle_live();
            o.success=o.success&&o.retired&&bridge.terminal_phase()==ALLY_RIFE_COMPLETE&&bridge.destroy_status()==ALLY_RIFE_OK;
            if(f.start)o.terminal=monotonic_ns()-f.start;
            break;
        }
        pause();
    }
    o.success=o.success&&o.retired;
    return o;
}
Observation stage12(const char* lib){
    Fixture f;DiagnosticLifecycle owner(f.tracker,f.session,&permission,nullptr);
    Observation o;const auto admission_start=monotonic_ns();
    if(!owner.start(lib))return o;
    while(live(f.session.expiry)){
        const auto p=owner.phase();
        if(p==LifecyclePhase::Running){o.admission=monotonic_ns()-admission_start;break;}
        if(p==LifecyclePhase::Rejected||p==LifecyclePhase::Quarantined||p==LifecyclePhase::Retired)break;
        pause();
    }
    if(o.admission){
        f.capture();OfferStatus offered=OfferStatus::Invalid;
        std::thread producer([&]{
            const auto t=monotonic_ns();offered=owner.offer(f.full,f.expiry);o.offer=monotonic_ns()-t;
        });producer.join();
        if(offered==OfferStatus::Accepted){
            // Observation is a 1ms polling upper bound, not exact consume time.
            while(live(f.expiry)){
                if(owner.completed()==1){o.completed=monotonic_ns()-f.start;break;}
                const auto p=owner.phase();
                if(p==LifecyclePhase::Rejected||p==LifecyclePhase::Quarantined||p==LifecyclePhase::Retired)break;
                pause();
            }
        }
    }
    if(!o.completed)owner.request_cancel();
    const auto cleanup_deadline=monotonic_ns()+5'000'000'000ull;
    while(live(cleanup_deadline)){
        auto p=owner.phase();
        if(p==LifecyclePhase::Quarantined||p==LifecyclePhase::Rejected||p==LifecyclePhase::Retired)break;
        pause();
    }
    o.retired=owner.shutdown_after_producer_join()&&owner.phase()==LifecyclePhase::Retired;
    if(f.start)o.terminal=monotonic_ns()-f.start;
    o.success=o.completed&&o.completed<budget&&o.retired&&owner.completed()==1&&
        owner.terminal_phase()==ALLY_RIFE_COMPLETE&&owner.destroy_status()==ALLY_RIFE_OK;
    return o;
}
void summary(const char* path,const char* metric,std::vector<uint64_t> data){
    if(data.empty())return;
    std::sort(data.begin(),data.end());
    const size_t n=data.size();const double median=n%2?double(data[n/2]):(double(data[n/2-1])+double(data[n/2]))/2;
    std::printf("summary,%s,%s,%zu,%.3f,%.3f,%.3f\n",path,metric,n,data[0]/1e6,median/1e6,data[(n*95+99)/100-1]/1e6);
}
}
int main(int argc,char** argv){
    if(argc!=2){std::fprintf(stderr,"usage: benchmark /trusted/neutral-test/libally_rife_ffi.so\n");return 2;}
    bool all=true;
    std::puts("sample,path,index,success,retired,admission_ms,offer_ms,ready_ms,consume_ms,completed_ms,terminal_ms");
    for(bool lifecycle:{false,true}){
        const char* path=lifecycle?"stage12":"stage10";
        std::vector<uint64_t> admission,offer,ready,consume,completed,terminal;
        unsigned successes=0;
        for(unsigned i=0;i<samples;++i){
            const auto o=lifecycle?stage12(argv[1]):stage10(argv[1]);
            std::printf("sample,%s,%u,%d,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f\n",path,i+1,o.success,o.retired,
                o.admission/1e6,o.offer/1e6,o.ready/1e6,o.consume/1e6,o.completed/1e6,o.terminal/1e6);
            std::fflush(stdout);
            if(!o.success){all=false;if(!o.retired)return 1;continue;}
            ++successes;
            admission.push_back(o.admission);offer.push_back(o.offer);completed.push_back(o.completed);terminal.push_back(o.terminal);
            if(!lifecycle){ready.push_back(o.ready);consume.push_back(o.consume);}
        }
        std::printf("count,%s,%u,%u\n",path,successes,samples);
        summary(path,"admission",admission);summary(path,"offer",offer);summary(path,"ready",ready);
        summary(path,"consume",consume);summary(path,"completed",completed);summary(path,"terminal",terminal);
    }
    return all?0:1;
}
