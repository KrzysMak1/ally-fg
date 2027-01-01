#pragma once
#include <vulkan/vulkan.h>
#include <cstdlib>
#include <cstdint>
#include <optional>

namespace allyfg::gamescope_integration {
// No capture/command/pipeline. Only explicit, opt-in per-import evidence.
inline bool raw_image_capability_enabled() noexcept {
    static const bool enabled=[] {
        const char* text=std::getenv("ALLYFG_RAW_IMAGE_CAPABILITY");
        return text&&text[0]=='1'&&text[1]=='\0';
    }();
    return enabled;
}
struct RawSampleCandidate {
    VkImage image;
    VkImageView view;
    VkFormat image_format,view_format;
    VkImageTiling tiling;
    VkImageUsageFlags usage;
    VkComponentMapping components;
    uint64_t modifier; // Explicitly requested, not yet driver-confirmed.
    uint32_t modifier_plane_count;
};
struct RawSampleCapability : RawSampleCandidate {
    VkFormatFeatureFlags features; // Exact raw format + actual modifier only.
};
inline bool identity_components(VkComponentMapping c) noexcept {
    return c.r==VK_COMPONENT_SWIZZLE_IDENTITY&&c.g==VK_COMPONENT_SWIZZLE_IDENTITY&&
           c.b==VK_COMPONENT_SWIZZLE_IDENTITY&&c.a==VK_COMPONENT_SWIZZLE_IDENTITY;
}
inline std::optional<RawSampleCandidate> raw_sample_candidate(bool enabled,bool actual_argb_import,
        std::optional<uint64_t> requested,const VkImageCreateInfo& ci,const VkImageViewCreateInfo& vi,
        VkImage image,VkImageView view) noexcept {
    if(!enabled||!actual_argb_import||!requested||!image||!view||vi.image!=image||
       ci.sType!=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO||vi.sType!=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO||
       ci.tiling!=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT||
       ci.format!=VK_FORMAT_B8G8R8A8_UNORM||vi.format!=ci.format||
       !(ci.usage&VK_IMAGE_USAGE_SAMPLED_BIT)||ci.imageType!=VK_IMAGE_TYPE_2D||
       vi.viewType!=VK_IMAGE_VIEW_TYPE_2D||ci.extent.depth!=1||ci.mipLevels!=1||ci.arrayLayers!=1||
       ci.samples!=VK_SAMPLE_COUNT_1_BIT||vi.pNext||!identity_components(vi.components)||
       vi.subresourceRange.aspectMask!=VK_IMAGE_ASPECT_COLOR_BIT||vi.subresourceRange.baseMipLevel||
       vi.subresourceRange.baseArrayLayer||vi.subresourceRange.levelCount!=1||vi.subresourceRange.layerCount!=1)
        return {};
    // The successful image-create input must contain exactly the explicit
    // modifier create-info, not a modifier list or a failed earlier candidate.
    const auto* node=static_cast<const VkBaseInStructure*>(ci.pNext);
    uint32_t planes=0;
    for(unsigned n=0;node&&n<8;++n,node=node->pNext){
        if(node->sType==VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_LIST_CREATE_INFO_EXT)return {};
        if(node->sType==VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_EXPLICIT_CREATE_INFO_EXT){
            const auto* info=reinterpret_cast<const VkImageDrmFormatModifierExplicitCreateInfoEXT*>(node);
            if(planes||info->drmFormatModifier!=*requested||!info->drmFormatModifierPlaneCount||
               info->drmFormatModifierPlaneCount>4||!info->pPlaneLayouts)return {};
            planes=info->drmFormatModifierPlaneCount;
        }
    }
    if(node||!planes)return {};
    return RawSampleCandidate{image,view,ci.format,vi.format,ci.tiling,ci.usage,vi.components,*requested,planes};
}
// The cached table maps actual VkFormat to its individual DRM modifiers.
// find()/read only; never operator[] (which inserts missing entries).
template<class ModifierTable>
inline std::optional<RawSampleCapability> qualify_raw_sample(const std::optional<RawSampleCandidate>& candidate,
        PFN_vkGetImageDrmFormatModifierPropertiesEXT query,VkDevice device,const ModifierTable& table) noexcept {
    if(!candidate||!query||!device)return {};
    VkImageDrmFormatModifierPropertiesEXT actual{};
    actual.sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_PROPERTIES_EXT;
    actual.drmFormatModifier=~candidate->modifier; // Require an actual output, even for modifier zero.
    if(query(device,candidate->image,&actual)!=VK_SUCCESS||actual.drmFormatModifier!=candidate->modifier)return {};
    const auto f=table.find(candidate->view_format);
    if(f==table.end())return {};
    const auto m=f->second.find(actual.drmFormatModifier);
    if(m==f->second.end()||m->second.drmFormatModifier!=actual.drmFormatModifier||
       m->second.drmFormatModifierPlaneCount!=candidate->modifier_plane_count)return {};
    const auto features=m->second.drmFormatModifierTilingFeatures;
    constexpr VkFormatFeatureFlags needed=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    if((features&needed)!=needed)return {};
    return RawSampleCapability{*candidate,features};
}
}
