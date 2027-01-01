#pragma once
#include "viewport_gpu_coordinates.hpp"
namespace allyfg::gamescope_integration {
// Conservative explicit crop-edge replication: only texel centers within the
// exact half-open source crop are legal taps. No sampling authority.
struct alignas(16) ViewportSampleBounds {
    ViewportGpuCoordinates coordinates{};
    std::array<int32_t,4> taps{}; // min inclusive, max exclusive raw texel indices
};
static_assert(sizeof(ViewportSampleBounds)==96&&offsetof(ViewportSampleBounds,taps)==80);
inline std::optional<ViewportSampleBounds> make_viewport_sample_bounds(const ViewportCommitMetadata& metadata,ViewportBox dst,int width,int height) noexcept {
    auto coordinates=make_viewport_gpu_coordinates(metadata,dst,width,height);
    if(!coordinates)return {};
    const auto& s=metadata.value();const auto& b=s.buffer_source;
    auto edge=[](double e,int bound){return int32_t(std::clamp(std::ceil(e-0.5),0.0,double(bound)));};
    std::array<int32_t,4> taps{edge(b.x,s.buffer_width),edge(b.y,s.buffer_height),edge(b.x+b.width,s.buffer_width),edge(b.y+b.height,s.buffer_height)};
    if(taps[0]>=taps[2]||taps[1]>=taps[3])return {}; // legal fractional subtexel crop without any centers is HOLD
    return ViewportSampleBounds{*coordinates,taps};
}
}
