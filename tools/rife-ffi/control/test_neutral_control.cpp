#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "neutral_control.hpp"
#include "../../gamescope-integration/rife_reduced_pair.hpp"
#include <cassert>
#include <vector>
#include <chrono>
#include <thread>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
// Neutral fixture shaped exactly like the separate Stage9 synchronous
// full diagnostic view; no live capture, GPU, source refs or model.
struct Full {
    RifeReducedPairView reduced; // actual shared Stage8 type
    std::span<const uint8_t> a_native,b_native;
};
struct Current {
    std::atomic<bool> valid{true};
    std::atomic<uint64_t> revocation{9};
    std::atomic<unsigned> calls{0},revoke_after{0};
    ally_rife_pair_v1 key{};
    static bool check(void* p,const ExactPair& pair) noexcept {
        auto& self=*static_cast<Current*>(p);
        auto call=self.calls.fetch_add(1)+1;
        if(self.revoke_after.load()==call)self.valid.store(false);
        return self.valid.load()&&self.revocation.load()==pair.revocation&&same_key(self.key,pair.key);
    }
};
static bool wait(NeutralControlBridge& bridge,ControlPhase desired,uint64_t limit){
    while(monotonic_ns()<limit){
        auto phase=bridge.step();
        if(phase==desired)return true;
        if(phase==ControlPhase::Quarantined||phase==ControlPhase::Retired)return false;
        std::this_thread::sleep_for(2ms);
    }
    return false;
}
static void retire(NeutralControlBridge& b){
    assert(wait(b,ControlPhase::Retired,monotonic_ns()+10'000'000'000ull));
    for(unsigned i=0;i<100&&!b.destroy_retired();++i)std::this_thread::sleep_for(2ms);
    assert(!b.handle_live()&&b.destroy_status()==ALLY_RIFE_OK);
}
struct PairFixture {
    std::vector<uint8_t> a,b,ra,rb;
    ally_rife_pair_v1 key;
    Full full;
    PairFixture(uint64_t gen,uint64_t pair,uint64_t first):a(4*4*4,0x31),b(a.size(),0x72),
        ra(ALLY_RIFE_REDUCED_BYTES,0),rb(ALLY_RIFE_REDUCED_BYTES,0) {
        auto n=monotonic_ns();
        key={gen,pair,first,first+1,4,4,n-100,n-95,n+5'000'000'000ull};
        Domain d{42,11,gen,gen,gen,4,4,true};
        full={{{{0,1},gen,11,{d,first,key.a_pts,true,true,false,true},9,1},
               {{1,2},gen,12,{d,first+1,key.b_pts,true,true,false,true},9,2},
               gen,1,ra,rb},a,b};
    }
};
static bool deliver(void* p,const DiagnosticView& v) noexcept {
    auto& count=*static_cast<unsigned*>(p);
    assert(v.pair.key.first==7&&v.pair.key.second==8&&v.evidence.hardware_verified==0);
    assert(v.a_native.size()==64&&v.b_native.size()==64&&v.a_native.front()==0x31&&v.b_native.front()==0x72);
    assert(v.flow.size()==ALLY_RIFE_FLOW_BYTES&&v.mask.size()==ALLY_RIFE_MASK_BYTES);
    assert(v.flow[0]==0&&v.flow[1]==0&&v.flow[2]==0x80&&v.flow[3]==0x3f);
    assert(v.mask[0]==0&&v.mask[1]==0&&v.mask[2]==0x80&&v.mask[3]==0x3e);
    ++count;return true;
}
int main(int argc,char** argv){
    assert(argc==3);
    {
        Current current;NeutralControlBridge wrong(&Current::check,&current);
        assert(!wrong.start(argv[2],1,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(!wrong.handle_live());
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],1,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(1,1,7);current.key=fixture.key;
        // Exact full capture and reduced bytes; reject cross-stamp mismatch
        // before any ownership transfer. The producer is not the FFI owner.
        std::thread producer([&]{
            auto wrong=fixture.full;++wrong.reduced.b.revocation;
            assert(b.offer(wrong,fixture.key)==OfferStatus::Invalid);
            wrong=fixture.full;++wrong.reduced.b.observed_serial;
            assert(b.offer(wrong,fixture.key)==OfferStatus::Invalid);
            current.valid.store(false);assert(b.offer(fixture.full,fixture.key)==OfferStatus::Stale);
            current.valid.store(true);
            assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);
            assert(b.offer(fixture.full,fixture.key)==OfferStatus::Busy);
            std::fill(fixture.a.begin(),fixture.a.end(),0x11);std::fill(fixture.b.begin(),fixture.b.end(),0x22);
            std::fill(fixture.ra.begin(),fixture.ra.end(),0xff);std::fill(fixture.rb.begin(),fixture.rb.end(),0xff);
        });
        producer.join();
        assert(!b.destroy_retired());
        assert(wait(b,ControlPhase::ResultReady,fixture.key.deadline));
        assert(!b.finish(monotonic_ns()+5'000'000'000ull));
        unsigned count=0;assert(b.consume(&deliver,&count)&&count==1);
        assert(!b.consume(&deliver,&count)&&count==1);
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture next(1,2,8);
        next.key.a_pts=fixture.key.b_pts;
        next.key.b_pts=next.key.a_pts+100;
        assert(next.key.b_pts>next.key.a_pts);
        next.full.reduced.a=fixture.full.reduced.b;
        next.full.reduced.b={{0,3},1,13,{next.full.reduced.a.real.domain,9,next.key.b_pts,true,true,false,true},9,3};
        next.full.reduced.serial=2;
        std::fill(next.a.begin(),next.a.end(),0x72);std::fill(next.b.begin(),next.b.end(),0x44);
        current.key=next.key;
        std::thread producer2([&]{assert(b.offer(next.full,next.key)==OfferStatus::Accepted);});producer2.join();
        assert(wait(b,ControlPhase::ResultReady,next.key.deadline));
        auto deliver_next=[](void* p,const DiagnosticView& v) noexcept {
            assert(v.pair.key.first==8&&v.pair.key.second==9&&v.a_native.front()==0x72&&v.b_native.front()==0x44);
            ++*static_cast<unsigned*>(p);return true;
        };
        assert(b.consume(deliver_next,&count)&&count==2);
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        assert(b.finish(monotonic_ns()+5'000'000'000ull));retire(b);assert(b.terminal_phase()==ALLY_RIFE_COMPLETE);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],2,9,ALLY_RIFE_FIXTURE_STALL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(2,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();assert(wait(b,ControlPhase::InFlight,fixture.key.deadline));
        current.revocation.fetch_add(1); // exact current rejected while in flight
        retire(b);assert(!b.consume(&deliver,nullptr)&&b.terminal_phase()==ALLY_RIFE_CANCELED);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],3,9,ALLY_RIFE_FIXTURE_NO_RECEIPT,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(3,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();retire(b);assert(!b.consume(&deliver,nullptr)&&b.terminal_phase()!=ALLY_RIFE_COMPLETE);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],4,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(4,1,7);current.key=fixture.key;current.revoke_after.store(2);
        // Current changes after the owned copy: reject without FFI submit.
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Stale);});
        producer.join();b.request_cancel();retire(b);assert(b.terminal_phase()==ALLY_RIFE_CANCELED);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],5,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(5,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();assert(wait(b,ControlPhase::ResultReady,fixture.key.deadline));
        current.revocation.fetch_add(1);unsigned count=0;
        assert(!b.consume(&deliver,&count)&&!count);retire(b);assert(b.terminal_phase()==ALLY_RIFE_CANCELED);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],6,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(6,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();assert(wait(b,ControlPhase::ResultReady,fixture.key.deadline));
        auto revoke_in_callback=[](void* p,const DiagnosticView&) noexcept {
            static_cast<Current*>(p)->revocation.fetch_add(1);return true;
        };
        assert(!b.consume(revoke_in_callback,&current));retire(b);assert(b.terminal_phase()==ALLY_RIFE_CANCELED);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],7,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(7,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();assert(wait(b,ControlPhase::ResultReady,fixture.key.deadline));
        unsigned count=0;assert(b.consume(&deliver,&count)&&count==1);
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture wrong(7,2,8);
        wrong.key.a_pts=fixture.key.b_pts;wrong.key.b_pts=wrong.key.a_pts+100;
        wrong.full.reduced.a=fixture.full.reduced.b;
        wrong.full.reduced.b={{0,3},7,13,{wrong.full.reduced.a.real.domain,9,wrong.key.b_pts,true,true,false,true},9,3};
        wrong.full.reduced.serial=2;
        // Exact shared metadata but wrong retained A bytes (0x31 vs previous 0x72).
        current.key=wrong.key;
        std::thread producer2([&]{assert(b.offer(wrong.full,wrong.key)==OfferStatus::Accepted);});producer2.join();
        retire(b);assert(b.terminal_phase()==ALLY_RIFE_CANCELED&&!b.consume(&deliver,&count)&&count==1);
    }
    {
        Current current;NeutralControlBridge b(&Current::check,&current);
        assert(b.start(argv[1],8,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture fixture(8,1,7);current.key=fixture.key;
        std::thread producer([&]{assert(b.offer(fixture.full,fixture.key)==OfferStatus::Accepted);});
        producer.join();assert(wait(b,ControlPhase::ResultReady,fixture.key.deadline));
        unsigned count=0;assert(b.consume(&deliver,&count)&&count==1);
        assert(wait(b,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
        PairFixture replay(8,2,8);
        replay.key.a_pts=fixture.key.b_pts;replay.key.b_pts=replay.key.a_pts+100;
        replay.full.reduced.a=fixture.full.reduced.b;
        replay.full.reduced.b={{0,3},8,13,{replay.full.reduced.a.real.domain,9,replay.key.b_pts,true,true,false,true},9,3};
        replay.full.reduced.serial=fixture.full.reduced.serial;
        std::fill(replay.a.begin(),replay.a.end(),0x72);std::fill(replay.b.begin(),replay.b.end(),0x44);
        // Every external key/anchor/new-B field advances correctly except
        // the source diagnostic pair serial. Current itself still accepts.
        current.key=replay.key;
        std::thread producer2([&]{assert(b.offer(replay.full,replay.key)==OfferStatus::Accepted);});producer2.join();
        assert(b.step()!=ControlPhase::InFlight);
        retire(b);assert(b.terminal_phase()==ALLY_RIFE_CANCELED&&!b.consume(&deliver,&count)&&count==1);
    }

}
