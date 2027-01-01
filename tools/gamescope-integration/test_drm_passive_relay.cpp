#include "drm_passive_relay.hpp"
#include <cassert>
#include <thread>
using namespace allyfg::gamescope_integration;
struct Stock {
    uint64_t ulPendingFlipCount=0;std::atomic<void*> passive{nullptr};
    Stock()=default;explicit Stock(uint64_t count,void* context=nullptr) noexcept:ulPendingFlipCount(count),passive(context){}
    Stock(const Stock&)=delete;
    Stock& operator=(const Stock& other) noexcept {
        ulPendingFlipCount=other.ulPendingFlipCount;passive.store(nullptr,std::memory_order_relaxed);return *this;
    }
};
using Relay=DrmPassiveRelay<Stock>;
int main(){
    DrmRequestDomain d{1,1,31,42};Relay relay;
    auto* a=relay.begin(d,7,3,101,51,Stock{9,nullptr});assert(a&&a->stock.ulPendingFlipCount==9&&a->identity.cookie==1);
    std::thread early([&]{Relay::event(a,7,1,1,2,42);});early.join();relay.poll();assert(relay.observed()==0);
    relay.ioctl_result(a,0);assert(relay.observed()==1&&!relay.stopped());
    auto* b=relay.begin(d,7,3,102,52,Stock{10,nullptr});assert(b&&b!=a&&a->stock.ulPendingFlipCount==9&&b->identity.cookie==2);
    relay.ioctl_result(b,-EBUSY);assert(relay.refused()==1&&relay.observed()==1);
    auto* c=relay.begin(d,7,3,103,53,Stock{10,nullptr});assert(c&&c!=b&&c->identity.cookie==3);relay.ioctl_result(c,0);
    std::thread late([&]{Relay::event(c,7,2,1,4,42);});late.join();relay.poll();assert(relay.observed()==2);
    Relay::event(b,7,3,1,5,42);assert(relay.stopped());assert(!relay.begin(d,7,3,104,54,Stock{11,nullptr}));
    Relay wrong;auto* w=wrong.begin(d,7,3,1,51,{});assert(w);Relay::event(w,8,1,1,1,42);assert(wrong.stopped());
    Relay changed;auto* f=changed.begin(d,7,3,1,51,{});assert(f);changed.invalidate_if_started();Relay::event(f,7,1,1,1,42);changed.ioctl_result(f,0);assert(changed.stopped()&&changed.observed()==0);
    Relay full;for(unsigned i=0;i<Relay::capacity;++i){auto* x=full.begin(d,7,3,i+1,51,{});assert(x&&x->identity.cookie==i+1);full.ioctl_result(x,0);Relay::event(x,7,i,1,i,42);full.poll();}
    assert(full.observed()==Relay::capacity&&!full.begin(d,7,3,100,51,{})&&full.stopped());
    Relay duplicate;auto* q=duplicate.begin(d,7,3,1,51,{});assert(q);Relay::event(q,7,1,1,1,42);Relay::event(q,7,1,1,1,42);assert(duplicate.stopped());
    Relay unobserved;unobserved.invalidate_if_started();assert(!unobserved.stopped());assert(unobserved.begin(d,7,3,1,51,{}));unobserved.invalidate_if_started();assert(unobserved.stopped());
    // Persistent worker deliberately receives raw stock pointer through a
    // RELAXED mailbox (no publication of the plain context fields). The
    // pointer member's release/acquire is the actual C++ handoff; do not
    // rely on thread creation, ioctl or a kernel wake for happens-before.
    Relay published;std::atomic<Stock*> wire{nullptr};std::atomic<unsigned> seen{0};
    std::thread persistent([&]{
        for(unsigned i=0;i<4;++i){
            Stock* stock=nullptr;
            while(!(stock=wire.load(std::memory_order_relaxed)))std::this_thread::yield();
            auto* context=static_cast<Relay::Context*>(stock->passive.load(std::memory_order_acquire));
            assert(context&&stock->ulPendingFlipCount==100+i&&context->identity.cookie==i+1&&context->fd==7);
            Relay::event(context,7,i,1,i,42);
            wire.store(nullptr,std::memory_order_relaxed);seen.store(i+1,std::memory_order_release);
        }
    });
    for(unsigned i=0;i<4;++i){
        auto* context=published.begin(d,7,3,i+1,51,Stock{100+i});assert(context);
        context->stock.passive.store(context,std::memory_order_release);
        wire.store(&context->stock,std::memory_order_relaxed);
        published.ioctl_result(context,0);
        while(seen.load(std::memory_order_acquire)!=i+1)std::this_thread::yield();
        published.poll();assert(published.observed()==i+1&&!published.stopped());
    }
    persistent.join();

    // First admission during actual topology mutation is refused, even if
    // no earlier diagnostic was running. Transition completion never rearms.
    Relay topology;const auto transition=topology.begin_transition();assert(transition&&!topology.stopped());
    assert(!topology.begin(d,7,3,1,51,{})&&topology.stopped());topology.end_transition(transition);
    assert(!topology.begin(d,7,3,2,52,{}));
    Relay before_first;const auto before=before_first.begin_transition();assert(before);before_first.end_transition(before);
    assert(!before_first.stopped()&&before_first.begin(d,7,3,1,51,{}));
    const auto after=before_first.begin_transition();assert(after&&before_first.stopped());before_first.end_transition(after);

}
