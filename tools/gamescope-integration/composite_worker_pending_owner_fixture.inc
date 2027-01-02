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
    finish(y,2,b);owner->poll(b);
    auto& lease=CompositeLeaseTestPeer::lease(*owner);auto token=lease.offered_token();assert(token);
    std::latch entered(1),leave(1);std::atomic<CompositeWorkerDisposition> disposition=CompositeWorkerDisposition::NotClaimed;
    std::thread worker([&]{
        disposition=lease.claim_worker(*token,[]()noexcept{return composite_lease_now();},[&](CompositeLeaseView view)noexcept{
            assert(view.token==*token);entered.count_down();leave.wait();return CompositeWorkerStart::Started;});
    });
    entered.wait();z.stock_blit(base,output);auto before=copies;
    assert(!owner->record(z,output,base.get(),c)&&copies==before&&!owner->lease_retired());
    z.reset();assert(!CompositePrivateGpuCopy::destroy_after_reset(owner));
    // Callback returns a job-start ACK even after the owner requested cancellation.
    leave.count_down();worker.join();assert(disposition==CompositeWorkerDisposition::RevokedPending);
    // Actual stock command refs already retired before stage, but the
    // external job still pins both private image slots.
    assert(!CompositePrivateGpuCopy::destroy_after_reset(owner)&&!owner->lease_retired());
    auto wrong=*token;wrong.generation++;assert(!lease.acknowledge_worker_terminal({wrong,CompositeWorkerCleanup::ConfirmedNoFurtherUse}));
    assert(!lease.acknowledge_worker_terminal({*token,CompositeWorkerCleanup::Uncertain}));
    assert(!CompositePrivateGpuCopy::destroy_after_reset(owner));
    assert(lease.acknowledge_worker_terminal({*token,CompositeWorkerCleanup::ConfirmedNoFurtherUse}));
    assert(CompositePrivateGpuCopy::destroy_after_reset(owner)&&!owner);
    // Worker pending even with current B; no renderer-ready grant.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer u,v,w;
    record(u,a,10);finish(u,10,a);record(v,b,11);finish(v,11,b);owner->poll(b);
    auto& second=CompositeLeaseTestPeer::lease(*owner);auto next=second.offered_token();assert(next);
    assert(second.claim_worker(*next,[]()noexcept{return composite_lease_now();},
        [](CompositeLeaseView)noexcept{return CompositeWorkerStart::Started;})==CompositeWorkerDisposition::Pending);
    owner->poll(b);assert(!owner->lease_retired()&&!owner->lease_accepted());
    w.stock_blit(base,output);before=copies;
    assert(!owner->record(w,output,base.get(),c)&&copies==before);
    w.reset();owner->poll(c);assert(!owner->lease_retired());
    assert(second.acknowledge_worker_terminal({*next,CompositeWorkerCleanup::ConfirmedNoFurtherUse}));
    owner->poll(c);assert(owner->lease_retired()==1&&!owner->lease_accepted());
    record(w,c,12);finish(w,12,c);assert(CompositePrivateGpuCopy::destroy_after_reset(owner));
}
