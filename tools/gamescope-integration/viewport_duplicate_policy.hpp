#pragma once
#include "viewport_sample_bounds.hpp"

namespace allyfg::gamescope_integration {
// Metadata comparison prerequisite only. Not a commit admission decision,
// not a texture/explicit-sync lease, not an instruction to bypass stock
// duplicate filtering. The future owner must establish all identity facts.
enum class ViewportDuplicateGeometry {Inactive,Ineligible,Unsupported,Unchanged,Changed};
struct ViewportDuplicateContext {
    bool explicit_metadata_sample_profile=false;
    bool previous_is_latest=false; // not an arbitrary matching older queue entry
    bool same_live_main_surface=false;
    bool same_retained_buffer=false;
    bool stock_duplicate_without_feedback=false;
    uint64_t previous_commit_id=0;
};
inline bool same_viewport_box(ViewportBox a,ViewportBox b) noexcept {
    return a.x==b.x&&a.y==b.y&&a.width==b.width&&a.height==b.height;
}
inline bool same_viewport_point(ViewportPoint a,ViewportPoint b) noexcept {
    return a.x==b.x&&a.y==b.y;
}
inline ViewportDuplicateGeometry classify_viewport_duplicate(const ViewportDuplicateContext& context,
        const ViewportCommitMetadata& previous,const ViewportCommitMetadata& incoming) noexcept {
    if(!context.explicit_metadata_sample_profile)return ViewportDuplicateGeometry::Inactive;
    if(!context.previous_is_latest||!context.same_live_main_surface||!context.same_retained_buffer||
       !context.stock_duplicate_without_feedback||!context.previous_commit_id)
        return ViewportDuplicateGeometry::Ineligible;
    const auto a=viewport_geometry(previous),b=viewport_geometry(incoming);
    if(!a||!b)return ViewportDuplicateGeometry::Unsupported;
    const auto& av=previous.value();const auto& bv=incoming.value();
    if(av.buffer_width!=bv.buffer_width||av.buffer_height!=bv.buffer_height||
       !make_viewport_sample_bounds(previous,{0,0,384,256},384,256)||
       !make_viewport_sample_bounds(incoming,{0,0,384,256},384,256))
        return ViewportDuplicateGeometry::Unsupported;
    // Compare canonical exact logical-to-buffer affine maps, not seq,
    // serialized metadata, or floating GPU approximations. A full-source
    // spelling vs implicit full source, or equivalent scale/destination,
    // is not a geometry transition. Wrap/repeated seq is not ordering.
    const bool equal=a->logical_width==b->logical_width&&a->logical_height==b->logical_height&&
        same_viewport_box(a->buffer_source,b->buffer_source)&&
        same_viewport_point(a->origin,b->origin)&&same_viewport_point(a->horizontal,b->horizontal)&&
        same_viewport_point(a->vertical,b->vertical);
    return equal?ViewportDuplicateGeometry::Unchanged:ViewportDuplicateGeometry::Changed;
}
}
