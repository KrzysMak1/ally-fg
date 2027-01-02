#include "composite_gpu_pair_lease.hpp"
#include <cassert>
#include <latch>
#include <memory>
#include <thread>
#include <vector>
#include <cstdio>
using namespace allyfg::gamescope_integration;
int main(){
    auto lease=std::make_unique<CompositeGpuPairLease>();assert(lease->idle());
    const uint64_t now=1000000000;
    CompositeGpuCopyStamp a{42,4,2,60000,3,7,now-30,11,1},b=a,c=a;
    b.commit=8;b.ready_ns=now-20;c.commit=9;c.ready_ns=now-10;
    CompositeLeaseSlot sa{0,7,20,a},sb{1,8,21,b};
    std::vector<uint8_t> av(rife_capture_bytes),bv(rife_capture_bytes);
    const auto clock=[&]()noexcept->uint64_t{return now+3;};
    auto stage=[&]{assert(lease->stage(sa,sb,b,now,av,bv));assert(!lease->offered_token());};
    auto activate=[&]{lease->observe(b,now+1);auto t=lease->offered_token();assert(t);return *t;};
    assert(!lease->stage(sa,sb,c,now,av,bv));
    auto wrong=sb;wrong.index=0;assert(!lease->stage(sa,wrong,b,now,av,bv));
    wrong=sb;wrong.sequence=sa.sequence;assert(!lease->stage(sa,wrong,b,now,av,bv));
    assert(!lease->stage(sa,sb,b,a.ready_ns+CompositeGpuPairLease::freshness_ns,av,bv));
    bv[3]=0x7f;assert(!lease->stage(sa,sb,b,now,av,bv));bv[3]=0;
    stage();auto t=activate();av[0]=1;bv[0]=1; // originals can be recycled only independently of this CPU snapshot
    assert(lease->claim(t,clock,[&](CompositeLeaseView v) noexcept {
        assert(v.token==t&&v.a.size()==rife_capture_bytes&&v.b.size()==rife_capture_bytes&&v.a[0]==0&&v.b[0]==0);return true;}));
    auto result=lease->reclaim(b,now+4);assert(result&&result->accepted&&result->token==t&&lease->idle());
    stage();auto newer=activate();assert(newer.serial>t.serial&&newer.generation>t.generation);
    assert(!lease->claim(t,clock,[](CompositeLeaseView)noexcept{assert(false);return true;})); // stale serial cannot claim new work
    std::latch entered(1),leave(1);std::atomic<bool> accepted=true;
    std::thread worker([&]{
        accepted=lease->claim(newer,clock,[&](CompositeLeaseView v)noexcept{
            assert(v.a[0]==1&&v.b[0]==1);entered.count_down();leave.wait();assert(v.a[0]==1&&v.b[0]==1);return true;});
    });
    entered.wait();lease->observe(c,now+5);assert(!lease->reclaim(c,now+5));assert(!lease->idle());
    assert(!lease->stage(sa,sb,b,now,av,bv)); // borrowed/revoked snapshot cannot be replaced
    leave.count_down();worker.join();assert(!accepted);
    result=lease->reclaim(c,now+6);assert(result&&!result->accepted&&result->token==newer&&lease->idle());
    stage();auto late=activate();
    assert(!lease->claim(late,[&]()noexcept{return late.deadline;},[](CompositeLeaseView)noexcept{assert(false);return true;}));
    result=lease->reclaim(b,late.deadline);assert(result&&!result->accepted);
    stage();auto changed=activate();
    assert(lease->claim(changed,clock,[](CompositeLeaseView)noexcept{return true;}));
    result=lease->reclaim(c,now+4);assert(result&&!result->accepted); // tentative worker success cannot grant stale current
    stage();auto identity=activate();auto forged=identity;forged.generation++;
    assert(!lease->claim(forged,clock,[](CompositeLeaseView)noexcept{assert(false);return true;}));
    result=lease->reclaim(b,now+4);assert(result&&!result->accepted);
    stage();lease->observe({},now+1);assert(!lease->offered_token());result=lease->reclaim({},now+2);assert(result&&!result->accepted);
    stage();auto end_late=activate();unsigned calls=0;
    assert(!lease->claim(end_late,[&]()noexcept{return ++calls==1?now+2:end_late.deadline;},[](CompositeLeaseView)noexcept{return true;}));
    result=lease->reclaim(b,end_late.deadline);assert(result&&!result->accepted);
    assert(lease->idle());std::puts("PASS immutable copied banks, exact serial/generation, threaded revoke/retire, stale/late/current refusal");
}
