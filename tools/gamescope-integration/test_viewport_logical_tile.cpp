#include "viewport_logical_tile_fixture.hpp"
#include <limits>
using namespace allyfg::gamescope_integration;
using namespace sample_fixture;
int main(){
    auto f=logical_tile_fixture();
    unsigned visible=0,clipped=0;
    for(uint32_t i=0;i<N;++i)for(uint32_t y=0;y<256;++y)for(uint32_t x=0;x<384;++x){
        auto gpu=viewport_gpu_coordinate(f.records[i].coordinates,int(x),int(y));
        auto cpu=viewport_output_sample(f.refs[i],f.dsts[i],x+0.5,y+0.5);
        assert(bool(gpu)==bool(cpu));
        if(cpu){++visible;assert(std::abs(gpu->x-cpu->x/BW)<0.000002&&std::abs(gpu->y-cpu->y/BH)<0.000002);}else ++clipped;
    }
    assert(visible&&clipped);
    auto paint=fixture_logical_paint(ViewportScalePolicy::fit,1920,1080,BW,BH);
    State s;s.width=s.viewport.dst_width=1920;s.height=s.viewport.dst_height=1080;
    auto meta=snapshot_viewport(s,BW,BH,[&]{return s.viewport.src;});
    assert(!viewport_logical_tile_bounds(meta,paint.observed)); // paint alone is not final route
    auto final=fixture_finalize(paint);assert(final);
    auto tile=viewport_logical_tile_bounds(meta,*final);assert(tile);
    assert((tile->coordinates.clip==std::array<int32_t,4>{0,0,384,256}));
    const auto& p=paint.observed;
    auto finish=[&](uint64_t id,int ow,int oh,int nw,int nh,int rw,int rh,std::array<float,2> scale,std::array<float,2> offset,std::array<float,2> center){
        return viewport_finalize_logical_paint(paint,id,ow,oh,nw,nh,rw,rh,scale,offset,center);};
    auto check=[&](uint64_t id=7,int ow=1920,int oh=1080,int nw=1920,int nh=1080,int rw=BW,int rh=BH){
        return finish(id,ow,oh,nw,nh,rw,rh,p.raw_reciprocal,p.raw_offset,p.raw_offset_pixel_center);};
    assert(check());assert(!check(0));assert(!check(8));assert(!check(7,1280));assert(!check(7,1920,720));assert(!check(7,1920,1080,1280));
    assert(!check(7,1920,1080,1920,720));assert(!check(7,1920,1080,1920,1080,18));
    auto wrong=p.raw_reciprocal;wrong[0]=1;assert(!finish(7,1920,1080,1920,1080,BW,BH,wrong,p.raw_offset,p.raw_offset_pixel_center));
    wrong=p.raw_offset;wrong[0]+=1;assert(!finish(7,1920,1080,1920,1080,BW,BH,p.raw_reciprocal,wrong,p.raw_offset_pixel_center));
    wrong=p.raw_offset_pixel_center;wrong[1]=std::numeric_limits<float>::quiet_NaN();assert(!finish(7,1920,1080,1920,1080,BW,BH,p.raw_reciprocal,p.raw_offset,wrong));
    auto already=paint;already.observed=*final;assert(!fixture_finalize(already));
    auto absent=paint;absent.observed.explicit_profile=false;assert(!fixture_finalize(absent));
    s.height=s.viewport.dst_height=640;meta=snapshot_viewport(s,BW,BH,[&]{return s.viewport.src;});
    // Logical placement valid (center Y=220, width1920,height640 at 1x),
    // exact projection 220*256/1080 not float-representable: refuse.
    assert(viewport_private_logical_placement(meta,*final));assert(!viewport_logical_tile_bounds(meta,*final));
}
