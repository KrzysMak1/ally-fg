#include "drm_request_correlation.hpp"
#include <cassert>
using namespace allyfg::gamescope_integration;
int main(){
    const DrmRequestDomain domain{1,2,31,42};
    auto req=[&](uint64_t c,uint32_t fb,DrmRequestKind k=DrmRequestKind::Real){return DrmRequestIdentity{domain,c,3,c,fb,k};};
    auto event=[&](uint64_t c,uint32_t seq=1){return DrmPageflipObservation{domain,c,42,seq,1,1};};
    DrmRequestCorrelation ledger(domain);
    const auto a=req(1,51),m=req(2,52,DrmRequestKind::Generated),b=req(3,53);
    assert(ledger.begin(a)&&!ledger.begin(m));
    assert(ledger.pageflip(event(1)).state==DrmCorrelationState::Waiting); // handler beats ioctl return
    assert(!ledger.visible()&&ledger.pending()==a&&!ledger.begin(m));
    auto first=ledger.ioctl_result(a,DrmIoctlOutcome::Accepted);
    assert(first.state==DrmCorrelationState::Matched&&first.visible==a&&!first.previous);
    assert(ledger.pageflip(event(1)).state==DrmCorrelationState::Ignored);
    assert(ledger.begin(m));assert(ledger.ioctl_result(m,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Waiting);
    assert(ledger.visible()==a&&!ledger.begin(b)); // M accepted is not M completed or a B reservation
    auto flip=ledger.pageflip(event(2,UINT32_MAX));assert(flip.state==DrmCorrelationState::Matched&&flip.visible==m&&flip.previous==a);
    assert(ledger.begin(b));assert(ledger.ioctl_result(b,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Refused);
    assert(ledger.visible()==m&&!ledger.begin(b)); // rejected B does not cancel M, no cookie reuse
    auto successor=req(4,54);assert(ledger.begin(successor));
    assert(ledger.pageflip(event(2,UINT32_MAX)).state==DrmCorrelationState::Ignored);
    assert(ledger.ioctl_result(successor,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Waiting);
    auto replace=ledger.pageflip(event(4,0));assert(replace.state==DrmCorrelationState::Matched&&replace.previous==m&&replace.visible==successor);
    assert(ledger.begin(req(5,55)));ledger.stop_uncertain();assert(ledger.faulted()&&ledger.pending()&&ledger.visible()==successor);
    assert(ledger.pageflip(event(5)).state==DrmCorrelationState::Quarantined&&!ledger.begin(req(6,56)));
    DrmRequestCorrelation contradiction(domain);assert(contradiction.begin(a));
    assert(contradiction.pageflip(event(1)).state==DrmCorrelationState::Waiting);
    assert(contradiction.ioctl_result(a,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Quarantined&&contradiction.pending()==a);
    DrmRequestCorrelation wrong(domain);assert(wrong.begin(a));auto x=event(1);x.crtc=99;
    assert(wrong.pageflip(x).state==DrmCorrelationState::Quarantined&&!wrong.visible());
    DrmRequestCorrelation unknown(domain);assert(unknown.begin(a));assert(unknown.ioctl_result(a,DrmIoctlOutcome::Unknown).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation duplicate(domain);assert(duplicate.begin(a));assert(duplicate.pageflip(event(1)).state==DrmCorrelationState::Waiting);
    assert(duplicate.pageflip(event(1)).state==DrmCorrelationState::Waiting);
    assert(duplicate.pageflip(event(1,2)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation malformed(domain);assert(malformed.begin(a));x=event(1);x.usec=1'000'000;
    assert(malformed.pageflip(x).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation future(domain);assert(future.begin(a));assert(future.pageflip(event(7)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation refused(domain);assert(refused.begin(a));
    assert(refused.ioctl_result(a,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Refused);
    assert(refused.pageflip(event(1)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation wrong_epoch(domain);assert(wrong_epoch.begin(a));x=event(1);++x.domain.connector_epoch;
    assert(wrong_epoch.pageflip(x).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation wrong_identity(domain);assert(wrong_identity.begin(a));auto changed=a;++changed.framebuffer;
    assert(wrong_identity.ioctl_result(changed,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Quarantined);

    DrmRequestCorrelation delayed_refusal(domain);assert(delayed_refusal.begin(a));
    assert(delayed_refusal.ioctl_result(a,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Refused);
    assert(delayed_refusal.begin(m));assert(delayed_refusal.pageflip(event(1)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation gap(domain);assert(gap.begin(req(4,54)));assert(gap.pageflip(event(2)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation visible_event(domain);assert(visible_event.begin(a));assert(visible_event.ioctl_result(a,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Waiting);
    assert(visible_event.pageflip(event(1)).state==DrmCorrelationState::Matched);
    assert(visible_event.pageflip(event(1,2)).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation visible_ioctl(domain);assert(visible_ioctl.begin(a));assert(visible_ioctl.ioctl_result(a,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Waiting);
    assert(visible_ioctl.pageflip(event(1)).state==DrmCorrelationState::Matched);
    assert(visible_ioctl.ioctl_result(a,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Ignored);
    assert(visible_ioctl.ioctl_result(a,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Quarantined);
    DrmRequestCorrelation history(domain);assert(history.begin(a));assert(history.ioctl_result(a,DrmIoctlOutcome::Accepted).state==DrmCorrelationState::Waiting);
    assert(history.pageflip(event(1)).state==DrmCorrelationState::Matched);
    for(uint64_t n=2;n<20;++n){auto rejected=req(n,55);assert(history.begin(rejected));assert(history.ioctl_result(rejected,DrmIoctlOutcome::RefusedNoKernelOwnership).state==DrmCorrelationState::Refused);}
    assert(history.pageflip(event(1)).state==DrmCorrelationState::Ignored); // visible exact survives eviction
    assert(history.pageflip(event(2)).state==DrmCorrelationState::Quarantined); // unknown evicted never assumed retired

}
