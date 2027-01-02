            if(i%2==1){
                using namespace allyfg::gamescope_integration;
                // Two actual private device-local images and two actual
                // shader-produced mapped tensors, both stock commands reset.
                assert(slots[0]->GetRefCount()==1&&slots[1]->GetRefCount()==1);
                const auto now=composite_lease_now();assert(now>1000);
                CompositeGpuCopyStamp a{42,w,h,60000,3,uint64_t(i),now-30,11,1},b=a,c=a;
                b.commit++;b.ready_ns=now-20;c.commit+=2;c.ready_ns=now-10;
                CompositeLeaseSlot sa{0,uint64_t(i),uint64_t(i),a},sb{1,uint64_t(i+1),uint64_t(i+1),b};
                const auto a_bytes=compute.retired(0),b_bytes=compute.retired(1);
                assert(lease->stage(sa,sb,b,now,a_bytes,b_bytes));assert(!lease->offered_token());
                lease->observe(b,composite_lease_now());auto token=lease->offered_token();assert(token);
                std::latch entered(1),leave(1);std::atomic<bool> accepted=false;
                std::thread worker([&]{
                    accepted=lease->claim(*token,[]()noexcept{return composite_lease_now();},[&](CompositeLeaseView view)noexcept{
                        // Actual GPU handles never cross this callback.
                        assert(view.token==*token&&view.a.size()==a_bytes.size()&&view.b.size()==b_bytes.size());
                        assert(std::memcmp(view.a.data(),a_bytes.data(),a_bytes.size())==0);
                        assert(std::memcmp(view.b.data(),b_bytes.data(),b_bytes.size())==0);
                        entered.count_down();leave.wait();return true;});
                });
                entered.wait();
                assert(!lease->idle()&&slots[0]->GetRefCount()==1&&slots[1]->GetRefCount()==1);
                if(i==3){
                    lease->observe(c,composite_lease_now());
                    assert(!lease->reclaim(c,composite_lease_now())); // revoked while callback still owns bytes
                }
                leave.count_down();worker.join();
                auto done=lease->reclaim(i==3?c:b,composite_lease_now());
                assert(done&&done->accepted==(i==1)&&accepted==(i==1)&&lease->idle());
                std::puts("Actual private GPU pair lease retired");
            }
