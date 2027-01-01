#pragma once
#include <cstdint>

namespace allyfg::gamescope_integration {
// Exact shader profile of tools/rife-vulkan-input/rife_input.comp.
// Not interchangeable with the original DualPyr packed BGRA8 filter.
inline constexpr uint64_t rife_capture_bytes=384ull*256ull*3ull*4ull;
inline constexpr uint32_t rife_capture_local_size=16;
inline constexpr uint32_t rife_capture_groups_x=384/rife_capture_local_size;
inline constexpr uint32_t rife_capture_groups_y=256/rife_capture_local_size;
static_assert(rife_capture_bytes==1179648&&rife_capture_groups_x==24&&rife_capture_groups_y==16);
// Inspect IEEE binary32 bits instead of floating-point isfinite, which
// would not be a valid guard with the actual stock -ffast-math flags.
inline constexpr bool rife_capture_word_valid(uint32_t bits) noexcept {
    return (bits&0x80000000u)?bits==0x80000000u:bits<=0x3f800000u;
}
}
