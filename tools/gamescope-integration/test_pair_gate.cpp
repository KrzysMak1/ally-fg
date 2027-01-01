#include "pair_gate.hpp"
#include <cassert>
#include <iostream>

using namespace allyfg::gamescope_integration;

int main() {
    const Domain game{42,10,1,1,1,1280,720,true};
    const Domain another{43,11,1,1,1,1280,720,true};
    const auto real=[&](uint64_t id,uint64_t pts,Domain domain=Domain{}) {
        if (domain.app_id==0) domain=game;
        return RealCommit{domain,id,pts,true,true,false,true};
    };
    PairGate gate;
    // Never dispatch when the trusted physical NPU admission is missing.
    gate.select(game,false);
    assert(!gate.observe(real(100,10'000),30'000));
    gate.select(game,true);
    assert(!gate.observe(real(99,9'000,another),30'000));
    auto synthetic=real(100,10'000);synthetic.from_real_surface=false;
    assert(!gate.observe(synthetic,30'000));
    auto not_done=real(100,10'000);not_done.done=false;
    assert(!gate.observe(not_done,30'000));
    auto abandoned=real(100,10'000);abandoned.abandoned=true;
    assert(!gate.observe(abandoned,30'000));
    auto overlay=real(100,10'000);overlay.base_plane=false;
    assert(!gate.observe(overlay,30'000));
    assert(!gate.observe(real(100,10'000),30'000));
    auto pair=gate.observe(real(105,20'000),30'000);
    assert(pair&&pair->a_id==100&&pair->b_id==105&&pair->midpoint_ns==15'000);
    // Global compositor IDs may skip due to other windows, but duplicate IDs
    // are not new real frames and cannot alter the pending pair.
    assert(!gate.observe(real(105,20'000),31'000));
    assert(gate.finish(*pair,true,true,22'000));
    assert(!gate.take(23'000,real(99,9'000),true,0));
    assert(!gate.take(23'000,real(100,10'000,another),true,0));
    assert(!gate.take(23'000,real(100,10'000),false,0));
    assert(!gate.take(23'000,real(100,10'000),true,1));
    assert(gate.take(23'000,real(100,10'000),true,0)==pair);
    assert(!gate.take(23'001,real(100,10'000),true,0)); // never present twice

    auto old=gate.observe(real(106,25'000),40'000);
    assert(old);
    auto newest=gate.observe(real(110,30'000),40'000);
    assert(newest&&newest->a_id==106&&newest->b_id==110);
    assert(!gate.finish(*old,true,true,32'000));
    assert(gate.finish(*newest,true,true,32'000));
    assert(!gate.take(32'001,real(110,30'000),true,0)); // real B already presented
    assert(!gate.take(32'002,real(106,25'000),true,0));

    auto expired=gate.observe(real(111,35'000),36'000);
    assert(expired&&!gate.finish(*expired,true,true,36'001));
    auto bad=gate.observe(real(112,38'000),45'000);
    assert(bad&&!gate.finish(*bad,false,true,40'000)); // invalid fields
    auto unverified=gate.observe(real(113,41'000),50'000);
    assert(unverified&&!gate.finish(*unverified,true,false,42'000));

    auto before_switch=gate.observe(real(114,45'000),60'000);
    assert(before_switch);
    gate.select(another,true);
    gate.select(game,true); // Returning to same AppID is a new selection epoch.
    assert(!gate.finish(*before_switch,true,true,55'000));
    assert(!gate.observe(real(115,50'000),60'000));
    auto after_switch=gate.observe(real(116,51'000),60'000);
    assert(after_switch&&after_switch->epoch!=before_switch->epoch);
    assert(gate.finish(*after_switch,true,true,55'000));
    assert(!gate.take(60'001,real(115,50'000),true,0));
    assert(!gate.take(55'000,real(115,50'000),true,0));

    // Timestamp regressions and >250ms gaps reset the anchor, no interpolation
    // across suspend, stalls, clock discontinuity or known compositor resets.
    assert(!gate.observe(real(117,40'000),60'000));
    assert(!gate.observe(real(118,300'000'000),310'000'000));
    auto after_gap=gate.observe(real(119,310'000'000),320'000'000);
    assert(after_gap&&after_gap->a_id==118);
    gate.select(game,false);
    assert(!gate.finish(*after_gap,true,true,315'000'000));

    // A regression invalidates the old anchor, but must never lower the
    // monotonic watermark: B900/C950 must not pair after A1000.
    PairGate regression;
    regression.select(game,true);
    assert(!regression.observe(real(200,1000),5000));
    assert(!regression.observe(real(201,900),5000));
    assert(!regression.observe(real(202,950),5000));
    assert(!regression.observe(real(203,1100),5000)); // new valid seed
    auto valid=regression.observe(real(204,1200),5000);
    assert(valid&&valid->a_id==203&&valid->b_id==204);
    assert(!regression.observe(real(202,1300),5000)); // stale ID despite newer time

    Domain hdr=game;hdr.sdr_bgra8=false;
    gate.select(hdr,true); // No HDR/unknown color admission in initial profile.
    assert(!gate.observe(real(120,320'000'000,hdr),330'000'000));
    assert(!gate.observe(real(121,321'000'000,hdr),330'000'000));
    std::cout<<"PASS pair gate: source identity, NPU gate, stale/late results, real-A boundary and VRR readiness\n";
}
