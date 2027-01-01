#ifndef ALLY_DEDICATED_OUTPUT_ALLOCATOR_H
#define ALLY_DEDICATED_OUTPUT_ALLOCATOR_H
#include <stdint.h>
#include <vulkan/vulkan.h>
#ifdef __cplusplus
extern "C" {
#endif

#define ALLY_OUTPUT_ARGB8888 UINT32_C(0x34325241)
#define ALLY_OUTPUT_REQUIRED_LOGICAL_EXTENSIONS UINT32_C(7)
#define ALLY_OUTPUT_MAX_ALLOCATION (UINT64_C(128)*1024*1024)

typedef struct {
    PFN_vkEnumerateDeviceExtensionProperties enumerate_extensions;
    PFN_vkGetPhysicalDeviceProperties2 properties;
    PFN_vkGetPhysicalDeviceFormatProperties2 formats;
    PFN_vkGetPhysicalDeviceImageFormatProperties2 query_image;
    PFN_vkGetPhysicalDeviceMemoryProperties memory_properties;
    PFN_vkCreateImage create_image;
    PFN_vkDestroyImage destroy_image;
    PFN_vkGetImageDrmFormatModifierPropertiesEXT modifier;
    PFN_vkGetImageMemoryRequirements2 requirements;
    PFN_vkAllocateMemory allocate;
    PFN_vkFreeMemory free_memory;
    PFN_vkBindImageMemory bind;
    PFN_vkGetImageSubresourceLayout layout;
    PFN_vkCreateImageView create_view;
    PFN_vkDestroyImageView destroy_view;
    PFN_vkGetMemoryFdKHR get_fd;
} AllyOutputDispatch;
typedef struct { uint32_t major,minor; } AllyDrmNode;
typedef struct {
    /* Trusted future control adapter, never deserialized or user flags:
       handles must be the same physical/logical pair at device creation. */
    VkPhysicalDevice physical;
    VkDevice logical;
    uint8_t device_uuid[VK_UUID_SIZE];
    uint64_t connection_epoch,feedback_serial;
    uint32_t drm_format;
    uint64_t modifier;
    AllyDrmNode main_node,target_node;
    uint32_t logical_api_version;
    /* bits 0/1/2 = modifier, external_dma_buf, external_memory_fd
       actually enabled on THIS device at creation, not merely advertised. */
    uint32_t enabled_external_extensions;
} AllyOutputEvidence;
typedef struct {
    VkDevice device;
    VkImage image;
    VkDeviceMemory memory;
    VkImageView raw_view;
    int fd;
    uint32_t width,height,offset,stride;
    uint64_t allocation_bytes,connection_epoch,feedback_serial;
} AllyDedicatedOutput;
static inline AllyDedicatedOutput ally_output_empty(void)
{
#ifdef __cplusplus
    AllyDedicatedOutput x={};
#else
    AllyDedicatedOutput x={0};
#endif
    x.fd=-1;return x;
}
#define ALLY_DEDICATED_OUTPUT_EMPTY ally_output_empty()

typedef enum {
    ALLY_ALLOCATED_UNSUBMITTED,
    ALLY_ALLOC_ARGUMENT_HOLD, ALLY_ALLOC_EVIDENCE_HOLD, ALLY_ALLOC_PHYSICAL_HOLD,
    ALLY_ALLOC_QUERY_HOLD, ALLY_ALLOC_IMAGE_HOLD, ALLY_ALLOC_MODIFIER_HOLD,
    ALLY_ALLOC_MEMORY_TYPE_HOLD, ALLY_ALLOC_MEMORY_HOLD, ALLY_ALLOC_BIND_HOLD,
    ALLY_ALLOC_LAYOUT_HOLD, ALLY_ALLOC_VIEW_HOLD, ALLY_ALLOC_EXPORT_HOLD,
    ALLY_ALLOC_RIFE_FEATURE_HOLD,
} AllyAllocationResult;

/* Read-only physical identity check usable by the software probe; does not
   prove a logical-device pairing, a host tranche, or allocate any resource. */
int ally_output_physical_identity(const AllyOutputDispatch *d,VkPhysicalDevice gpu,
                                  uint8_t uuid[VK_UUID_SIZE],AllyDrmNode *primary,
                                  int *has_primary,AllyDrmNode *render);

/* Empty output required. No command recording, queue submit or wire handoff.
   Exact current feedback serial/connection epoch must be supplied separately
   by the serialized control owner. No stock BInit or ring usage. */
AllyAllocationResult ally_output_allocate_unsubmitted(const AllyOutputDispatch *d,
    const AllyOutputEvidence *e,uint64_t current_epoch,uint64_t current_feedback,
    uint32_t width,uint32_t height,AllyDedicatedOutput *out);

/* Additional trusted actual logical-device creation evidence. The function
   pointer must belong to the same instance and physical device. This is not
   inferred from the physical feature or passed as an untrusted CLI flag. */
typedef struct {
    PFN_vkGetPhysicalDeviceFeatures get_features;
    VkBool32 shader_write_without_format_enabled;
} AllyRifeOutputFeatures;
/* Read-only exact modifier feature2 gate, not logical enablement, device
   identity, feedback authority or allocation permission. Vulkan 1.3 only. */
int ally_output_rife_feature_preflight(const AllyOutputDispatch *d,
    PFN_vkGetPhysicalDeviceFeatures get_features,VkPhysicalDevice physical,
    int modifier_extensions_advertised);
/* Explicit opt-in; the ordinary allocator never requires this feature.
   Same current owner/device/feedback/extent/cleanup rules as ordinary. */
AllyAllocationResult ally_output_allocate_rife_unsubmitted(const AllyOutputDispatch *d,
    const AllyOutputEvidence *e,const AllyRifeOutputFeatures *rife,uint64_t current_epoch,
    uint64_t current_feedback,uint32_t width,uint32_t height,AllyDedicatedOutput *out);

/* Sole owner, never submitted nor attached. Do NOT call after GPU or host
   handoff unless separate retirement has been proved by the real owner.
   Do not copy the handle struct; transfer ownership explicitly. */
int ally_output_destroy_unsubmitted(const AllyOutputDispatch *d,AllyDedicatedOutput *out);
#ifdef __cplusplus
}
#endif
#endif
