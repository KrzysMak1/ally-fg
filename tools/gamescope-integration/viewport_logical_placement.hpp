#pragma once
#include "viewport_sample_bounds.hpp"
#include <array>
#include <bit>
#include <cmath>
namespace allyfg::gamescope_integration {
// Inactive source-shaped calculation only. The caller must establish these
// borrowed observations in one owner-thread FrameInfo, NOT from IDs or from
// the diagnostic result. No texture ownership, dispatch, or presentation grant.
enum class ViewportScalePolicy { fit, fill };
struct ViewportBasePlacement {
    enum class Route { unsupported, private_full_composite };
    Route route=Route::unsupported;
    bool explicit_profile=false, exact_selected_raw_base=false;
    bool ordinary_unmodified_transform=false, linear_unorm_sdr=false;
    bool no_overlay_cursor_or_effects=false, no_rotation_or_color_management=false;
    uint32_t layer_count=0;
    int output_width=0,output_height=0,nested_width=0,nested_height=0;
    int raw_width=0,raw_height=0;
    float global_scale=0,zoom_scale=0,opacity=0;
    ViewportScalePolicy policy=ViewportScalePolicy::fit;
    std::array<float,2> raw_reciprocal{},raw_offset{},raw_offset_pixel_center{};
};
inline bool viewport_placement_finite(float x) noexcept {
    return (std::bit_cast<uint32_t>(x)&0x7f800000u)!=0x7f800000u;
}
struct ViewportStockTransform {
    float reciprocal=0;
    std::array<float,2> offset{},offset_pixel_center{};
};
inline std::optional<ViewportStockTransform> viewport_stock_centered_transform(
        ViewportScalePolicy policy,int ow,int oh,int sw,int sh) noexcept {
    // Strict subset of pinned calc_scale_factor_scaler + compute_window_transform:
    // same nested/output extent, global/zoom=1, w==scaleW, no fit/NoScale/offset,
    // ordinary snapped on-screen offsets. FIT=min, FILL=max. No AUTO/STRETCH/INTEGER.
    auto dimension=[](int v){return v>0&&v<=32768;};
    if(!dimension(ow)||!dimension(oh)||!dimension(sw)||!dimension(sh))return {};
    if(policy!=ViewportScalePolicy::fit&&policy!=ViewportScalePolicy::fill)return {};
    const float xratio=float(ow)/float(sw),yratio=float(oh)/float(sh);
    const float ratio=policy==ViewportScalePolicy::fit?std::min(xratio,yratio):std::max(xratio,yratio);
    const float reciprocal=float(1.0/double(ratio));
    const float dx=-std::trunc((float(ow)-float(sw)*ratio)/2.0f);
    const float dy=-std::trunc((float(oh)-float(sh)*ratio)/2.0f);
    return ViewportStockTransform{reciprocal,{dx,dy},{dx+0.5f/reciprocal,dy+0.5f/reciprocal}};
}
struct ViewportLogicalPlacement {
    ViewportBox destination{};
    ViewportSampleBounds sample{};
};
inline std::optional<ViewportLogicalPlacement> viewport_private_logical_placement(
        const ViewportCommitMetadata& metadata,const ViewportBasePlacement& layer) noexcept {
    if(layer.route!=ViewportBasePlacement::Route::private_full_composite||!layer.explicit_profile||
       !layer.exact_selected_raw_base||!layer.ordinary_unmodified_transform||!layer.linear_unorm_sdr||
       !layer.no_overlay_cursor_or_effects||!layer.no_rotation_or_color_management||layer.layer_count!=1||
       layer.output_width!=layer.nested_width||layer.output_height!=layer.nested_height||
       !viewport_placement_finite(layer.global_scale)||!viewport_placement_finite(layer.zoom_scale)||
       !viewport_placement_finite(layer.opacity)||layer.global_scale!=1||layer.zoom_scale!=1||layer.opacity!=1)return {};
    auto g=viewport_geometry(metadata);if(!g)return {};
    const auto& s=metadata.value();
    if(s.buffer_width!=layer.raw_width||s.buffer_height!=layer.raw_height)return {};
    auto raw=viewport_stock_centered_transform(layer.policy,layer.output_width,layer.output_height,layer.raw_width,layer.raw_height);
    if(!raw)return {};
    for(size_t i=0;i<2;++i){
        if(!viewport_placement_finite(layer.raw_reciprocal[i])||!viewport_placement_finite(layer.raw_offset[i])||
           !viewport_placement_finite(layer.raw_offset_pixel_center[i])||layer.raw_reciprocal[i]!=raw->reciprocal||
           layer.raw_offset[i]!=raw->offset[i]||layer.raw_offset_pixel_center[i]!=raw->offset_pixel_center[i])return {};
    }
    auto logical=viewport_stock_centered_transform(layer.policy,layer.output_width,layer.output_height,g->logical_width,g->logical_height);
    if(!logical)return {};
    // Coordinate shader's stock edge formula is (pixel + offset + .5/scale)*scale.
    // Derive destination from *logical* reciprocal, never the raw Layer_t size.
    // Existing GPU record rejects destination precision loss. Also reject if
    // floating push-centering differs from exact pixel center, rather than inventing
    // a rounding rule. This deliberately excludes many non-dyadic placements.
    const double r=logical->reciprocal;
    for(size_t i=0;i<2;++i)
        if(double(logical->offset_pixel_center[i])!=double(logical->offset[i])+0.5/r)return {};
    ViewportBox dst{-double(logical->offset[0]),-double(logical->offset[1]),g->logical_width/r,g->logical_height/r};
    auto sample=make_viewport_sample_bounds(metadata,dst,layer.output_width,layer.output_height);
    if(!sample||sample->coordinates.clip[0]>=sample->coordinates.clip[2]||sample->coordinates.clip[1]>=sample->coordinates.clip[3])return {};
    return ViewportLogicalPlacement{dst,*sample};
}
}
