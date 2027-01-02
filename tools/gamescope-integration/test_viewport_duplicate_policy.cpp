#include "viewport_duplicate_policy.hpp"
#include <cassert>
#include <limits>
using namespace allyfg::gamescope_integration;
using Result=ViewportDuplicateGeometry;
struct State {
    uint32_t seq=1;int width=8,height=8,buffer_width=8,buffer_height=8,scale=1,transform=0;
    struct {bool has_src=false,has_dst=false;ViewportBox src{};int dst_width=0,dst_height=0;} viewport;
};
static ViewportCommitMetadata meta(const State& s,ViewportBox raw={0,0,8,8}) {
    return snapshot_viewport(s,s.buffer_width,s.buffer_height,[&]{return raw;});
}
int main(){
    const ViewportDuplicateContext exact{true,true,true,true,true,42};
    State old;const auto first=meta(old);
    auto check=[&](const State& s,Result expected,ViewportBox raw={0,0,8,8}){
        assert(classify_viewport_duplicate(exact,first,meta(s,raw))==expected);
    };
    auto ctx=exact;ctx.explicit_metadata_sample_profile=false;
    assert(classify_viewport_duplicate(ctx,first,first)==Result::Inactive);
    for(unsigned i=0;i<5;++i){
        ctx=exact;
        if(i==0)ctx.previous_is_latest=false;
        if(i==1)ctx.same_live_main_surface=false;
        if(i==2)ctx.same_retained_buffer=false;
        if(i==3)ctx.stock_duplicate_without_feedback=false;
        if(i==4)ctx.previous_commit_id=0;
        assert(classify_viewport_duplicate(ctx,first,first)==Result::Ineligible);
    }
    for(uint32_t seq:{0u,1u,2u,std::numeric_limits<uint32_t>::max()}){
        auto incoming=old;incoming.seq=seq;check(incoming,Result::Unchanged);
    }
    auto explicit_full=old;explicit_full.viewport.has_src=true;explicit_full.viewport.src={0,0,8,8};
    check(explicit_full,Result::Unchanged);
    explicit_full.scale=2;explicit_full.viewport.src={0,0,4,4};explicit_full.viewport.has_dst=true;
    explicit_full.viewport.dst_width=8;explicit_full.viewport.dst_height=8;
    check(explicit_full,Result::Unchanged);
    for(int tr=0;tr<8;++tr){
        auto rot=old;rot.transform=tr;
        check(rot,tr?Result::Changed:Result::Unchanged);
        auto different=rot;different.seq=std::numeric_limits<uint32_t>::max();
        assert(classify_viewport_duplicate(exact,meta(rot),meta(different))==Result::Unchanged);
    }
    auto crop=old;crop.viewport.has_src=true;crop.viewport.src={1,1,6,6};crop.width=6;crop.height=6;
    check(crop,Result::Changed,{1,1,6,6});
    auto shifted=crop;shifted.viewport.src.x=2;
    assert(classify_viewport_duplicate(exact,meta(crop,{1,1,6,6}),meta(shifted,{2,1,6,6}))==Result::Changed);
    auto logical=old;logical.viewport.has_dst=true;logical.viewport.dst_width=4;logical.viewport.dst_height=4;
    logical.width=4;logical.height=4;check(logical,Result::Changed);
    auto invalid=old;invalid.viewport.has_src=true;invalid.viewport.src={1,1,6,6};
    check(invalid,Result::Unsupported,{1,1,6,6}); // logical mismatch
    check(crop,Result::Unsupported,{0,0,8,8}); // inconsistent actual raw box
    auto half=old;half.viewport.has_src=true;half.viewport.src={.75,.75,.25,.25};
    half.viewport.has_dst=true;half.viewport.dst_width=8;half.viewport.dst_height=8;
    check(half,Result::Unsupported,{.75,.75,.25,.25}); // no in-crop texel center
    auto other=old;other.buffer_width=4;other.width=4;
    check(other,Result::Unsupported,{0,0,4,8}); // same retained buffer dimensions required
    assert(classify_viewport_duplicate(exact,{},first)==Result::Unsupported);
    assert(classify_viewport_duplicate(exact,first,{})==Result::Unsupported);
}
