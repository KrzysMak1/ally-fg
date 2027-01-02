#pragma once
#include "viewport_logical_placement.hpp"
namespace allyfg::gamescope_integration {
// Values only, retained in the ordinary same-call AllyFgBase tag. An observed
// paint is deliberately NOT a private full-composite route until final checks.
struct ViewportLogicalPaint {
    uint64_t commit_id=0;
    ViewportBasePlacement observed{};
};
// Compare the actual final layer against the observed raw transform; this is
// correlation of borrowed values, not a texture/source lease.
inline bool viewport_same_raw_transform(const ViewportBasePlacement& p,int width,int height,
    std::array<float,2> reciprocal,std::array<float,2> offset,std::array<float,2> center) noexcept {
    if(p.raw_width!=width||p.raw_height!=height)return false;
    for(size_t i=0;i<2;++i){
        if(!viewport_placement_finite(reciprocal[i])||!viewport_placement_finite(offset[i])||
           !viewport_placement_finite(center[i])||reciprocal[i]!=p.raw_reciprocal[i]||
           offset[i]!=p.raw_offset[i]||center[i]!=p.raw_offset_pixel_center[i])return false;
    }
    return true;
}
// Exact output-edge domain projected onto existing fixed private diagnostic
// tile. Anisotropic projection is deliberate (384x256 diagnostic contract),
// NOT a display resize. Refuse any destination that cannot be represented
// exactly by the existing float shader record; no raw or full-tile fallback.
inline std::optional<ViewportSampleBounds> viewport_logical_tile_bounds(
    const ViewportCommitMetadata& metadata,const ViewportBasePlacement& placement) noexcept {
    auto logical=viewport_private_logical_placement(metadata,placement);
    if(!logical)return {};
    const auto& d=logical->destination;
    // logical placement already requires exact FP32 destination values.
    // Form the integer-valued/rational numerator before division, not a
    // separately rounded scale factor. Reject inexact projected float edges.
    const ViewportBox tile{d.x*384/placement.output_width,d.y*256/placement.output_height,
        d.width*384/placement.output_width,d.height*256/placement.output_height};
    if(double(float(tile.x))*placement.output_width!=d.x*384||
       double(float(tile.y))*placement.output_height!=d.y*256||
       double(float(tile.width))*placement.output_width!=d.width*384||
       double(float(tile.height))*placement.output_height!=d.height*256)return {};
    auto sample=make_viewport_sample_bounds(metadata,tile,384,256);
    if(!sample||sample->coordinates.clip[0]>=sample->coordinates.clip[2]||
       sample->coordinates.clip[1]>=sample->coordinates.clip[3])return {};
    return sample;
}
// Final route may only be set by the full ordinary compositor diagnostic
// branch after checking actual output geometry and exact selected raw layer.
inline std::optional<ViewportBasePlacement> viewport_finalize_logical_paint(
    const ViewportLogicalPaint& paint,uint64_t commit_id,int output_width,int output_height,
    int nested_width,int nested_height,int raw_width,int raw_height,
    std::array<float,2> reciprocal,std::array<float,2> offset,std::array<float,2> center) noexcept {
    const auto& p=paint.observed;
    if(!commit_id||paint.commit_id!=commit_id||!p.explicit_profile||
       p.route!=ViewportBasePlacement::Route::unsupported||p.no_overlay_cursor_or_effects||
       p.output_width!=output_width||p.output_height!=output_height||
       p.nested_width!=nested_width||p.nested_height!=nested_height||
       !viewport_same_raw_transform(p,raw_width,raw_height,reciprocal,offset,center))return {};
    auto qualified=p;
    qualified.route=ViewportBasePlacement::Route::private_full_composite;
    qualified.no_overlay_cursor_or_effects=true;
    return qualified;
}
}
