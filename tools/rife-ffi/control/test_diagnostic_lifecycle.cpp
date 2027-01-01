#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_lifecycle.hpp"
#include <cassert>
#include <chrono>
#include <vector>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
static thread_local bool capture_producer=false;
struct Authority {
    std::atomic<bool> allowed{true},pause{false},entered{false},resume{false};
    static bool current(void* p,const DiagnosticSession& s) noexcept {
        auto& self=*static_cast<Authority*>(p);
        if(capture_producer&&self.pause.load()){
            self.entered.store(true);
            while(!self.resume.load())std::this_thread::sleep_for(1ms);
        }
        return s.identity==71&&self.allowed.load();
    }
};
static int deny_thread(pthread_t*,const pthread_attr_t*,void*(*)(void*),void*) noexcept {return EAGAIN;}
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
static bool wait(DiagnosticLifecycle& l,LifecyclePhase phase,uint64_t limit){
    while(monotonic_ns()<limit){
        auto p=l.phase();if(p==phase)return true;
        if(p==LifecyclePhase::Rejected||p==LifecyclePhase::Quarantined||p==LifecyclePhase::Retired)return false;
        std::this_thread::sleep_for(2ms);
    }return false;
}
int main(int argc,char** argv){
    assert(argc==3);
    RifeCaptureEpochTracker tracker;int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto now=monotonic_ns();auto first=tracker.observe(source,1,now-100,now);
    Authority authority;
    auto session=[&]{return DiagnosticSession{71,first.generation,first.revocation,first.real.domain,monotonic_ns()+10'000'000'000ull};};
    {
        DiagnosticLifecycle denied(tracker,session(),&Authority::current,&authority);
        assert(!denied.start(argv[1],&deny_thread));assert(denied.phase()==LifecyclePhase::Rejected);
        assert(denied.shutdown_after_producer_join());
    }
    {
        DiagnosticLifecycle wrong(tracker,session(),&Authority::current,&authority);
        assert(wrong.start(argv[2]));assert(wait(wrong,LifecyclePhase::Rejected,monotonic_ns()+5'000'000'000ull));
        assert(wrong.shutdown_after_producer_join());
    }
    {
        DiagnosticLifecycle startup(tracker,session(),&Authority::current,&authority);
        assert(startup.start(argv[1]));startup.request_cancel();
        Full empty{};assert(startup.offer(empty,monotonic_ns()+1000)==OfferStatus::Closed);
        assert(startup.shutdown_after_producer_join()&&startup.completed()==0);
        assert(startup.phase()==LifecyclePhase::Rejected||startup.phase()==LifecyclePhase::Retired);
    }
    {
        DiagnosticLifecycle idle(tracker,session(),&Authority::current,&authority);
        assert(idle.start(argv[1]));assert(wait(idle,LifecyclePhase::Running,monotonic_ns()+5'000'000'000ull));
        authority.allowed=false; // idle loss must cancel without any offered pair
        assert(wait(idle,LifecyclePhase::Retired,monotonic_ns()+10'000'000'000ull));
        assert(idle.completed()==0);assert(idle.shutdown_after_producer_join());
        assert(idle.terminal_phase()==ALLY_RIFE_CANCELED&&idle.destroy_status()==ALLY_RIFE_OK);authority.allowed=true;
    }
    {
        DiagnosticLifecycle l(tracker,session(),&Authority::current,&authority);
        assert(l.start(argv[1]));assert(wait(l,LifecyclePhase::Running,monotonic_ns()+5'000'000'000ull));
        auto n=monotonic_ns();auto a=tracker.observe(source,2,n-100,n);auto b=tracker.observe(source,3,n-50,n);
        std::vector<uint8_t> native_a(64,0x31),native_b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
        Full pair{{{{0,1},a.generation,11,a.real,a.revocation,a.observed_serial},
                    {{1,2},b.generation,12,b.real,b.revocation,b.observed_serial},b.generation,1,ra,rb},native_a,native_b};
        std::thread producer([&]{
            // Actual owned-style CPU fixture: mapper and Stage10 mailbox, no physical source.
            assert(l.offer(pair,n+200'000'000ull)==OfferStatus::Accepted);
            assert(l.offer(pair,n+200'000'000ull)==OfferStatus::Closed); // exactly one mailbox offer
            l.request_cancel();
            assert(l.offer(pair,n+200'000'000ull)==OfferStatus::Closed);
        });
        producer.join();assert(l.shutdown_after_producer_join());
        assert(l.phase()==LifecyclePhase::Retired&&l.completed()<=1);
        assert(l.terminal_phase()==ALLY_RIFE_CANCELED||l.terminal_phase()==ALLY_RIFE_COMPLETE);
        assert(l.destroy_status()==ALLY_RIFE_OK);
    }
    {
        DiagnosticLifecycle normal(tracker,session(),&Authority::current,&authority);
        assert(normal.start(argv[1]));assert(wait(normal,LifecyclePhase::Running,monotonic_ns()+5'000'000'000ull));
        // Admission already complete and all test buffers preallocated; the
        // actual CLOCK_MONOTONIC budget starts at captured A readiness.
        std::vector<uint8_t> native_a(64,0x31),native_b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
        auto n=monotonic_ns();auto a=tracker.observe(source,4,n-100,n);auto b=tracker.observe(source,5,n-50,n);
        Full pair{{{{0,3},a.generation,13,a.real,a.revocation,a.observed_serial},
                    {{1,4},b.generation,14,b.real,b.revocation,b.observed_serial},b.generation,2,ra,rb},native_a,native_b};
        const auto expiry=a.real.ready_ns+250'000'000ull;
        std::thread producer([&]{assert(normal.offer(pair,expiry)==OfferStatus::Accepted);});
        producer.join();
        // No cancellation, retry, fake clock, or new B. The exact neutral
        // receipt must arrive while current and within the original expiry.
        assert(wait(normal,LifecyclePhase::Retired,monotonic_ns()+5'000'000'000ull));
        assert(normal.completed()==1&&normal.terminal_phase()==ALLY_RIFE_COMPLETE&&normal.destroy_status()==ALLY_RIFE_OK);
        assert(normal.shutdown_after_producer_join());
    }
    {
        DiagnosticLifecycle racing(tracker,session(),&Authority::current,&authority);
        assert(racing.start(argv[1]));assert(wait(racing,LifecyclePhase::Running,monotonic_ns()+5'000'000'000ull));
        auto n=monotonic_ns();auto a=tracker.observe(source,6,n-100,n);auto b=tracker.observe(source,7,n-50,n);
        std::vector<uint8_t> native_a(64,0x31),native_b(64,0x72),ra(ALLY_RIFE_REDUCED_BYTES),rb(ALLY_RIFE_REDUCED_BYTES);
        Full pair{{{{0,5},a.generation,15,a.real,a.revocation,a.observed_serial},
                    {{1,6},b.generation,16,b.real,b.revocation,b.observed_serial},b.generation,3,ra,rb},native_a,native_b};
        authority.pause=true;
        std::thread producer([&]{capture_producer=true;assert(racing.offer(pair,n+200'000'000ull)==OfferStatus::Stale);});
        auto limit=monotonic_ns()+5'000'000'000ull;
        while(!authority.entered.load()&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
        assert(authority.entered.load());racing.request_cancel();
        // The producer holds the only borrowed bridge pointer. Even if
        // worker retirement is immediate, the stack bridge cannot die yet.
        assert(wait(racing,LifecyclePhase::Stopping,monotonic_ns()+5'000'000'000ull));
        assert(racing.offer(pair,n+200'000'000ull)==OfferStatus::Closed);
        std::this_thread::sleep_for(5ms);assert(racing.phase()==LifecyclePhase::Stopping);
        authority.resume=true;producer.join();
        assert(racing.shutdown_after_producer_join()&&racing.completed()==0);
        assert(racing.terminal_phase()==ALLY_RIFE_CANCELED&&racing.destroy_status()==ALLY_RIFE_OK);
    }

}
