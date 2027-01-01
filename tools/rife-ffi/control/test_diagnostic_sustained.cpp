#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_authority.hpp"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <vector>
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
struct Lease {
    std::atomic<uint64_t> identity{1};
    std::atomic<uint32_t> app{42};
    static bool current(void* p,const DiagnosticSession& s) noexcept {
        auto& self=*static_cast<Lease*>(p);
        return self.identity.load()==s.identity&&self.app.load()==s.domain.app_id;
    }
};
static uint64_t clock_now(void*) noexcept {return monotonic_ns();}
static void await(NeutralControlBridge& b,ControlPhase expected,uint64_t limit){
    while(monotonic_ns()<limit){
        const auto phase=b.step();if(phase==expected)return;
        assert(phase!=ControlPhase::Quarantined&&phase!=ControlPhase::Retired&&phase!=ControlPhase::Canceling);
        std::this_thread::sleep_for(1ms);
    }
    std::fprintf(stderr,"neutral deadline while waiting phase=%u observed=%u\n",unsigned(expected),unsigned(b.phase()));
    assert(false);
}
static void retire(NeutralControlBridge& b,uint32_t expected){
    const auto limit=monotonic_ns()+5'000'000'000ull;
    while(b.step()!=ControlPhase::Retired&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
    assert(b.phase()==ControlPhase::Retired&&b.terminal_phase()==expected);
    while(!b.destroy_retired()&&monotonic_ns()<limit)std::this_thread::sleep_for(1ms);
    assert(!b.handle_live()&&b.destroy_status()==ALLY_RIFE_OK);
}
struct Fixture {
    RifeCaptureEpochTracker tracker;
    int surface_a=0,surface_b=0,connector=0;
    RifeObservedKey source{42,11,1,&surface_a,&connector,1,4,4,4,4,60,0,1};
    Lease lease;
    uint64_t commit=0,ticket=0,serial=0;
    std::vector<uint8_t> a,b,ra=std::vector<uint8_t>(ALLY_RIFE_REDUCED_BYTES),rb=std::vector<uint8_t>(ALLY_RIFE_REDUCED_BYTES);
    RifeFrameIdentity observe(){
        const auto now=monotonic_ns();return tracker.observe(source,++commit,now,now);
    }
    DiagnosticSession start_epoch(){
        auto frame=observe();assert(frame);
        return {lease.identity.load(),frame.generation,frame.revocation,frame.real.domain,monotonic_ns()+15'000'000'000ull};
    }
    Full pair(uint8_t tag,unsigned spacing=1){
        auto first=observe();std::this_thread::sleep_for(std::chrono::milliseconds(spacing));auto second=observe();
        assert(first&&second&&first.generation==second.generation);
        a.assign(size_t(source.width)*source.height*4,tag);b.assign(a.size(),uint8_t(tag^0xff));
        // Independent, immutable capture stamps and distinct owned input bytes.
        const auto at=++ticket,bt=++ticket;
        return {{{{0,at},first.generation,at+100,first.real,first.revocation,first.observed_serial},
                 {{1,bt},second.generation,bt+100,second.real,second.revocation,second.observed_serial},
                 second.generation,++serial,ra,rb},a,b};
    }
};
struct Expected {
    DiagnosticSession session;
    uint64_t pair=0,first=0,second=0;
    uint8_t tag=0;
    unsigned delivered=0;
    static bool deliver(void* p,const DiagnosticView& v) noexcept {
        auto& x=*static_cast<Expected*>(p);
        assert(v.pair.app==x.session.domain.app_id&&v.pair.window==x.session.domain.window_seq);
        assert(v.pair.key.generation==x.session.generation&&v.pair.revocation==x.session.revocation);
        assert(v.pair.key.pair==x.pair&&v.pair.key.first==x.first&&v.pair.key.second==x.second);
        assert(v.pair.key.width==x.session.domain.width&&v.pair.key.height==x.session.domain.height);
        assert(v.evidence.hardware_verified==0&&same_key(v.evidence.key,v.pair.key));
        assert(v.a_native.size()==size_t(v.pair.key.width)*v.pair.key.height*4&&v.b_native.size()==v.a_native.size());
        assert(std::all_of(v.a_native.begin(),v.a_native.end(),[&](uint8_t t){return t==x.tag;}));
        assert(std::all_of(v.b_native.begin(),v.b_native.end(),[&](uint8_t t){return t==uint8_t(x.tag^0xff);}));
        assert(v.flow.size()==ALLY_RIFE_FLOW_BYTES&&v.mask.size()==ALLY_RIFE_MASK_BYTES);
        ++x.delivered;return true;
    }
};
static ally_rife_pair_v1 offer(Fixture& f,DiagnosticAuthority& mapper,NeutralControlBridge& bridge,
                              Expected& expected,uint8_t tag,unsigned spacing,unsigned budget_ms,RifeReducedPairView* remembered=nullptr){
    const auto full=f.pair(tag,spacing);const auto deadline=full.reduced.a.real.ready_ns+uint64_t(budget_ms)*1'000'000;
    if(remembered)*remembered=full.reduced;
    ally_rife_pair_v1 key{};
    std::thread producer([&]{
        auto mapped=mapper.map(full.reduced,deadline);assert(mapped);key=*mapped;
        assert(bridge.offer(full,key)==OfferStatus::Accepted);
        assert(bridge.offer(full,key)==OfferStatus::Busy);
    });producer.join();
    expected.pair=key.pair;expected.first=key.first;expected.second=key.second;expected.tag=tag;
    // Modify original producer buffers after synchronous copy, before native
    // submit. Delivery must still be exactly the immutable originally offered pair.
    std::fill(f.a.begin(),f.a.end(),0xee);std::fill(f.b.begin(),f.b.end(),0xdd);
    await(bridge,ControlPhase::InFlight,deadline);return key;
}
static void start(NeutralControlBridge& bridge,const DiagnosticSession& session,const char* lib){
    assert(bridge.start(lib,session.generation,session.revocation,ALLY_RIFE_FIXTURE_NORMAL,session.expiry));
    await(bridge,ControlPhase::Idle,session.expiry);
}
int main(int argc,char** argv){
    assert(argc==2);Fixture f;
    unsigned total_delivered=0,total_dropped=0,total_cancelled=0,clean_sessions=0;
    // Maximal bounded session: varied cadence/deadline budgets, exact drop
    // admissions after exact FFI submission was queued, not native-start timing or FPS.
    {
        auto session=f.start_epoch();DiagnosticAuthority mapper(f.tracker,session,&Lease::current,&clock_now,&f.lease);
        NeutralControlBridge bridge(&DiagnosticAuthority::callback,&mapper,&DiagnosticAuthority::drop_callback);
        start(bridge,session,argv[1]);Expected expected{session};uint64_t last_b=0;
        for(unsigned i=0;i<32;++i){
            const unsigned prior=expected.delivered;
            std::fprintf(stderr,"neutral sequence %u/32\n",i+1);
            const auto key=offer(f,mapper,bridge,expected,uint8_t(1+i),1+i%4,240+2*(i%6));
            assert(key.pair==i+1&&key.first>last_b);last_b=key.second;
            if(i%3==1||i%7==6){
                assert(f.observe());
                if(i%2==0)assert(f.observe()); // multiple missed new B's still classify exact old pair once
                await(bridge,ControlPhase::Dropped,key.deadline);
                assert(expected.delivered==prior&&!bridge.consume(&Expected::deliver,&expected));++total_dropped;
            }else{
                await(bridge,ControlPhase::ResultReady,key.deadline);
                assert(bridge.consume(&Expected::deliver,&expected)&&expected.delivered==prior+1);
                assert(!bridge.consume(&Expected::deliver,&expected));++total_delivered;
            }
            await(bridge,ControlPhase::Idle,key.deadline);
        }
        assert(total_delivered+total_dropped==32&&expected.delivered==total_delivered);
        assert(bridge.finish(session.expiry));retire(bridge,ALLY_RIFE_COMPLETE);++clean_sessions;
    }
    // Explicit old-source invalidation with an actual in-flight pair. A
    // fresh mapper/bridge may only be created after exact previous retirement.
    enum class Change {Resize,Color,Game,Lease,Expiry};
    for(auto change:{Change::Resize,Change::Color,Change::Game,Change::Lease,Change::Expiry}){
        auto session=f.start_epoch();DiagnosticAuthority mapper(f.tracker,session,&Lease::current,&clock_now,&f.lease);
        NeutralControlBridge bridge(&DiagnosticAuthority::callback,&mapper,&DiagnosticAuthority::drop_callback);
        start(bridge,session,argv[1]);Expected expected{session};
        const auto good=offer(f,mapper,bridge,expected,0x81,1,250);
        await(bridge,ControlPhase::ResultReady,good.deadline);assert(bridge.consume(&Expected::deliver,&expected));++total_delivered;
        await(bridge,ControlPhase::Idle,good.deadline);
        RifeReducedPairView stale{};
        const auto bad=offer(f,mapper,bridge,expected,0x82,2,250,&stale);
        switch(change){
            case Change::Resize:f.source.width=8;f.source.output_width=8;assert(f.observe());break;
            case Change::Color:f.source.color_origin=2;assert(f.observe());break;
            case Change::Game:f.source.app=99;f.source.window=22;f.source.surface=&f.surface_b;f.lease.app.store(99);++f.lease.identity;assert(f.observe());break;
            case Change::Lease:++f.lease.identity;assert(f.observe());break;
            case Change::Expiry:while(monotonic_ns()<bad.deadline)std::this_thread::sleep_for(1ms);break;
        }
        // No callback can obtain stale fields; only exact native cleanup.
        assert(!bridge.consume(&Expected::deliver,&expected));retire(bridge,ALLY_RIFE_CANCELED);++clean_sessions;
        assert(expected.delivered==1);++total_cancelled;
        // Lease-only and expiry invalidate prior owner even if the source
        // geometry remains identical. Start a genuinely new observed epoch.
        f.tracker.cancel();
        const auto next=f.start_epoch();assert(next.generation>session.generation);
        DiagnosticAuthority fresh(f.tracker,next,&Lease::current,&clock_now,&f.lease);
        NeutralControlBridge new_bridge(&DiagnosticAuthority::callback,&fresh,&DiagnosticAuthority::drop_callback);
        start(new_bridge,next,argv[1]);Expected new_expected{next};
        std::thread replay([&]{
            // Old epoch metadata remains old even with a fresh deadline.
            // No old native spans are retained: these are current owned
            // test buffers and the stale identity must reject before copying.
            assert(!fresh.map(stale,monotonic_ns()+200'000'000ull));
            assert(new_bridge.offer(Full{stale,f.a,f.b},bad)==OfferStatus::Invalid);
        });replay.join();
        const auto new_key=offer(f,fresh,new_bridge,new_expected,0x91,2,250);
        assert(new_key.generation!=bad.generation&&new_key.pair==1&&new_key.first>bad.second);
        await(new_bridge,ControlPhase::ResultReady,new_key.deadline);
        const bool consumed=new_bridge.consume(&Expected::deliver,&new_expected);
        if(!consumed)std::fprintf(stderr,"fresh epoch consume refused: change=%u callback_count=%u deadline_passed=%d\n",
            unsigned(change),new_expected.delivered,int(monotonic_ns()>=new_key.deadline));
        assert(consumed&&new_expected.delivered==1);++total_delivered;
        await(new_bridge,ControlPhase::Idle,new_key.deadline);
        assert(new_bridge.finish(next.expiry));retire(new_bridge,ALLY_RIFE_COMPLETE);++clean_sessions;
    }
    assert(total_delivered==28&&total_dropped==14&&total_cancelled==5&&clean_sessions==11);
    std::printf("neutral sustained: submitted=%u delivered=%u exact_dropped=%u cancelled=%u clean_sessions=%u; no hardware/FPS claim\n",total_delivered+total_dropped+total_cancelled,total_delivered,total_dropped,total_cancelled,clean_sessions);
}
