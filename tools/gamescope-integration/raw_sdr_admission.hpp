#pragma once
#include <vulkan/vulkan.h>
#include <optional>
#include <cstdint>

namespace allyfg::gamescope_integration {
// This records the original selected commit's color declaration, not a
// compositor view enum, and not a claim about a client's physical color.
enum class RawColorOrigin : uint8_t { Unset, StockDefault, Swapchain };
struct RawSdrEvidence {
    VkColorSpaceKHR source=VK_COLOR_SPACE_MAX_ENUM_KHR;
    RawColorOrigin origin=RawColorOrigin::Unset;
    bool hdr_metadata=false;
};
inline RawSdrEvidence raw_source_color(std::optional<VkColorSpaceKHR> declared,bool hdr_metadata) noexcept {
    return {declared.value_or(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR),
            declared?RawColorOrigin::Swapchain:RawColorOrigin::StockDefault,hdr_metadata};
}
inline bool raw_sdr_admitted(VkFormat format,bool stock_linear_view,RawSdrEvidence color) noexcept {
    // Pinned stock LINEAR means sampling the sRGB-decoding view of these
    // raw encoded UNORM bytes; it does not mean the bytes are linear RGB.
    return format==VK_FORMAT_B8G8R8A8_UNORM&&stock_linear_view&&!color.hdr_metadata&&
           (color.origin==RawColorOrigin::StockDefault||color.origin==RawColorOrigin::Swapchain)&&
           color.source==VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
}
}
