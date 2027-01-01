// Uses exact pinned Lilypad Rc/PrivateRc semantics with neutral resources.
#include "generated_output_pool.hpp"
#include <cassert>
#include <functional>
#include <cstdint>
using u32=uint32_t;
#include <Lilypad/Utils/Rc.h>

namespace {
unsigned texture_destructions=0,fb_destructions=0;
struct Fb : lilypad::RcObjectOverridable {
    bool host_acquired=false;
    ~Fb() override {++fb_destructions;assert(!host_acquired);}
    void attach(){assert(!host_acquired);host_acquired=true;AddRef();}
    void released(){assert(host_acquired);host_acquired=false;Release();}
};
// Same first/last public-ref backend coupling as pinned CVulkanTexture
// AddRef/Release. The private pool owner itself is not a backend-use ref.
struct Texture : lilypad::RcObjectOverridable {
    lilypad::PrivateRc<Fb> fb{new Fb()};
    ~Texture() override {++texture_destructions;assert(!fb->host_acquired);}
    uint32_t AddRef() override {auto before=RcObjectOverridable::AddRef();if(!before)fb->AddRef();return before;}
    uint32_t Release() override {auto* backend=fb.get();auto after=RcObjectOverridable::Release();if(!after)backend->Release();return after;}
};
using Pool=allyfg::gamescope_integration::GeneratedOutputPool<lilypad::PrivateRc<Texture>>;
using State=Pool::State;
struct Fixture {
    int buffer_a=0,buffer_b=0;
    std::array<Pool::Registration,2> inputs{{{lilypad::PrivateRc<Texture>{new Texture()},&buffer_a,1920,1080},
                                            {lilypad::PrivateRc<Texture>{new Texture()},&buffer_b,1920,1080}}};
    Texture* a=inputs[0].owner.get();Texture* b=inputs[1].owner.get();
    bool init(Pool& pool){return pool.initialize(std::move(inputs),11,22,1,[](Texture* t) noexcept {
        return !t->GetRefCount()&&!t->fb->GetRefCount();
    });}
};
}
int main(){
    {
        Fixture f;Pool pool;
        assert(!pool.reserve({1,1,2}));
        f.inputs[1].host_buffer=&f.buffer_a;
        assert(!f.init(pool)&&f.inputs[0].owner&&f.inputs[1].owner);
        f.inputs[1].host_buffer=&f.buffer_b;
        f.inputs[1].width=1280;assert(!f.init(pool));f.inputs[1].width=1920;
        {lilypad::Rc<Texture> unexpected(f.a);assert(!f.init(pool)&&f.inputs[0].owner);}
        assert(f.init(pool)&&!f.inputs[0].owner&&!f.inputs[1].owner);
        assert(f.a->GetRefCountPrivate()==1&&f.a->GetRefCount()==0&&f.a->fb->GetRefCount()==0);
        assert(pool.width()==1920&&pool.height()==1080&&pool.all_retired());
        assert(!pool.reserve({0,1,2})&&!pool.reserve({1,2,2})&&!pool.reserve({1,0,1}));
        auto reserved=pool.reserve({1,1,2});assert(reserved&&!pool.reserve({1,2,3}));
        assert(pool.cancel_reserved(*reserved)&&pool.all_retired());
        auto one=pool.reserve({1,1,2});assert(one&&one->serial>reserved->serial);
        assert(!pool.begin_recording(*reserved));
        Texture* rt=pool.begin_recording(*one);assert(rt==f.a&&pool.state(one->slot)==State::Recording);
        assert(!pool.cancel_reserved(*one)&&!pool.arm_host_attachment(*one));
        lilypad::Rc<Texture> gpu(rt);assert(rt->GetRefCount()==1&&rt->fb->GetRefCount()==1);
        assert(pool.gpu_submitted(*one,11,101));assert(!pool.abort_recording_after_reset(*one));
        assert(!pool.retire_gpu_after_reset(99,101));assert(pool.retire_gpu_after_reset(11,100));
        assert(!pool.arm_host_attachment(*one)&&pool.state(one->slot)==State::GpuPending);
        gpu=nullptr; // actual stock reset would drop this public ref
        assert(rt->GetRefCount()==0&&rt->fb->GetRefCount()==0&&texture_destructions==0);
        assert(pool.retire_gpu_after_reset(11,101)&&pool.state(one->slot)==State::Ready);
        auto attach=pool.arm_host_attachment(*one);assert(attach&&attach->texture==rt&&attach->buffer==&f.buffer_a);
        assert(!pool.arm_host_attachment(*one)&&!pool.all_retired());
        // Pre-wire abort requires actual proof, then the slot is available.
        assert(pool.abort_host_before_wire(*attach)&&pool.all_retired());
        assert(!pool.host_buffer_released(*attach,&f.buffer_a,22));
        auto next=pool.reserve({1,2,3});assert(next&&pool.begin_recording(*next)==f.a);
        lilypad::Rc<Texture> gpu2(f.a);
        assert(pool.gpu_submitted(*next,11,102));gpu2=nullptr;assert(pool.retire_gpu_after_reset(11,102));
        auto host=pool.arm_host_attachment(*next);assert(host);f.a->fb->attach();
        assert(pool.host_committed(*host)&&!pool.abort_host_before_wire(*host));
        assert(f.a->GetRefCount()==0&&f.a->fb->GetRefCount()==1&&texture_destructions==0);
        // Actual release not inferred from GPU retirement or feedback.
        assert(pool.retire_gpu_after_reset(11,102)&&pool.state(next->slot)==State::HostOutstanding);
        assert(!pool.host_buffer_released(*host,&f.buffer_b,22));
        assert(!pool.host_buffer_released(*host,&f.buffer_a,99));
        assert(!pool.host_buffer_released(*attach,&f.buffer_a,22)); // old exact ticket
        auto two=pool.reserve({1,3,4});assert(two&&two->slot!=next->slot);
        assert(pool.begin_recording(*two)==f.b);lilypad::Rc<Texture> gpu3(f.b);
        assert(pool.gpu_submitted(*two,11,103));gpu3=nullptr;assert(pool.retire_gpu_after_reset(11,103));
        assert(pool.state(two->slot)==State::Ready&&!pool.arm_host_attachment(*two)&&!pool.reserve({1,4,5}));
        assert(pool.advance_generation(2)&&pool.state(two->slot)==State::Free);
        assert(pool.state(next->slot)==State::HostOutstanding&&!pool.reserve({1,5,6}));
        f.a->fb->released();assert(pool.host_buffer_released(*host,&f.buffer_a,22));
        assert(pool.all_retired()&&!pool.host_buffer_released(*host,&f.buffer_a,22));
        // Reuse the same proxy only after real release, with a different token.
        auto three=pool.reserve({2,5,6});assert(three&&pool.begin_recording(*three)==f.a);
        assert(pool.gpu_submitted(*three,11,104));assert(pool.advance_generation(3));
        assert(pool.retire_gpu_after_reset(11,104)&&pool.all_retired());
        auto four=pool.reserve({3,6,7});assert(four&&pool.begin_recording(*four)==f.a);
        assert(pool.abort_recording_after_reset(*four)&&pool.all_retired());
        auto five=pool.reserve({3,7,8});assert(five&&pool.begin_recording(*five)==f.a);
        lilypad::Rc<Texture> gpu5(f.a);assert(pool.gpu_submitted(*five,11,105));
        pool.stop_accepting();assert(!pool.accepting()&&!pool.all_retired());
        gpu5=nullptr;assert(pool.retire_gpu_after_reset(11,105)&&pool.all_retired());
    }
    assert(texture_destructions==2&&fb_destructions==2);
    {
        // Quarantine an inconsistent submit; never free its private owner.
        Fixture f;Pool pool;assert(f.init(pool));auto t=pool.reserve({1,1,2});assert(t&&pool.begin_recording(*t));
        assert(!pool.gpu_submitted(*t,99,10));assert(pool.state(t->slot)==State::Quarantined&&!pool.accepting());
        assert(!pool.reserve({1,2,3})&&!pool.all_retired());
    }
    assert(texture_destructions==3&&fb_destructions==3); // other idle owner safely destroyed
    Texture* leaked=nullptr;
    {
        // Destruction while a host buffer is outstanding retains the dedicated
        // private owner independently of the host's framebuffer public ref.
        Fixture f;Pool pool;assert(f.init(pool));auto t=pool.reserve({1,1,2});assert(t&&pool.begin_recording(*t));
        assert(pool.gpu_submitted(*t,11,10)&&pool.retire_gpu_after_reset(11,10));
        auto host=pool.arm_host_attachment(*t);assert(host);f.a->fb->attach();assert(pool.host_committed(*host));
        leaked=f.a;pool.stop_accepting();assert(!pool.all_retired());
    }
    assert(texture_destructions==4&&fb_destructions==4&&leaked->GetRefCountPrivate()==1);
    leaked->fb->released(); // synthetic late callback: owner intentionally retained to process exit.
    assert(leaked->GetRefCountPrivate()==1&&texture_destructions==4);
    {
        // An early ambiguous release while armed does not free or permit reuse.
        Fixture f;Pool pool;assert(f.init(pool));auto t=pool.reserve({1,1,2});assert(t&&pool.begin_recording(*t));
        assert(pool.gpu_submitted(*t,11,10)&&pool.retire_gpu_after_reset(11,10));
        auto host=pool.arm_host_attachment(*t);assert(host);
        assert(!pool.host_buffer_released(*host,&f.buffer_a,22));
        assert(pool.state(t->slot)==State::Quarantined&&!pool.all_retired()&&!pool.accepting());
    }
    assert(texture_destructions==5&&fb_destructions==5);
    {
        // A regressing completion authority conservatively quarantines even
        // previously idle resources; no further owner destruction on its evidence.
        Fixture f;Pool pool;assert(f.init(pool));assert(pool.retire_gpu_after_reset(11,100));
        assert(!pool.retire_gpu_after_reset(11,99)&&!pool.accepting());
        assert(pool.state(0)==State::Quarantined&&pool.state(1)==State::Quarantined);
    }
    assert(texture_destructions==5&&fb_destructions==5);
    {
        // A reported GPU retirement with live public command refs is not free.
        Fixture f;Pool pool;assert(f.init(pool));auto t=pool.reserve({1,1,2});assert(t&&pool.begin_recording(*t));
        lilypad::Rc<Texture> unreset(f.a);assert(pool.gpu_submitted(*t,11,101));
        assert(!pool.retire_gpu_after_reset(11,101)&&pool.state(t->slot)==State::Quarantined&&!pool.all_retired());
        unreset=nullptr; // cannot rehabilitate a quarantined token.
    }
    assert(texture_destructions==6&&fb_destructions==6);
    {
        // An actual host event before the host public ref drops is likewise
        // insufficient; this deliberately simulates a misordered adapter.
        Fixture f;Pool pool;assert(f.init(pool));auto t=pool.reserve({1,1,2});assert(t&&pool.begin_recording(*t));
        assert(pool.gpu_submitted(*t,11,10)&&pool.retire_gpu_after_reset(11,10));
        auto a=pool.arm_host_attachment(*t);assert(a);f.a->fb->attach();assert(pool.host_committed(*a));
        assert(!pool.host_buffer_released(*a,&f.buffer_a,22)&&pool.state(t->slot)==State::Quarantined);
        f.a->fb->released();
    }
    assert(texture_destructions==7&&fb_destructions==7);
}
