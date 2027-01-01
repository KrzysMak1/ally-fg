#pragma once
#include "viewport_commit_metadata.hpp"
#include <algorithm>
#include <optional>
namespace allyfg::gamescope_integration {
// Inactive geometry only: buffer-edge coordinates, not texel indices. Never
// use this as a source lease, sampler, crop clipping or presentation grant.
struct ViewportPoint {double x=0,y=0;};
struct ViewportGeometry {
    int32_t logical_width=0,logical_height=0;
    ViewportBox transformed_source{},buffer_source{};
    ViewportPoint origin{},horizontal{},vertical{}; // axes span full logical rect
};
inline ViewportPoint viewport_inverse_edge(int transform,double x,double y,double tw,double th) noexcept {
    // Inverse of pinned wlr_fbox_transform for an edge point. Odd rotations
    // invert (1<->3); reflection transforms are self-inverse.
    switch(transform){
    case 0:return {x,y};case 1:return {y,tw-x};case 2:return {tw-x,th-y};case 3:return {th-y,x};
    case 4:return {tw-x,y};case 5:return {y,x};case 6:return {x,th-y};case 7:return {th-y,tw-x};
    default:return {};
    }
}
inline std::optional<ViewportGeometry> viewport_geometry(const ViewportCommitMetadata& metadata) noexcept {
    if(!metadata.valid())return {};
    const auto& s=metadata.value();
    const int tw=s.transform&1?s.buffer_height:s.buffer_width,th=s.transform&1?s.buffer_width:s.buffer_height;
    ViewportBox crop{0,0,double(tw),double(th)};
    if(s.has_source){crop={s.source.x*s.scale,s.source.y*s.scale,s.source.width*s.scale,s.source.height*s.scale};}
    if(!viewport_box_valid(crop,tw,th))return {};
    // Non-destination logical dimensions are source dimensions (wire protocol
    // requires integral source size), or transformed buffer / buffer scale.
    if(!s.has_destination){
        if(s.has_source){if(s.source.width!=s.logical_width||s.source.height!=s.logical_height)return {};}
        else if(tw%s.scale||th%s.scale||tw/s.scale!=s.logical_width||th/s.scale!=s.logical_height)return {};
    }
    auto p=viewport_inverse_edge(s.transform,crop.x,crop.y,tw,th);
    auto q=viewport_inverse_edge(s.transform,crop.x+crop.width,crop.y,tw,th);
    auto r=viewport_inverse_edge(s.transform,crop.x,crop.y+crop.height,tw,th);
    auto t=viewport_inverse_edge(s.transform,crop.x+crop.width,crop.y+crop.height,tw,th);
    const double x=std::min({p.x,q.x,r.x,t.x}),y=std::min({p.y,q.y,r.y,t.y});
    ViewportBox raw{x,y,std::max({p.x,q.x,r.x,t.x})-x,std::max({p.y,q.y,r.y,t.y})-y};
    // Exact dyadic wire coordinates (fixed 24.8, integral scale and extents)
    // allow exact comparison with captured wlroots buffer-source box.
    const auto& actual=s.buffer_source;
    if(!viewport_box_valid(raw,s.buffer_width,s.buffer_height)||raw.x!=actual.x||raw.y!=actual.y||raw.width!=actual.width||raw.height!=actual.height)return {};
    return ViewportGeometry{s.logical_width,s.logical_height,crop,raw,p,{q.x-p.x,q.y-p.y},{r.x-p.x,r.y-p.y}};
}
inline std::optional<ViewportPoint> viewport_surface_edge(const ViewportGeometry& g,double x,double y) noexcept {
    if(!viewport_finite(x)||!viewport_finite(y)||g.logical_width<=0||g.logical_height<=0||x<0||y<0||x>g.logical_width||y>g.logical_height)return {};
    const double u=x/g.logical_width,v=y/g.logical_height;
    const ViewportPoint p{g.origin.x+g.horizontal.x*u+g.vertical.x*v,g.origin.y+g.horizontal.y*u+g.vertical.y*v};
    if(!viewport_finite(p.x)||!viewport_finite(p.y)||!viewport_box_valid(g.buffer_source,32768,32768)||
       p.x<g.buffer_source.x||p.y<g.buffer_source.y||p.x>g.buffer_source.x+g.buffer_source.width||p.y>g.buffer_source.y+g.buffer_source.height)return {};
    return p;
}
// Caller supplies separately established output rectangle. Outside it is not
// this surface (half-open). Does not infer from Layer_t full texture scale.
inline std::optional<ViewportPoint> viewport_output_sample(const ViewportGeometry& g,ViewportBox dst,double x,double y) noexcept {
    if(!viewport_finite(dst.x)||!viewport_finite(dst.y)||!viewport_finite(dst.width)||!viewport_finite(dst.height)||!viewport_finite(x)||!viewport_finite(y)||
       dst.width<=0||dst.height<=0||dst.width>32768||dst.height>32768||dst.x< -32768||dst.x>32768||dst.y< -32768||dst.y>32768||
       x<dst.x||y<dst.y||x>=dst.x+dst.width||y>=dst.y+dst.height)return {};
    return viewport_surface_edge(g,(x-dst.x)/dst.width*g.logical_width,(y-dst.y)/dst.height*g.logical_height);
}
}
