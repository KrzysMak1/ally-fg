#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_lifecycle.hpp"
#include <cassert>
#include <chrono>
#include <vector>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
static thread_local bool producer_thread=false;
struct Authority {
    std::atomic<bool> pause_control{false},entered{false},resume{false};
    std::atomic<DiagnosticLifecycle*> pause_inflight{nullptr};
    static bool current(void* p,const DiagnosticSession& s) noexcept {
        auto& self=*static_cast<Authority*>(p);
        if(!producer_thread){
            auto* lifecycle=self.pause_inflight.load();
            if(lifecycle&&lifecycle->native_work_pending()){
                self.pause_inflight.store(nullptr);self.resume.store(false);self.pause_control.store(true);
            }
        }
        if(!producer_thread&&self.pause_control.load()){
            self.entered.store(true);
            while(!self.resume.load())std::this_thread::sleep_for(1ms);
        }
        return s.identity==71;
    }
    void pause(){entered=false;resume=false;pause_control=true;}
    void release(){pause_control=false;resume=true;}
    // Release first barrier, then pause only after the actual bridge step
    // reports a native InFlight request. No assumed callback count/timing.
    void pause_after_submit(DiagnosticLifecycle& l){pause_inflight=&l;release();}

};
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
template<class Pred>static void await(Pred p){
    const auto limit=monotonic_ns()+5'000'000'000ull;
    while(!p()&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
    assert(p());
}
int main(int argc,char** argv){
    assert(argc==2);RifeCaptureEpochTracker tracker;int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto now=monotonic_ns();auto first=tracker.observe(source,1,now-100,now);
    Authority authority;
    auto session=[&]{return DiagnosticSession{71,first.generation,first.revocation,first.real.domain,monotonic_ns()+10'000'000'000ull};};
    for(unsigned count:{0u,33u}){
        DiagnosticLifecycle invalid(tracker,session(),&Authority::current,&authority,count);
        assert(!invalid.start(argv[1]));assert(invalid.phase()==LifecyclePhase::Rejected);
        assert(invalid.shutdown_after_producer_join());
    }
    std::vector<uint8_t> native_a(64,0x31),native_b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
    uint64_t commit=1,ticket=0,serial=0;
    auto pair=[&](){
        const auto n=monotonic_ns();auto a=tracker.observe(source,++commit,n-100,n);auto b=tracker.observe(source,++commit,n-50,n);
        const auto at=++ticket,bt=++ticket;
        return Full{{{{0,at},a.generation,at+10,a.real,a.revocation,a.observed_serial},
                    {{1,bt},b.generation,bt+10,b.real,b.revocation,b.observed_serial},b.generation,++serial,ra,rb},native_a,native_b};
    };
    auto offer=[&](DiagnosticLifecycle& l,const Full& v,OfferStatus first_status,OfferStatus repeat){
        const auto expiry=v.reduced.a.real.ready_ns+250'000'000ull;
        std::thread producer([&]{producer_thread=true;assert(l.offer(v,expiry)==first_status);assert(l.offer(v,expiry)==repeat);});
        producer.join();
    };
    {
        DiagnosticLifecycle serial_session(tracker,session(),&Authority::current,&authority,3);
        assert(serial_session.start(argv[1]));await([&]{return serial_session.ready_for_pair();});
        for(unsigned i=0;i<3;++i){
            // Hold the neutral control callback only (test barrier); the
            // sole producer's copy remains synchronous and no second pair
            // can enter the outstanding slot. Resume before deadline.
            authority.pause();await([&]{return authority.entered.load();});
            // Same epoch new B during the idle authority callback is valid.
            auto v=pair();offer(serial_session,v,OfferStatus::Accepted,i==2?OfferStatus::Closed:OfferStatus::Busy);
            assert(!serial_session.ready_for_pair()&&serial_session.completed()==i);
            authority.release();
            if(i<2){
                await([&]{return serial_session.completed()==i+1&&serial_session.ready_for_pair();});
                // Reopened session must not relabel or replay consumed B.
                std::thread duplicate([&]{producer_thread=true;assert(serial_session.offer(v,v.reduced.a.real.ready_ns+250'000'000ull)==OfferStatus::Stale);});
                duplicate.join();
            }
        }
        await([&]{return serial_session.phase()==LifecyclePhase::Retired;});
        assert(serial_session.completed()==3&&serial_session.terminal_phase()==ALLY_RIFE_COMPLETE&&serial_session.destroy_status()==ALLY_RIFE_OK);
        assert(!serial_session.ready_for_pair()&&serial_session.shutdown_after_producer_join());
        assert(!serial_session.start(argv[1]));
    }
    {
        DiagnosticLifecycle v2(tracker,session(),&Authority::current,&authority,3,true);
        assert(v2.start(argv[1]));await([&]{return v2.ready_for_pair();});
        for(unsigned i=0;i<3;++i){
            authority.pause();await([&]{return authority.entered.load();});
            auto v=pair();offer(v2,v,OfferStatus::Accepted,i==2?OfferStatus::Closed:OfferStatus::Busy);
            if(i==1){
                // Pause after the actual native InFlight step, before
                // the next control step can take or discard the result.
                authority.pause_after_submit(v2);
                // New barrier requires fresh entered publication, not the
                // old callback's already-set signal.
                await([&]{return authority.pause_inflight.load()==nullptr&&authority.pause_control.load();});
                const auto n=monotonic_ns();tracker.observe(source,++commit,n-10,n);
                authority.release();
            }else authority.release();
            if(i<2)await([&]{return v2.completed()+v2.dropped()==i+1&&v2.ready_for_pair();});
        }
        await([&]{return v2.phase()==LifecyclePhase::Retired;});
        assert(v2.completed()==2&&v2.dropped()==1&&v2.terminal_phase()==ALLY_RIFE_COMPLETE&&v2.destroy_status()==ALLY_RIFE_OK);
        assert(!v2.ready_for_pair()&&v2.shutdown_after_producer_join());
    }
    {
        DiagnosticLifecycle stale(tracker,session(),&Authority::current,&authority,3);
        assert(stale.start(argv[1]));await([&]{return stale.ready_for_pair();});
        auto v=pair();authority.pause();await([&]{return authority.entered.load();});
        offer(stale,v,OfferStatus::Accepted,OfferStatus::Busy);
        // A newer real source while one result is outstanding invalidates
        // that exact pair. Current wire cancel poisons the whole session;
        // no same-session retry, queue, skip or fallback is fabricated.
        const auto n=monotonic_ns();tracker.observe(source,++commit,n-10,n);
        authority.release();await([&]{return stale.phase()==LifecyclePhase::Retired;});
        assert(stale.completed()==0&&!stale.ready_for_pair());
        assert(stale.terminal_phase()==ALLY_RIFE_CANCELED&&stale.destroy_status()==ALLY_RIFE_OK);
        assert(stale.shutdown_after_producer_join());
    }
}
