#include "rife_reduced_pair.hpp"
#include <cassert>
#include <memory>
#include <vector>
#include <cstring>
using namespace allyfg::gamescope_integration;

int main(){
    RifeCaptureEpochTracker tracker;
    int surface,connector;
    RifeObservedKey key{42,11,7,&surface,&connector,1,1280,720,1920,1080,120000,0,1};
    uint64_t now=1'000'000'100;
    auto first=tracker.observe(key,101,1'000'000'000,now);
    assert(first&&first.real.domain.width==1280&&first.real.commit_id==101&&first.real.ready_ns==1'000'000'000);
    assert(first.real.domain.surface_epoch==first.generation&&first.observed_serial==1);
    auto repeat=tracker.observe(key,101,first.real.ready_ns,now);assert(repeat==first);
    auto store=std::make_unique<RifeReducedPairStore>();
    std::vector<uint8_t> pixels(rife_capture_bytes,0);
    uint32_t half=0x3f000000u;
    std::memcpy(pixels.data(),&half,4);
    auto current=[&]() noexcept{return tracker.current();};
    auto clock=[&]() noexcept{return now;};
    bool delivered=false;
    auto deliver=[&](RifeReducedPairView v) noexcept {
        assert(v.a.real.commit_id==101&&v.b.real.commit_id==102);
        assert(v.a.ticket.serial==1&&v.b.ticket.serial==2&&v.a.stock_sequence==11&&v.b.stock_sequence==12);
        assert(v.a.real.domain==v.b.real.domain&&v.generation==first.generation&&v.serial==1);
        assert(v.a_fp32.size()==rife_capture_bytes&&v.b_fp32.size()==rife_capture_bytes);
        uint32_t a=0,b=0;std::memcpy(&a,v.a_fp32.data(),4);std::memcpy(&b,v.b_fp32.data(),4);
        assert(a==half&&b==0x3f800000u&&v.a_fp32.data()!=pixels.data()&&v.b_fp32.data()!=pixels.data());
        delivered=true;return true;
    };
    RifeReducedStamp a{{0,1},first.generation,11,first.real,first.revocation,first.observed_serial};
    assert(store->accept(a,pixels,current,clock,deliver)==RifeReducedStatus::Seed&&!delivered);
    // Mapped slot reused: owned A must remain unmodified.
    std::fill(pixels.begin(),pixels.end(),0);
    uint32_t one=0x3f800000u;std::memcpy(pixels.data(),&one,4);
    auto second=tracker.observe(key,102,1'010'000'000,now=1'010'000'100);
    assert(second.generation==first.generation&&second.observed_serial==2);
    RifeReducedStamp b{{1,2},second.generation,12,second.real,second.revocation,second.observed_serial};
    assert(store->accept(b,pixels,current,clock,deliver)==RifeReducedStatus::Pair&&delivered);
    assert(store->accept(b,pixels,current,clock,deliver)==RifeReducedStatus::Dropped);
    // Current B superseded by newer C before copying: stale source rejected.
    auto c=tracker.observe(key,103,1'020'000'000,now=1'020'000'100);
    assert(store->accept(b,pixels,current,clock,deliver)==RifeReducedStatus::Dropped);
    // Ticket/sequence invalid, newer exact record seeds.
    auto no_seq=RifeReducedStamp{{0,3},c.generation,0,c.real,c.revocation,c.observed_serial};
    assert(store->accept(no_seq,pixels,current,clock,deliver)==RifeReducedStatus::Dropped);
    RifeReducedStamp good_c{{0,3},c.generation,13,c.real,c.revocation,c.observed_serial};
    assert(store->accept(good_c,pixels,current,clock,deliver)==RifeReducedStatus::Seed);
    // A real focus dirty invalidates immediately even without new owner poll.
    tracker.cancel();assert(!tracker.current());
    auto d=tracker.observe(key,104,1'030'000'000,now=1'030'000'100);
    assert(d&&d.generation>c.generation);
    RifeReducedStamp sd{{1,4},d.generation,14,d.real,d.revocation,d.observed_serial};
    assert(store->accept(sd,pixels,current,clock,deliver)==RifeReducedStatus::Seed);
    key.width=1281;
    auto e=tracker.observe(key,105,1'040'000'000,now=1'040'000'100);
    assert(e.generation>d.generation&&e.real.domain.width==1281);
    RifeReducedStamp se{{0,5},e.generation,15,e.real,e.revocation,e.observed_serial};
    assert(store->accept(se,pixels,current,clock,deliver)==RifeReducedStatus::Seed);
    // Cancellation during copy/publication recheck: no stale pair.
    auto f=tracker.observe(key,106,1'050'000'000,now=1'050'000'100);
    RifeReducedStamp sf{{1,6},f.generation,16,f.real,f.revocation,f.observed_serial};
    unsigned checks=0;
    auto interleave=[&]() noexcept{if(++checks==2)tracker.cancel();return tracker.current();};
    auto reject=[](RifeReducedPairView) noexcept {assert(false);return false;};
    assert(store->accept(sf,pixels,interleave,clock,reject)==RifeReducedStatus::Dropped);
    assert(!tracker.current());
    auto g=tracker.observe(key,107,1'060'000'000,now=1'060'000'100);
    RifeReducedStamp sg{{0,7},g.generation,17,g.real,g.revocation,g.observed_serial};
    assert(store->accept(sg,pixels,current,clock,reject)==RifeReducedStatus::Seed);
    auto h=tracker.observe(key,108,1'070'000'000,now=1'070'000'100);
    RifeReducedStamp sh{{1,8},h.generation,18,h.real,h.revocation,h.observed_serial};
    auto cancel_delivery=[&](RifeReducedPairView) noexcept {tracker.cancel();return true;};
    assert(store->accept(sh,pixels,current,clock,cancel_delivery)==RifeReducedStatus::Dropped);
    auto expired=tracker.observe(key,109,1'080'000'000,now=1'500'000'000);
    RifeReducedStamp sx{{0,9},expired.generation,19,expired.real,expired.revocation,expired.observed_serial};
    assert(store->accept(sx,pixels,current,clock,reject)==RifeReducedStatus::Dropped);
    tracker.cancel();
    auto j=tracker.observe(key,110,1'510'000'000,now=1'510'000'100);
    RifeReducedStamp sj{{1,10},j.generation,20,j.real,j.revocation,j.observed_serial};
    assert(store->accept(sj,pixels,current,clock,reject)==RifeReducedStatus::Seed);
    auto skipped=tracker.observe(key,111,1'520'000'000,now=1'520'000'100);assert(skipped);
    auto k=tracker.observe(key,112,1'530'000'000,now=1'530'000'100);
    RifeReducedStamp sk{{0,11},k.generation,21,k.real,k.revocation,k.observed_serial};
    assert(store->accept(sk,pixels,current,clock,reject)==RifeReducedStatus::Seed);
    assert(!tracker.observe(key,111,1'520'000'000,now)&&!tracker.current());
    assert(!tracker.observe(key,111,1'520'000'000,now)); // regression cannot reseed same key
    assert(!tracker.observe(key,113,1'520'000'000,now));
    assert(tracker.observe(key,113,1'540'000'000,now=1'540'000'100));
    auto old_revoke=tracker.observation_revocation();tracker.cancel();
    assert(!tracker.observe(key,114,1'550'000'000,now=1'550'000'100,old_revoke));
    // Deterministic stock focus transition interleaving: the producer
    // attempts an observation while the input thread is paused BEFORE
    // the real stock serial increment, then again AFTER it but before
    // transition end. Neither may publish eligible current state.
    tracker.observe(key,114,1'550'000'000,now=1'550'000'100);
    assert(tracker.current());
    const bool outer=tracker.begin_focus_transition();assert(outer&&!tracker.current());
    const auto during_transition=tracker.observation_revocation();assert(during_transition==UINT64_MAX);
    assert(!tracker.observe(key,114,1'550'000'000,now)&&!tracker.current());
    ++key.focus_serial; // actual stock MakeFocusDirty serial increment
    assert(!tracker.observe(key,114,1'550'000'000,now)&&!tracker.current());
    const bool nested=tracker.begin_focus_transition();assert(nested);
    tracker.end_focus_transition(outer);assert(!tracker.current());
    assert(!tracker.observe(key,114,1'550'000'000,now)&&!tracker.current());
    tracker.end_focus_transition(nested);assert(!tracker.current());
    assert(!tracker.observe(key,114,1'550'000'000,now,during_transition));
    auto l=tracker.observe(key,115,1'560'000'000,now=1'560'000'100);
    assert(l&&tracker.current());
    RifeReducedStamp sl{{1,12},l.generation,22,l.real,l.revocation,l.observed_serial};
    assert(store->accept(sl,pixels,current,clock,reject)==RifeReducedStatus::Seed);
    auto m=tracker.observe(key,116,1'570'000'000,now=1'570'000'100);
    RifeReducedStamp sm{{0,13},m.generation,23,m.real,m.revocation,m.observed_serial};
    // Pause a new focus transition exactly during the worker's post-copy
    // current check; no callback/handoff may occur.
    bool paused=false;unsigned current_checks=0;
    auto pause_during_copy=[&]() noexcept {
        if(++current_checks==2){paused=tracker.begin_focus_transition();assert(paused);}
        return tracker.current();
    };
    assert(store->accept(sm,pixels,pause_during_copy,clock,reject)==RifeReducedStatus::Dropped);
    assert(paused&&!tracker.current());
    ++key.focus_serial;tracker.end_focus_transition(paused);assert(!tracker.current());
    key.surface=nullptr;assert(!tracker.observe(key,110,now,now)&&!tracker.current());
}
