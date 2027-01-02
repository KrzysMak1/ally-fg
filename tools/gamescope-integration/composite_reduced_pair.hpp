#pragma once
#include "composite_gpu_copy_stamp.hpp"
#include "rife_capture_profile.hpp"
#include <cstddef>
#include <cstring>
#include <optional>
#include <span>
namespace allyfg::gamescope_integration {
// Display-domain diagnostic, not native app pixels, AR/RS01 identity or PTS.
inline bool composite_same_domain(CompositeGpuCopyStamp a,CompositeGpuCopyStamp b) noexcept {
    return a.valid()&&b.valid()&&a.app==b.app&&a.window==b.window&&a.focus==b.focus&&
        a.connector_id==b.connector_id&&a.width==b.width&&a.height==b.height&&a.refresh==b.refresh;
}
// Diagnostic temporal gap only, not a real display deadline or model PTS.
inline constexpr uint64_t composite_reduced_max_gap_ns=100000000;
inline bool composite_later(CompositeGpuCopyStamp a,CompositeGpuCopyStamp b) noexcept {
    return composite_same_domain(a,b)&&b.commit>a.commit&&b.ready_ns>a.ready_ns&&
        b.ready_ns-a.ready_ns<=composite_reduced_max_gap_ns;
}
// No pointers retained. Anchor identifies a private slot whose immutable
// coherent tensor must remain owned until B is retired and checked.
struct CompositeReducedAnchor { size_t slot=0;CompositeGpuCopyStamp stamp{};uint64_t serial=0; };
inline std::optional<uint64_t> composite_reduced_digest(std::span<const uint8_t> bytes) noexcept {
    if(bytes.size()!=rife_capture_bytes)return {};
    uint64_t digest=14695981039346656037ull;
    for(size_t i=0;i<bytes.size();i+=4){
        uint32_t bits=0;std::memcpy(&bits,bytes.data()+i,4);
        if(!rife_capture_word_valid(bits))return {};
        for(size_t j=0;j<4;++j)digest=(digest^bytes[i+j])*1099511628211ull;
    }
    return digest;
}
}
