#pragma once
#include "viewport_sample_fixture.hpp"
#include "viewport_logical_placement.hpp"
namespace allyfg::gamescope_integration::sample_fixture {
inline ViewportBasePlacement observed_raw_layer(ViewportScalePolicy policy) {
    ViewportBasePlacement l{};
    l.route=ViewportBasePlacement::Route::private_full_composite;
    l.explicit_profile=l.exact_selected_raw_base=l.ordinary_unmodified_transform=true;
    l.linear_unorm_sdr=l.no_overlay_cursor_or_effects=l.no_rotation_or_color_management=true;
    l.layer_count=1;l.output_width=l.nested_width=W;l.output_height=l.nested_height=H;
    l.raw_width=BW;l.raw_height=BH;l.global_scale=l.zoom_scale=l.opacity=1;l.policy=policy;
    // Independent known stock raw placement W=17 H=13, BW=19 BH=13.
    // FIT: ratio=17/19; center Y offset trunc(0.684..)=0. FILL: ratio=1,
    // width=19, center offset=-1 (FrameInfo offset has opposite sign).
    l.raw_reciprocal.fill(policy==ViewportScalePolicy::fit?float(1.0/double(float(17)/19)):1.0f);
    l.raw_offset={policy==ViewportScalePolicy::fit?0.0f:1.0f,0.0f};
    for(size_t i=0;i<2;++i)l.raw_offset_pixel_center[i]=l.raw_offset[i]+0.5f/l.raw_reciprocal[i];
    return l;
}
inline Fixture logical_placement_fixture(){
    auto f=fixture(); // reuse identical raw patterned/poisoned source arrays; crop unchanged.
    for(uint32_t i=0;i<N;++i){
        State s;s.transform=i/2;
        const bool fit=(s.transform%4)<2;
        // Independent expected destination boxes: FIT letterbox (17x7 at 1x,
        // 34x16 at .5x), FILL clips beyond output (25x13 at 1x,
        // 26x13 at 1x). All eight source orientations, paired poison input.
        const int shape=s.transform%4;
        constexpr int widths[]{17,34,25,26},heights[]{7,16,13,13};
        constexpr ViewportBox boxes[]{{0,3,17,7},{0,2,17,8},{-4,0,25,13},{-4,0,26,13}};
        s.width=s.viewport.dst_width=widths[shape];s.height=s.viewport.dst_height=heights[shape];
        const int tw=s.transform&1?BH:BW,th=s.transform&1?BW:BH;
        auto raw=oracle(s.transform,s.viewport.src,tw,th);
        auto meta=snapshot_viewport(s,BW,BH,[&]{return raw;});
        auto g=viewport_geometry(meta);assert(g);f.refs[i]=*g;f.dsts[i]=boxes[shape];
        auto placement=viewport_private_logical_placement(meta,observed_raw_layer(fit?ViewportScalePolicy::fit:ViewportScalePolicy::fill));assert(placement);
        const auto d=placement->destination,expected=boxes[shape];
        assert(d.x==expected.x&&d.y==expected.y&&d.width==expected.width&&d.height==expected.height);
        f.records[i]=placement->sample;
    }
    return f;
}
}
