#include "real_lookahead.hpp"
#include <cassert>
#include <limits>
using namespace allyfg::gamescope_integration;
constexpr uint64_t ms=1'000'000;
static const Domain game{42,7,1,1,1,1920,1080,true};
static RealCommit real(uint64_t id,uint64_t pts,Domain d=game){return {d,id,pts,true,true,false,true};}
static LookaheadAuthority auth(){return {11,77,5,100,real(1,10*ms),{AdmissionKind::Regular,25*ms,25*ms+200'000},true,true,true};}
static PairTicket ticket(){return {5,1,2,10*ms,26*ms,18*ms,32*ms};}
static LookaheadOpportunity slot(){return {201,11,77,5,33*ms,31*ms,40*ms};}
static RealCommit b(){return real(2,26*ms);}
int main(){
    // Missing external backend ordering/real-delay/clock proof must pass B unchanged.
    for(int missing=0;missing<4;++missing){
        RealLookahead p;auto a=auth();
        if(missing==0)a.host_a.kind=AdmissionKind::Seed;
        if(missing==1)a.verified_real_delay=false;
        if(missing==2)a.verified_ordered_pair=false;
        if(missing==3)a.verified_npu=false;
        auto r=p.offer_real(a,b(),ticket(),slot(),27*ms);
        assert(r.action==LookaheadAction::PassReal&&r.incoming->commit_id==2);
    }
    RealLookahead p;auto a=auth();auto t=ticket();auto s=slot();
    auto d=p.offer_real(a,b(),t,s,27*ms);
    assert(d.action==LookaheadAction::Hold&&d.held->commit_id==2&&d.decision_by_ns==31*ms);
    assert(p.offer_real(a,b(),t,s,28*ms).action==LookaheadAction::None); // unchanged same ID: no second ownership
    assert(p.poll(a,28*ms).action==LookaheadAction::None);
    auto stale=t;stale.b_id=99;
    assert(p.result(a,b(),stale,true,s.serial,true,28*ms).action==LookaheadAction::None);
    d=p.result(a,b(),t,true,s.serial,true,29*ms);
    assert(d.action==LookaheadAction::OfferMidpointThenReal&&d.held->commit_id==2&&d.midpoint==t&&d.generated_target_ns==33*ms);
    assert(d.midpoint->midpoint_ns==18*ms); // past source PTS is metadata only; target is supplied future host opportunity
    assert(p.result(a,b(),t,true,s.serial,true,29*ms).action==LookaheadAction::None); // one-shot
    s.serial++;assert(p.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::PassReal); // same B never reheld
    // Late, missing, invalid model, lost backend slot or clock/application change release B.
    for(int fail=0;fail<10;++fail){
        RealLookahead q;a=auth();s=slot();t=ticket();
        assert(q.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
        LookaheadDecision r;
        switch(fail){
        case 0:r=q.poll(a,31*ms);break;
        case 1:r=q.result(a,b(),t,true,s.serial,true,31*ms);break;
        case 2:r=q.result(a,b(),t,false,s.serial,true,28*ms);break;
        case 3:r=q.result(a,b(),t,true,s.serial,false,28*ms);break;
        case 4:r=q.result(a,b(),t,true,s.serial+1,true,28*ms);break;
        case 5:a.host_a.kind=AdmissionKind::Rejected;r=q.poll(a,28*ms);break;
        case 6:a.clock_epoch++;r=q.poll(a,28*ms);break;
        case 7:a.real_a=real(2,26*ms);r=q.poll(a,28*ms);break;
        case 8:r=q.poll(a,26*ms);break; // local monotonic regression
        default:r=q.cancel();break;
        }
        assert(r.action==LookaheadAction::ReleaseHeld&&r.held->commit_id==2&&!r.midpoint);
        assert(q.cancel().action==LookaheadAction::None);
    }
    // After B was returned to stock, another B cannot reuse the same
    // observed A/host token (a different opportunity is not proof A is still safe).
    RealLookahead reuse;a=auth();s=slot();t=ticket();
    assert(reuse.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    assert(reuse.cancel().action==LookaheadAction::ReleaseHeld);
    s.serial++;auto c=real(3,27*ms);auto tc=PairTicket{5,1,3,10*ms,27*ms,18*ms+500'000,32*ms};
    assert(reuse.offer_real(a,c,tc,s,28*ms).action==LookaheadAction::PassReal);
    // Held-commit state changes on a duplicate notification cancel the hold.
    RealLookahead abandoned;a=auth();s=slot();t=ticket();
    assert(abandoned.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    auto dead=b();dead.abandoned=true;
    assert(abandoned.offer_real(a,dead,t,s,28*ms).action==LookaheadAction::ReleaseHeld);
    // A commit ID is process-unique, independent of modified/stale metadata.
    // Never return the held real B as both held and incoming, even if a
    // repeated notification now has a different timestamp or domain.
    for(int changed=0;changed<8;++changed){
        RealLookahead duplicate;a=auth();s=slot();t=ticket();
        assert(duplicate.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
        auto same_id=b();
        switch(changed){
        case 0:same_id.ready_ns++;break;
        case 1:same_id.domain.window_seq++;break;
        case 2:same_id.domain.geometry_epoch++;break;
        case 3:same_id.domain.surface_epoch++;break;
        case 4:same_id.domain.display_epoch++;break;
        case 5:same_id.abandoned=true;break;
        case 6:same_id.done=false;break;
        default:same_id.from_real_surface=false;break;
        }
        auto r=duplicate.offer_real(a,same_id,t,s,28*ms);
        assert(r.action==LookaheadAction::ReleaseHeld&&r.held->commit_id==2&&!r.incoming&&!r.midpoint);
        assert(duplicate.cancel().action==LookaheadAction::None);
    }
    RealLookahead replaced_slot;a=auth();s=slot();t=ticket();
    assert(replaced_slot.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    s.serial++;
    assert(replaced_slot.offer_real(a,b(),t,s,28*ms).action==LookaheadAction::ReleaseHeld);
    RealLookahead invalid_b;a=auth();s=slot();t=ticket();
    assert(invalid_b.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    assert(invalid_b.result(a,dead,t,true,s.serial,true,28*ms).action==LookaheadAction::ReleaseHeld);
    // Never queue a second real frame: atomically return both to ordinary stock policy.
    RealLookahead newest;a=auth();s=slot();t=ticket();
    assert(newest.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    d=newest.offer_real(a,real(3,27*ms),t,s,28*ms);
    assert(d.action==LookaheadAction::ReleaseHeldAndPassReal&&d.held->commit_id==2&&d.incoming->commit_id==3&&!d.midpoint);
    assert(newest.result(a,b(),t,true,s.serial,true,28*ms).action==LookaheadAction::None);
    // Exact pair, source, opportunity, deadline and finite one-source-interval hold bounds.
    for(int invalid=0;invalid<13;++invalid){
        RealLookahead q;a=auth();s=slot();t=ticket();auto frame=b();uint64_t now=27*ms;
        switch(invalid){
        case 0:t.midpoint_ns++;break;
        case 1:t.a_id++;break;
        case 2:t.b_ns++;break;
        case 3:frame.domain.window_seq++;break;
        case 4:frame.abandoned=true;break;
        case 5:s.connector++;break;
        case 6:s.generated_target_ns=a.host_a.upper_ns;break;
        case 7:s.decision_by_ns=now;break;
        case 8:s.real_release_by_ns=44*ms;break; // > one source interval from B admission
        case 9:t.deadline_ns=30*ms;break;
        case 10:s.generated_target_ns=s.real_release_by_ns;break;
        case 11:now=26*ms-1;break;
        default:s.serial=0;break;
        }
        assert(q.offer_real(a,frame,t,s,now).action==LookaheadAction::PassReal);
    }
    // A newer epoch seen while holding B retires the prior epoch permanently.
    RealLookahead epochs;a=auth();s=slot();t=ticket();
    assert(epochs.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    auto newer=a;newer.clock_epoch++;newer.pair_epoch++;
    assert(epochs.poll(newer,28*ms).action==LookaheadAction::ReleaseHeld);
    a.real_a=b();a.host_serial++;a.host_a={AdmissionKind::Regular,40*ms,40*ms+200'000};
    auto later=real(3,42*ms);t={5,2,3,26*ms,42*ms,34*ms,48*ms};
    s={202,11,77,5,49*ms,47*ms,55*ms};
    auto stale_epoch=epochs.offer_real(a,later,t,s,43*ms);
    assert(stale_epoch.action==LookaheadAction::PassReal);
    // Any new hold must have a newly observed A at least as new as all stock releases.
    newer.real_a=later;newer.host_serial=102;newer.host_a={AdmissionKind::Regular,56*ms,56*ms+200'000};
    auto fourth=real(4,58*ms);t={6,3,4,42*ms,58*ms,50*ms,64*ms};s={203,12,77,6,65*ms,63*ms,71*ms};
    assert(epochs.offer_real(newer,fourth,t,s,59*ms).action==LookaheadAction::Hold);
    assert(epochs.cancel().action==LookaheadAction::ReleaseHeld);
    RealLookahead overwide;a=auth();s=slot();t=ticket();a.host_a.upper_ns=a.host_a.lower_ns+500'001;
    assert(overwide.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::PassReal);
    RealLookahead backwards;a=auth();s=slot();t=ticket();
    assert(backwards.offer_real(a,b(),t,s,27*ms).action==LookaheadAction::Hold);
    assert(backwards.poll(a,30*ms).action==LookaheadAction::None);
    assert(backwards.cancel().action==LookaheadAction::ReleaseHeld);
    a.real_a=b();a.host_serial++;a.host_a={AdmissionKind::Regular,28*ms,28*ms+200'000};
    auto soon=real(3,29*ms);t={5,2,3,26*ms,29*ms,27*ms+500'000,31*ms+500'000};
    s={202,11,77,5,31*ms+500'000,31*ms,32*ms};
    assert(backwards.offer_real(a,soon,t,s,29*ms+500'000).action==LookaheadAction::PassReal);
    // No unsigned wrap at maximum timestamp; all differences computed only in ordered range.
    RealLookahead far;a=auth();s=slot();t=ticket();
    constexpr auto max=std::numeric_limits<uint64_t>::max();
    a.real_a=real(1,max-35*ms);a.host_a={AdmissionKind::Regular,max-21*ms,max-20*ms-500'000};
    auto near=real(2,max-19*ms);t={5,1,2,a.real_a.ready_ns,near.ready_ns,max-27*ms,max-13*ms};
    s.generated_target_ns=max-10*ms;s.decision_by_ns=max-14*ms;s.real_release_by_ns=max-3*ms;
    assert(far.offer_real(a,near,t,s,max-18*ms).action==LookaheadAction::Hold);
    assert(far.result(a,near,t,true,s.serial,true,max-15*ms).action==LookaheadAction::OfferMidpointThenReal);
    RealLookahead overflow;s.real_release_by_ns=1;
    assert(overflow.offer_real(a,near,t,s,max-18*ms).action==LookaheadAction::PassReal);
}
