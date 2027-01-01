#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_authority.hpp"
#include <cassert>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
struct Authority {
    std::atomic<bool> valid{true};
    std::atomic<uint64_t> now{1000};
    std::atomic<unsigned> calls{0};
    unsigned revoke_on=0,advance_on=0;
    uint64_t advance_to=0;
    RifeCaptureEpochTracker* tracker=nullptr;
    static bool check(void* p,const DiagnosticSession& s) noexcept {
        auto& self=*static_cast<Authority*>(p);
        const auto call=++self.calls;
        if(call==self.revoke_on)self.tracker->cancel();
        if(call==self.advance_on)self.now.store(self.advance_to);
        return self.valid.load()&&s.identity==71;
    }
    static uint64_t clock(void* p) noexcept {return static_cast<Authority*>(p)->now.load();}
};
int main(){
    RifeCaptureEpochTracker tracker;
    int surface=0,connector=0;
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto a=tracker.observe(source,7,900,1000);
    auto b=tracker.observe(source,8,950,1000);
    RifeReducedPairView pair{{{0,1},a.generation,11,a.real,a.revocation,a.observed_serial},
        {{1,2},b.generation,12,b.real,b.revocation,b.observed_serial},b.generation,5,{},{}};
    Authority authority;authority.tracker=&tracker;
    DiagnosticSession session{71,b.generation,b.revocation,b.real.domain,2000};
    DiagnosticAuthority mapper(tracker,session,&Authority::check,&Authority::clock,&authority);
    assert(mapper.session_current());
    // The external callback itself may legally consume the remaining time.
    // An expired/invalid/regressed clock after that callback cannot grant
    // session admission even while the exact source stamp is unchanged.
    for(const uint64_t final_now:{2000ull,2001ull,0ull,999ull}){
        Authority elapsed;elapsed.advance_on=1;elapsed.advance_to=final_now;
        DiagnosticAuthority check(tracker,session,&Authority::check,&Authority::clock,&elapsed);
        assert(!check.session_current());
    }
    Authority last_tick;last_tick.advance_on=1;last_tick.advance_to=1999;
    DiagnosticAuthority timely(tracker,session,&Authority::check,&Authority::clock,&last_tick);
    assert(timely.session_current());
    Authority late_map;late_map.advance_on=1;late_map.advance_to=1500;
    DiagnosticAuthority late(tracker,session,&Authority::check,&Authority::clock,&late_map);
    assert(!late.map(pair,1500)); // callback consumes pair budget before publication
    assert(!mapper.map(pair,1000)); // expiry not in future
    assert(!mapper.map(pair,2001)); // beyond explicit session bound
    auto wrong=pair;++wrong.b.stock_sequence;wrong.b.ticket.serial=wrong.a.ticket.serial;
    assert(!mapper.map(wrong,1500));
    wrong=pair;++wrong.b.real.domain.window_seq;assert(!mapper.map(wrong,1500));
    wrong=pair;++wrong.b.observed_serial;assert(!mapper.map(wrong,1500));
    wrong=pair;wrong.a.real.abandoned=true;assert(!mapper.map(wrong,1500));
    auto key=mapper.map(pair,1500);assert(key&&key->pair==1&&key->first==7&&key->second==8&&key->a_pts==900&&key->b_pts==950&&key->deadline==1500);
    assert(!mapper.map(pair,1500)); // diagnostic serial cannot replay
    wrong=pair;++wrong.serial;assert(!mapper.map(wrong,1500)); // same B cannot be relabeled
    ExactPair id{*key,b.revocation,5,42,11,b.generation,b.generation,b.generation,
        {0,1,11,1},{1,2,12,2}};
    assert(DiagnosticAuthority::callback(&mapper,id));assert(!mapper.drop_current(id));
    authority.advance_on=authority.calls.load()+1;authority.advance_to=1500;
    assert(!DiagnosticAuthority::callback(&mapper,id)); // callback reaches pair expiry
    authority.advance_on=0;authority.now=1000;
    auto forged=id;++forged.key.b_pts;assert(!DiagnosticAuthority::callback(&mapper,forged));
    forged=id;++forged.b.observed;assert(!DiagnosticAuthority::callback(&mapper,forged));
    forged=id;++forged.surface_epoch;assert(!DiagnosticAuthority::callback(&mapper,forged));
    forged=id;++forged.key.pair;assert(!DiagnosticAuthority::callback(&mapper,forged));
    forged=id;--forged.key.first;assert(!DiagnosticAuthority::callback(&mapper,forged));
    forged=id;++forged.diagnostic_serial;assert(!DiagnosticAuthority::callback(&mapper,forged));
    authority.now=1500;assert(!DiagnosticAuthority::callback(&mapper,id));authority.now=1000;
    auto c=tracker.observe(source,9,990,1000);assert(mapper.session_current());assert(!DiagnosticAuthority::callback(&mapper,id));
    assert(mapper.drop_current(id));auto forged_drop=id;++forged_drop.key.pair;assert(!mapper.drop_current(forged_drop));
    authority.now=1500;assert(!mapper.drop_current(id));authority.now=1000;
    RifeReducedPairView next{pair.b,{{0,3},c.generation,13,c.real,c.revocation,c.observed_serial},c.generation,6,{},{}};
    auto second=mapper.map(next,1500);assert(second&&second->pair==2&&second->first==8&&second->second==9);
    authority.valid=false;assert(!mapper.session_current());assert(!mapper.map(next,1500));
    authority.valid=true;mapper.revoke();assert(!mapper.drop_current(id));assert(!mapper.session_current());assert(!mapper.map(next,1500));
    // Same exact current B, external authority race revokes stock tracker
    // between snapshots: no successful mapping.
    Authority race;race.tracker=&tracker;race.revoke_on=1;
    DiagnosticAuthority mapper2(tracker,session,&Authority::check,&Authority::clock,&race);
    assert(!mapper2.map(next,1500));assert(!mapper2.session_current());
    // Long explicit session cannot authorize an expired Stage8 A stamp.
    auto d=tracker.observe(source,10,1010,1100);auto e=tracker.observe(source,11,1050,1100);
    Authority expiry;expiry.now=1100;expiry.tracker=&tracker;
    DiagnosticSession long_session{71,e.generation,e.revocation,e.real.domain,500'000'000};
    DiagnosticAuthority mapper3(tracker,long_session,&Authority::check,&Authority::clock,&expiry);
    RifeReducedPairView p3{{{0,4},d.generation,14,d.real,d.revocation,d.observed_serial},
        {{1,5},e.generation,15,e.real,e.revocation,e.observed_serial},e.generation,7,{},{}};
    assert(!mapper3.map(p3,250'001'011));assert(mapper3.map(p3,250'001'010));
    // Session-level permission tolerates a new real B in the same exact
    // generation/revocation during the callback, unlike per-pair current.
    struct Progress {
        RifeCaptureEpochTracker* tracker;RifeObservedKey source;uint64_t clock_now;
        static bool check(void* p,const DiagnosticSession&) noexcept {
            auto& x=*static_cast<Progress*>(p);
            auto stamp=x.tracker->observe(x.source,12,1070,x.clock_now);
            return bool(stamp);
        }
        static uint64_t clock(void* p) noexcept {return static_cast<Progress*>(p)->clock_now;}
    } progress{&tracker,source,1100};
    DiagnosticAuthority progressing(tracker,long_session,&Progress::check,&Progress::clock,&progress);
    assert(progressing.session_current()); // exact same source epoch, new B
    assert(!mapper3.current(ExactPair{})); // no forged per-pair authority

}
