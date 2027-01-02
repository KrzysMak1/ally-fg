#pragma once
#include "viewport_sample_fixture.hpp"
#include "viewport_logical_tile.hpp"
namespace allyfg::gamescope_integration::sample_fixture {
inline ViewportLogicalPaint fixture_logical_paint(ViewportScalePolicy policy,int ow,int oh,int bw,int bh) {
    ViewportLogicalPaint paint{7,{}};
    auto& p=paint.observed;
    p.explicit_profile=p.exact_selected_raw_base=p.ordinary_unmodified_transform=true;
    p.linear_unorm_sdr=p.no_rotation_or_color_management=true;
    p.layer_count=1;p.output_width=p.nested_width=ow;p.output_height=p.nested_height=oh;
    p.raw_width=bw;p.raw_height=bh;p.global_scale=p.zoom_scale=p.opacity=1;p.policy=policy;
    auto stock=viewport_stock_centered_transform(policy,ow,oh,bw,bh);assert(stock);
    p.raw_reciprocal.fill(stock->reciprocal);p.raw_offset=stock->offset;p.raw_offset_pixel_center=stock->offset_pixel_center;
    return paint;
}
inline auto fixture_finalize(const ViewportLogicalPaint& paint) {
    const auto& p=paint.observed;
    return viewport_finalize_logical_paint(paint,paint.commit_id,p.output_width,p.output_height,p.nested_width,p.nested_height,
        p.raw_width,p.raw_height,p.raw_reciprocal,p.raw_offset,p.raw_offset_pixel_center);
}
inline Fixture logical_tile_fixture(){
    auto f=fixture(); // unchanged raw crop, patterned/poisoned input arrays.
    for(uint32_t i=0;i<N;++i){
        State s;s.transform=i/2;
        const int shape=s.transform%4;
        const bool fit=shape<2;
        // Independent expected destination after output->tile scale (.25,.25).
        // FIT 1x/.5x with letterbox, FILL 1x/2x with negative clipped X.
        constexpr int widths[]{1536,3072,2048,1024},heights[]{512,1024,1024,512};
        constexpr ViewportBox boxes[]{{0,64,384,128},{0,64,384,128},{-64,0,512,256},{-64,0,512,256}};
        s.width=s.viewport.dst_width=widths[shape];s.height=s.viewport.dst_height=heights[shape];
        const int tw=s.transform&1?BH:BW,th=s.transform&1?BW:BH;
        auto raw=oracle(s.transform,s.viewport.src,tw,th);
        auto meta=snapshot_viewport(s,BW,BH,[&]{return raw;});
        auto g=viewport_geometry(meta);assert(g);f.refs[i]=*g;f.dsts[i]=boxes[shape];
        auto paint=fixture_logical_paint(fit?ViewportScalePolicy::fit:ViewportScalePolicy::fill,1536,1024,BW,BH);
        // Known stock raw offset independently from destination, not logical extent.
        assert((paint.observed.raw_offset==(fit?std::array<float,2>{-19,0}:std::array<float,2>{0,13})));
        auto final=fixture_finalize(paint);assert(final);
        auto sample=viewport_logical_tile_bounds(meta,*final);assert(sample);
        const auto d=sample->coordinates.destination;const auto expected=boxes[shape];
        assert(d[0]==expected.x&&d[1]==expected.y&&d[2]==expected.width&&d[3]==expected.height);
        f.records[i]=*sample;
    }
    return f;
}
}
