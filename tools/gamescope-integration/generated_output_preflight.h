#ifndef ALLY_GENERATED_OUTPUT_PREFLIGHT_H
#define ALLY_GENERATED_OUTPUT_PREFLIGHT_H
#include <stdint.h>
#include <vulkan/vulkan.h>

/* Read-only candidate for a dedicated ARGB8888 raw UNORM image with the
 * pinned stock output usages. Modifier 0 is explicitly DRM_FORMAT_MOD_LINEAR,
 * not VK_IMAGE_TILING_LINEAR or implicit/INVALID. No fallback or create. */
#define ALLY_OUTPUT_USAGE (VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_SAMPLED_BIT)
#define ALLY_OUTPUT_FEATURES (VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT)
typedef enum {
    ALLY_OUTPUT_QUERY_ONLY,
    ALLY_OUTPUT_ARGUMENT_HOLD,
    ALLY_OUTPUT_EXTENSION_HOLD,
    ALLY_OUTPUT_MODIFIER_HOLD,
    ALLY_OUTPUT_IMAGE_HOLD,
    ALLY_OUTPUT_EXPORT_HOLD,
} AllyOutputResult;

/* ext_ok means physical advertisement of the modifier + external memory
 * DMA-BUF/FD extensions, not logical enablement or parent-device identity.
 * Both functions MUST belong to the same instance and physical device. */
static inline AllyOutputResult ally_output_preflight(
    VkPhysicalDevice gpu, PFN_vkGetPhysicalDeviceFormatProperties2 formats,
    PFN_vkGetPhysicalDeviceImageFormatProperties2 image,
    uint32_t width, uint32_t height, int ext_ok)
{
    if (!gpu || !formats || !image || !width || !height ||
        width > 4096 || height > 4096)
        return ALLY_OUTPUT_ARGUMENT_HOLD;
    if (!ext_ok) return ALLY_OUTPUT_EXTENSION_HOLD;

    VkDrmFormatModifierPropertiesEXT entries[128] = {0};
    VkDrmFormatModifierPropertiesListEXT list = {
        .sType = VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT
    };
    VkFormatProperties2 props = { .sType = VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2, .pNext = &list };
    formats(gpu, VK_FORMAT_B8G8R8A8_UNORM, &props);
    const uint32_t count = list.drmFormatModifierCount;
    if (!count || count > 128) return ALLY_OUTPUT_MODIFIER_HOLD;
    list.pDrmFormatModifierProperties = entries;
    formats(gpu, VK_FORMAT_B8G8R8A8_UNORM, &props);
    if (list.drmFormatModifierCount != count)
        return ALLY_OUTPUT_MODIFIER_HOLD;
    /* Only the exact modifier, never aggregate tiling feature bits. */
    unsigned matches = 0;
    for (uint32_t i=0; i<count; ++i) {
        const VkDrmFormatModifierPropertiesEXT *p = &entries[i];
        if (p->drmFormatModifier != 0) continue;
        ++matches;
        if (p->drmFormatModifierPlaneCount != 1 ||
            (p->drmFormatModifierTilingFeatures & ALLY_OUTPUT_FEATURES) != ALLY_OUTPUT_FEATURES)
            return ALLY_OUTPUT_MODIFIER_HOLD;
    }
    if (matches != 1) return ALLY_OUTPUT_MODIFIER_HOLD;

    const VkPhysicalDeviceImageDrmFormatModifierInfoEXT modifier = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_DRM_FORMAT_MODIFIER_INFO_EXT,
        .drmFormatModifier = 0, .sharingMode = VK_SHARING_MODE_EXCLUSIVE
    };
    const VkPhysicalDeviceExternalImageFormatInfo external = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO,
        .pNext = &modifier, .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT
    };
    const VkFormat views[] = { VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_B8G8R8A8_SRGB };
    const VkImageFormatListCreateInfo view_list = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO,
        .pNext = &external, .viewFormatCount = 2, .pViewFormats = views
    };
    const VkPhysicalDeviceImageFormatInfo2 info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2, .pNext = &view_list,
        .format = views[0], .type = VK_IMAGE_TYPE_2D,
        .tiling = VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,
        .usage = ALLY_OUTPUT_USAGE, .flags = VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT
    };
    VkExternalImageFormatProperties out = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_IMAGE_FORMAT_PROPERTIES
    };
    VkImageFormatProperties2 ip = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2, .pNext = &out
    };
    if (image(gpu, &info, &ip) != VK_SUCCESS) return ALLY_OUTPUT_IMAGE_HOLD;
    const VkImageFormatProperties *p = &ip.imageFormatProperties;
    if (p->maxExtent.width < width || p->maxExtent.height < height ||
        p->maxExtent.depth < 1 || p->maxMipLevels < 1 || p->maxArrayLayers < 1 ||
        !(p->sampleCounts & VK_SAMPLE_COUNT_1_BIT) ||
        p->maxResourceSize < (VkDeviceSize)width*height*4)
        return ALLY_OUTPUT_IMAGE_HOLD;
    const VkExternalMemoryProperties *e = &out.externalMemoryProperties;
    if (!(e->externalMemoryFeatures & VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT) ||
        !(e->compatibleHandleTypes & VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT))
        return ALLY_OUTPUT_EXPORT_HOLD;

    /* An advertised capability is never permission to allocate/import,
     * schedule or present. Dedicated allocation is required regardless of
     * DEDICATED_ONLY; actual size, memory type, image modifier/layout,
     * device identity and host import must still be observed. */
    return ALLY_OUTPUT_QUERY_ONLY;
}

static inline const char *ally_output_result_name(AllyOutputResult result)
{
    switch (result) {
    case ALLY_OUTPUT_QUERY_ONLY: return "query-only";
    case ALLY_OUTPUT_ARGUMENT_HOLD: return "argument-hold";
    case ALLY_OUTPUT_EXTENSION_HOLD: return "extension-hold";
    case ALLY_OUTPUT_MODIFIER_HOLD: return "modifier-hold";
    case ALLY_OUTPUT_IMAGE_HOLD: return "image-hold";
    case ALLY_OUTPUT_EXPORT_HOLD: return "export-hold";
    }
    return "unknown-hold";
}
#endif
