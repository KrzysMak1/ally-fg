#include "viewport_logical_placement_fixture.hpp"
#include <limits>
using namespace allyfg::gamescope_integration;
using namespace sample_fixture;
int main(){
    const auto f=logical_placement_fixture();
    unsigned visible=0,clipped=0;
    for(uint32_t i=0;i<N;++i)for(uint32_t y=0;y<H;++y)for(uint32_t x=0;x<W;++x){
        const auto& c=f.records[i].coordinates;
        auto gpu=viewport_gpu_coordinate(c,int(x),int(y));
        auto cpu=viewport_output_sample(f.refs[i],f.dsts[i],x+0.5,y+0.5);
        assert(bool(gpu)==bool(cpu));
        if(cpu){++visible;assert(std::abs(gpu->x-cpu->x/BW)<0.000002&&std::abs(gpu->y-cpu->y/BH)<0.000002);}else ++clipped;
    }
    assert(visible&&clipped);
    State s;s.width=s.viewport.dst_width=17;s.height=s.viewport.dst_height=7;
    auto meta=snapshot_viewport(s,BW,BH,[&]{return s.viewport.src;});
    auto l=observed_raw_layer(ViewportScalePolicy::fit);
    assert(viewport_private_logical_placement(meta,l));
    auto rejected=[&](auto change){auto m=l;change(m);assert(!viewport_private_logical_placement(meta,m));};
    rejected([](auto& m){m.route=ViewportBasePlacement::Route::unsupported;});
    rejected([](auto& m){m.explicit_profile=false;});
    rejected([](auto& m){m.exact_selected_raw_base=false;});
    rejected([](auto& m){m.ordinary_unmodified_transform=false;});
    rejected([](auto& m){m.linear_unorm_sdr=false;});
    rejected([](auto& m){m.no_overlay_cursor_or_effects=false;});
    rejected([](auto& m){m.no_rotation_or_color_management=false;});
    rejected([](auto& m){m.layer_count=2;});
    rejected([](auto& m){m.layer_count=0;});
    rejected([](auto& m){m.output_width=18;});
    rejected([](auto& m){m.raw_width=20;});
    rejected([](auto& m){m.global_scale=0.5;});
    rejected([](auto& m){m.zoom_scale=2;});
    rejected([](auto& m){m.opacity=0.9f;});
    rejected([](auto& m){m.opacity=std::numeric_limits<float>::quiet_NaN();});
    rejected([](auto& m){m.raw_reciprocal[0]=1;});
    rejected([](auto& m){m.raw_offset[1]=1;});
    rejected([](auto& m){m.raw_offset_pixel_center[0]=0;});
    rejected([](auto& m){m.raw_reciprocal[1]=std::numeric_limits<float>::infinity();});
    rejected([](auto& m){m.policy=static_cast<ViewportScalePolicy>(2);});
    assert(!viewport_private_logical_placement({},l));
    s.width=s.viewport.dst_width=11;s.height=s.viewport.dst_height=7; // 17/11 non-dyadic
    meta=snapshot_viewport(s,BW,BH,[&]{return s.viewport.src;});
    assert(!viewport_private_logical_placement(meta,l));
}
