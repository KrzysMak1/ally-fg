int main(){
    assert(setenv("ALLYFG_COMPOSITE_REDUCED","1",1)==0);
    gamescope::Rc<CVulkanTexture> base=new CVulkanTexture(false,true),output=new CVulkanTexture(true,true);
    expected_base=base->vkImage();expected_output=output->vkImage();
    CompositeGpuCopyStamp a{42,4,2,60000,3,7,90,11,1},b=a,c=a,d=a;
    b.commit=8;b.ready_ns=100;c.commit=9;c.ready_ns=110;d.commit=10;d.ready_ns=120;
    auto far=b;far.ready_ns=a.ready_ns+composite_reduced_max_gap_ns;assert(composite_later(a,far));
    ++far.ready_ns;assert(!composite_later(a,far));
    auto* owner=CompositePrivateGpuCopy::create();assert(owner);
    auto record=[&](CVulkanCmdBuffer& cmd,CompositeGpuCopyStamp stamp,uint64_t seq){
        cmd.stock_blit(base,output);auto t=owner->record(cmd,output,base.get(),stamp);assert(t&&owner->submitted(*t,seq));return *t;};
    auto finish=[&](CVulkanCmdBuffer& cmd,uint64_t seq,CompositeGpuCopyStamp stamp){
        cmd.insertBarrier(true);cmd.reset();owner->note_completed_after_reset(seq);owner->poll(stamp);};
    CVulkanCmdBuffer ca,cb,cc,cd;
    auto t1=record(ca,a,1);finish(ca,1,a);assert(owner->reduced_seeds()==1&&!owner->reduced_pairs());
    auto t2=record(cb,b,2);assert(t1.slot!=t2.slot);
    cc.stock_blit(base,output);assert(!owner->record(cc,output,base.get(),c)); // A anchor + pending B
    cc.reset();finish(cb,2,b);assert(owner->reduced_pairs()==1);
    auto t3=record(cc,c,3);assert(t3.slot==t1.slot);finish(cc,3,c);assert(owner->reduced_pairs()==2);
    // Focus/revocation mismatch permanently retires the anchor; no stale pairing.
    owner->poll({});auto t4=record(cd,d,4);(void)t4;finish(cd,4,d);
    assert(owner->reduced_seeds()==2&&owner->reduced_pairs()==2);
    assert(CompositePrivateGpuCopy::destroy_after_reset(owner));
    // Actual private slot owner detects unexpected anchor mutation and quarantines.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer x,y;
    auto u=record(x,a,10);finish(x,10,a);gpu_data[u.slot][0]=1;
    record(y,b,11);finish(y,11,b);assert(owner->faulted()&&!CompositePrivateGpuCopy::destroy_after_reset(owner));
    // Invalid FP32 word rejected before any pair, no false eligibility.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer z;
    auto v=record(z,a,20);gpu_data[v.slot][3]=0x7f;finish(z,20,a);assert(owner->faulted()&&!owner->reduced_pairs());
    // No dispatch/copy after failed resource initialization.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer w;w.stock_blit(base,output);fail_compute=true;
    auto old=copies;assert(!owner->record(w,output,base.get(),a)&&copies==old);
    w.reset();assert(CompositePrivateGpuCopy::destroy_after_reset(owner));
}
