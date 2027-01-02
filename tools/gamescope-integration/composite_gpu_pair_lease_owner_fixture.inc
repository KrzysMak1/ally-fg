#include <latch>
#include <thread>
namespace allyfg::gamescope_integration {
struct CompositeLeaseTestPeer {
    static CompositeGpuPairLease& lease(CompositePrivateGpuCopy& p){assert(p.lease_);return *p.lease_;}
};
}
int main(){
    assert(setenv("ALLYFG_COMPOSITE_REDUCED","1",1)==0);
    assert(setenv("ALLYFG_COMPOSITE_GPU_PAIR_LEASE","1",1)==0);
    gamescope::Rc<CVulkanTexture> base=new CVulkanTexture(false,true),output=new CVulkanTexture(true,true);
    expected_base=base->vkImage();expected_output=output->vkImage();
    const auto now=composite_lease_now();assert(now>1000);
    CompositeGpuCopyStamp a{42,4,2,60000,3,7,now-30,11,1},b=a,c=a;
    b.commit=8;b.ready_ns=now-20;c.commit=9;c.ready_ns=now-10;
    auto* owner=CompositePrivateGpuCopy::create();assert(owner);
    auto record=[&](CVulkanCmdBuffer& cmd,CompositeGpuCopyStamp stamp,uint64_t seq){
        cmd.stock_blit(base,output);auto t=owner->record(cmd,output,base.get(),stamp);assert(t&&owner->submitted(*t,seq));return *t;};
    auto finish=[&](CVulkanCmdBuffer& cmd,uint64_t seq,CompositeGpuCopyStamp stamp){
        cmd.insertBarrier(true);cmd.reset();owner->note_completed_after_reset(seq);owner->poll(stamp);};
    CVulkanCmdBuffer x,y,z;
    const auto ta=record(x,a,1);finish(x,1,a);
    const auto tb=record(y,b,2);assert(ta.slot!=tb.slot);
    finish(y,2,b);assert(owner->lease_staged()==1&&!owner->lease_retired());
    auto& lease=CompositeLeaseTestPeer::lease(*owner);
    assert(!lease.offered_token()); // stage cannot publish until fresh actual poll
    owner->poll(b);auto token=lease.offered_token();assert(token&&token->a.index==ta.slot&&token->b.index==tb.slot);
    std::latch entered(1),leave(1);std::atomic<bool> accepted=true;
    std::thread worker([&]{
        accepted=lease.claim(*token,[]()noexcept{return composite_lease_now();},[&](CompositeLeaseView v)noexcept{
            assert(v.a[0]==0&&v.b[0]==0);entered.count_down();leave.wait();assert(v.a[0]==0&&v.b[0]==0);return true;});
    });
    entered.wait();z.stock_blit(base,output);auto before=copies;
    assert(!owner->record(z,output,base.get(),c)&&copies==before&&!owner->lease_retired());
    z.reset();assert(!CompositePrivateGpuCopy::destroy_after_reset(owner)); // borrowed even though stock GC reset
    leave.count_down();worker.join();assert(!accepted);
    assert(CompositePrivateGpuCopy::destroy_after_reset(owner)&&!owner);
    // Exact current success can retire A and preserve B only after callback returns.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer u,v,w;
    const auto ra=record(u,a,10);finish(u,10,a);const auto rb=record(v,b,11);finish(v,11,b);owner->poll(b);
    auto& second=CompositeLeaseTestPeer::lease(*owner);auto next=second.offered_token();assert(next);
    assert(second.claim(*next,[]()noexcept{return composite_lease_now();},[](CompositeLeaseView)noexcept{return true;}));
    assert(!owner->lease_retired());owner->poll(b);
    assert(owner->lease_accepted()==1&&owner->lease_retired()==1);
    auto rc=record(w,c,12);assert(rc.slot==ra.slot&&rc.slot!=rb.slot);
    finish(w,12,c);owner->poll(c);assert(second.offered_token());owner->poll({});
    assert(owner->lease_staged()==2&&owner->lease_retired()==2&&owner->lease_accepted()==1);
    assert(CompositePrivateGpuCopy::destroy_after_reset(owner));
}
