#pragma once
#include <bit>
#include <cstdint>
#include <cstdlib>
#include <type_traits>
namespace allyfg::gamescope_integration {
// Values only, no buffer/surface ownership, no rendering or admission.
struct ViewportBox {double x=0,y=0,width=0,height=0;};
struct ViewportSnapshot {
    uint32_t surface_seq=0;
    int32_t logical_width=0,logical_height=0,buffer_width=0,buffer_height=0,scale=0,transform=0;
    bool has_source=false,has_destination=false;
    ViewportBox source{},buffer_source{};
    int32_t destination_width=0,destination_height=0;
};
class ViewportCommitMetadata {
public:
    ViewportCommitMetadata()=default;
    bool valid()const noexcept{return valid_;}
    const ViewportSnapshot& value()const noexcept{return snapshot_;}
private:
    explicit ViewportCommitMetadata(ViewportSnapshot s):valid_(true),snapshot_(s){}
    bool valid_=false;ViewportSnapshot snapshot_{};
    template<class State,class GetBox> friend ViewportCommitMetadata snapshot_viewport(const State&,int32_t,int32_t,GetBox) noexcept;
};
static_assert(std::is_trivially_copyable_v<ViewportCommitMetadata>);
inline bool viewport_metadata_enabled() noexcept {
    static const bool on=[] {const char* p=std::getenv("ALLYFG_VIEWPORT_METADATA");return p&&p[0]=='1'&&p[1]=='\0';}();return on;
}
inline bool viewport_finite(double n) noexcept {
    static_assert(sizeof(double)==8);return (std::bit_cast<uint64_t>(n)&0x7ff0000000000000ull)!=0x7ff0000000000000ull;
}
inline bool viewport_box_valid(ViewportBox b,double w,double h) noexcept {
    return viewport_finite(b.x)&&viewport_finite(b.y)&&viewport_finite(b.width)&&viewport_finite(b.height)&&
        b.x>=0&&b.y>=0&&b.width>0&&b.height>0&&b.x<=w&&b.y<=h&&b.width<=w-b.x&&b.height<=h-b.y;
}
// State shape from pinned wlroots wlr_surface_state. GetBox must return
// actual wlr_surface_get_buffer_source_box result on same owner thread.
template<class State,class GetBox> ViewportCommitMetadata snapshot_viewport(const State& s,int32_t locked_width,int32_t locked_height,GetBox get_box) noexcept {
    constexpr int bound=32768;
    auto dimension=[](int v){return v>0&&v<=bound;};
    const int transform=static_cast<int>(s.transform);
    if(!dimension(s.width)||!dimension(s.height)||!dimension(s.buffer_width)||!dimension(s.buffer_height)||
       s.buffer_width!=locked_width||s.buffer_height!=locked_height||s.scale<1||s.scale>64||transform<0||transform>7)return {};
    ViewportSnapshot v{};v.surface_seq=s.seq;v.logical_width=s.width;v.logical_height=s.height;
    v.buffer_width=s.buffer_width;v.buffer_height=s.buffer_height;v.scale=s.scale;v.transform=transform;
    v.has_source=s.viewport.has_src;v.has_destination=s.viewport.has_dst;
    if(v.has_source){v.source={s.viewport.src.x,s.viewport.src.y,s.viewport.src.width,s.viewport.src.height};
        if(!viewport_box_valid(v.source,bound,bound))return {};}
    if(v.has_destination){v.destination_width=s.viewport.dst_width;v.destination_height=s.viewport.dst_height;
        if(!dimension(v.destination_width)||!dimension(v.destination_height)||v.destination_width!=v.logical_width||v.destination_height!=v.logical_height)return {};}
    v.buffer_source=get_box();if(!viewport_box_valid(v.buffer_source,v.buffer_width,v.buffer_height))return {};
    return ViewportCommitMetadata(v);
}
}
