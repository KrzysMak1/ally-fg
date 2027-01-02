#define ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY
#define ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED
#define ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE
#define ALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING
#include "composite_gpu_pair_lease_worker_pending.hpp"
#include <cassert>
#include <latch>
#include <thread>
#include <memory>
#include <vector>
#include <cstdio>
using namespace allyfg::gamescope_integration;
int main(){
    auto lease=std::make_unique<CompositeGpuPairLease>();
    const uint64_t now=1000000000;
    CompositeGpuCopyStamp a{42,4,2,60000,3,7,now-30,11,1},b=a,c=a;
    b.commit=8;b.ready_ns=now-20;c.commit=9;c.ready_ns=now-10;
    CompositeLeaseSlot sa{0,7,20,a},sb{1,8,21,b};
    std::vector<uint8_t> av(rife_capture_bytes),bv(rife_capture_bytes);
    auto clock=[&]()noexcept->uint64_t{return now+3;};
    auto offer=[&]{assert(lease->stage(sa,sb,b,now,av,bv));lease->observe(b,now+1);
        auto token=lease->offered_token();assert(token);return *token;};
    auto terminal=[&](CompositeLeaseToken t){return lease->acknowledge_worker_terminal({t,CompositeWorkerCleanup::ConfirmedNoFurtherUse});};
    auto token=offer();
    assert(lease->claim_worker(token,clock,[](CompositeLeaseView)noexcept{return CompositeWorkerStart::Started;})==CompositeWorkerDisposition::Pending);
    assert(!lease->reclaim(b,now+4)&&!lease->idle());
    auto wrong=token;wrong.generation++;assert(!terminal(wrong));
    wrong=token;wrong.b.sequence++;assert(!terminal(wrong));
    assert(!lease->acknowledge_worker_terminal({token,CompositeWorkerCleanup::Uncertain}));
    assert(!lease->reclaim(c,now+5)); // newer current revoked pending job, not terminal
    assert(!lease->stage(sa,sb,b,now,av,bv));
    assert(terminal(token)&&!terminal(token));
    auto result=lease->reclaim(c,now+6);assert(result&&!result->accepted&&result->token==token&&lease->idle());
    auto newer=offer();assert(!terminal(token)); // stale terminal cannot retire new serial
    std::latch entered(1),leave(1);std::atomic<CompositeWorkerDisposition> disposition=CompositeWorkerDisposition::NotClaimed;
    std::thread worker([&]{
        disposition=lease->claim_worker(newer,clock,[&](CompositeLeaseView view)noexcept{
            assert(view.token==newer&&view.a[0]==0&&view.b[0]==0);entered.count_down();leave.wait();
            return CompositeWorkerStart::Started; // started despite cancel during callback
        });
    });
    entered.wait();lease->revoke();assert(!terminal(newer));assert(!lease->reclaim(c,now+4));
    leave.count_down();worker.join();assert(disposition==CompositeWorkerDisposition::RevokedPending);
    assert(!lease->reclaim(c,now+5));assert(terminal(newer));
    result=lease->reclaim(c,now+6);assert(result&&!result->accepted&&lease->idle());
    token=offer();assert(lease->claim_worker(token,clock,[](CompositeLeaseView)noexcept{return CompositeWorkerStart::Uncertain;})==CompositeWorkerDisposition::RevokedPending);
    assert(!lease->reclaim({},now+4));assert(terminal(token));assert(lease->reclaim({},now+4));
    token=offer();unsigned calls=0;
    assert(lease->claim_worker(token,[&]()noexcept{return ++calls==1?now+3:token.deadline;},
        [](CompositeLeaseView)noexcept{return CompositeWorkerStart::Started;})==CompositeWorkerDisposition::RevokedPending);
    assert(!lease->reclaim(b,token.deadline));assert(terminal(token));assert(lease->reclaim(b,token.deadline));
    token=offer();assert(lease->claim_worker(token,clock,[](CompositeLeaseView)noexcept{return CompositeWorkerStart::NotStarted;})==CompositeWorkerDisposition::NotStarted);
    result=lease->reclaim(b,now+4);assert(result&&!result->accepted&&!terminal(token));
    token=offer();assert(lease->claim_worker(token,clock,[](CompositeLeaseView)noexcept{return static_cast<CompositeWorkerStart>(255);})==CompositeWorkerDisposition::RevokedPending);
    assert(!lease->reclaim({},now+4));assert(terminal(token));assert(lease->reclaim({},now+4));
    // Original synchronous behavior unchanged under added diagnostic macro.
    token=offer();assert(lease->claim(token,clock,[](CompositeLeaseView)noexcept{return true;}));
    result=lease->reclaim(b,now+4);assert(result&&result->accepted&&lease->idle());
    std::puts("PASS exact pending cleanup, start-after-revoke, uncertain/late, stale/wrong ack, synchronous compatibility");
}
