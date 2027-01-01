#pragma once
#include "viewport_geometry.hpp"
#include <array>
#include <cmath>
#include <cstddef>
namespace allyfg::gamescope_integration {
// Exact std430-compatible diagnostic coordinate record. No actual sampling,
// shader binding, FrameInfo, scanout, source authority or renderer hook.
struct alignas(16) ViewportGpuCoordinates {
    std::array<int32_t,4> clip{}; // inclusive min, exclusive max pixel indices
    std::array<float,4> destination{}; // x/y/width/height in output pixel edges
    std::array<float,4> origin_xaxis{}; // UV origin and full signed X axis
    std::array<float,4> yaxis_crop_min{}; // full signed Y axis and UV minima
    std::array<float,4> crop_max_extent{}; // UV maxima and raw buffer dimensions
};
static_assert(sizeof(ViewportGpuCoordinates)==80&&alignof(ViewportGpuCoordinates)==16);
static_assert(offsetof(ViewportGpuCoordinates,destination)==16&&offsetof(ViewportGpuCoordinates,origin_xaxis)==32&&offsetof(ViewportGpuCoordinates,yaxis_crop_min)==48&&offsetof(ViewportGpuCoordinates,crop_max_extent)==64);
inline std::optional<ViewportGpuCoordinates> make_viewport_gpu_coordinates(const ViewportCommitMetadata& metadata,ViewportBox dst,int width,int height) noexcept {
    auto g=viewport_geometry(metadata);
    if(!g||width<=0||height<=0||width>32768||height>32768||!viewport_finite(dst.x)||!viewport_finite(dst.y)||!viewport_finite(dst.width)||!viewport_finite(dst.height)||
       dst.width<1.0/256||dst.height<1.0/256||dst.width>32768||dst.height>32768||dst.x< -32768||dst.x>32768||dst.y< -32768||dst.y>32768)return {};
    // Refuse destination precision loss, particularly subpixel clips near large coordinates.
    if(double(float(dst.x))!=dst.x||double(float(dst.y))!=dst.y||double(float(dst.width))!=dst.width||double(float(dst.height))!=dst.height)return {};
    auto edge=[](double d,int limit){return int32_t(std::clamp(std::ceil(d-0.5),0.0,double(limit)));};
    const auto& s=metadata.value();const auto& raw=g->buffer_source;const double bw=s.buffer_width,bh=s.buffer_height;
    auto uvx=[&](double v){return float(v/bw);};auto uvy=[&](double v){return float(v/bh);};
    return ViewportGpuCoordinates{{edge(dst.x,width),edge(dst.y,height),edge(dst.x+dst.width,width),edge(dst.y+dst.height,height)},
        {float(dst.x),float(dst.y),float(dst.width),float(dst.height)},
        {uvx(g->origin.x),uvy(g->origin.y),uvx(g->horizontal.x),uvy(g->horizontal.y)},
        {uvx(g->vertical.x),uvy(g->vertical.y),uvx(raw.x),uvy(raw.y)},
        {uvx(raw.x+raw.width),uvy(raw.y+raw.height),float(bw),float(bh)}};
}
// CPU emulation of shader formula, coordinate only. Edge clamp bounds UV
// coordinate, NOT a proof of linear filtering footprint containment.
inline std::optional<ViewportPoint> viewport_gpu_coordinate(const ViewportGpuCoordinates& g,int x,int y) noexcept {
    if(x<g.clip[0]||y<g.clip[1]||x>=g.clip[2]||y>=g.clip[3])return {};
    for(auto v:g.destination)if(!viewport_finite(v))return {};
    for(auto v:g.origin_xaxis)if(!viewport_finite(v))return {};
    for(auto v:g.yaxis_crop_min)if(!viewport_finite(v))return {};
    for(auto v:g.crop_max_extent)if(!viewport_finite(v))return {};
    if(g.destination[2]<=0||g.destination[3]<=0||g.yaxis_crop_min[2]>g.crop_max_extent[0]||g.yaxis_crop_min[3]>g.crop_max_extent[1])return {};
    const float u=std::clamp((float(x)+0.5f-g.destination[0])/g.destination[2],0.0f,1.0f);
    const float v=std::clamp((float(y)+0.5f-g.destination[1])/g.destination[3],0.0f,1.0f);
    const float a=std::clamp(g.origin_xaxis[0]+u*g.origin_xaxis[2]+v*g.yaxis_crop_min[0],g.yaxis_crop_min[2],g.crop_max_extent[0]);
    const float b=std::clamp(g.origin_xaxis[1]+u*g.origin_xaxis[3]+v*g.yaxis_crop_min[1],g.yaxis_crop_min[3],g.crop_max_extent[1]);
    if(!viewport_finite(a)||!viewport_finite(b))return {};
    return ViewportPoint{a,b};
}
}
