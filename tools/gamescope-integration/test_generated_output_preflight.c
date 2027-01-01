#include "generated_output_preflight.h"
#include <assert.h>

static int mode, calls;
static VKAPI_ATTR void VKAPI_CALL formats(VkPhysicalDevice gpu, VkFormat f, VkFormatProperties2 *props)
{
    assert(gpu && f == VK_FORMAT_B8G8R8A8_UNORM);
    VkDrmFormatModifierPropertiesListEXT *list = props->pNext;
    assert(list->sType == VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT);
    ++calls;
    if (!list->pDrmFormatModifierProperties) {
        list->drmFormatModifierCount = mode == 1 ? 129 : 2;
        return;
    }
    assert(list->drmFormatModifierCount == 2);
    list->pDrmFormatModifierProperties[0] = (VkDrmFormatModifierPropertiesEXT){
        .drmFormatModifier = 123, .drmFormatModifierPlaneCount = 1,
        .drmFormatModifierTilingFeatures = ALLY_OUTPUT_FEATURES };
    list->pDrmFormatModifierProperties[1] = (VkDrmFormatModifierPropertiesEXT){
        .drmFormatModifier = mode == 2 ? 456 : 0,
        .drmFormatModifierPlaneCount = mode == 3 ? 2 : 1,
        .drmFormatModifierTilingFeatures = mode == 4 ? VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT : ALLY_OUTPUT_FEATURES };
    if (mode == 5) list->drmFormatModifierCount = 1;
    if (mode == 10) list->pDrmFormatModifierProperties[0].drmFormatModifier = 0;
}
static VKAPI_ATTR VkResult VKAPI_CALL image(VkPhysicalDevice gpu, const VkPhysicalDeviceImageFormatInfo2 *info,
                                          VkImageFormatProperties2 *props)
{
    ++calls;
    assert(gpu && info->format == VK_FORMAT_B8G8R8A8_UNORM);
    assert(info->type == VK_IMAGE_TYPE_2D && info->tiling == VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT);
    assert(info->usage == ALLY_OUTPUT_USAGE && info->flags == VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT);
    const VkImageFormatListCreateInfo *views = info->pNext;
    assert(views->sType == VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO && views->viewFormatCount == 2);
    assert(views->pViewFormats[0] == VK_FORMAT_B8G8R8A8_UNORM && views->pViewFormats[1] == VK_FORMAT_B8G8R8A8_SRGB);
    const VkPhysicalDeviceExternalImageFormatInfo *external = views->pNext;
    assert(external->handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    const VkPhysicalDeviceImageDrmFormatModifierInfoEXT *modifier = external->pNext;
    assert(modifier->drmFormatModifier == 0 && modifier->sharingMode == VK_SHARING_MODE_EXCLUSIVE && !modifier->pNext);
    if (mode == 6) return VK_ERROR_FORMAT_NOT_SUPPORTED;
    props->imageFormatProperties = (VkImageFormatProperties){
        .maxExtent = {mode == 7 ? 1279u : 4096u,4096,1}, .maxMipLevels = 1,
        .maxArrayLayers = 1, .sampleCounts = VK_SAMPLE_COUNT_1_BIT, .maxResourceSize = 128u*1024u*1024u };
    VkExternalImageFormatProperties *out = props->pNext;
    out->externalMemoryProperties = (VkExternalMemoryProperties){
        .externalMemoryFeatures = mode == 8 ? VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT : VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT,
        .compatibleHandleTypes = mode == 9 ? VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT : VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT };
    return VK_SUCCESS;
}
int main(void)
{
    VkPhysicalDevice gpu = (VkPhysicalDevice)(uintptr_t)1;
    assert(ally_output_preflight(gpu, formats, image, 1280,720,0) == ALLY_OUTPUT_EXTENSION_HOLD);
    assert(calls == 0);
    assert(ally_output_preflight(gpu, formats, image, 0,720,1) == ALLY_OUTPUT_ARGUMENT_HOLD);
    assert(calls == 0);
    for (mode=0; mode<=10; ++mode) {
        calls=0;
        AllyOutputResult expected[] = {
            ALLY_OUTPUT_QUERY_ONLY, ALLY_OUTPUT_MODIFIER_HOLD, ALLY_OUTPUT_MODIFIER_HOLD,
            ALLY_OUTPUT_MODIFIER_HOLD, ALLY_OUTPUT_MODIFIER_HOLD, ALLY_OUTPUT_MODIFIER_HOLD,
            ALLY_OUTPUT_IMAGE_HOLD, ALLY_OUTPUT_IMAGE_HOLD, ALLY_OUTPUT_EXPORT_HOLD,
            ALLY_OUTPUT_EXPORT_HOLD, ALLY_OUTPUT_MODIFIER_HOLD
        };
        assert(ally_output_preflight(gpu, formats,image,1280,720,1) == expected[mode]);
        assert(calls == (mode==1 ? 1 : mode==0 || (mode>=6 && mode<=9) ? 3 : 2));
    }
}
