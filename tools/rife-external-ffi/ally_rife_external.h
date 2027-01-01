#ifndef ALLY_RIFE_EXTERNAL_H
#define ALLY_RIFE_EXTERNAL_H
#include <stddef.h>
#include <stdint.h>
#include <vulkan/vulkan.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct AllyRifeExternal AllyRifeExternal;
typedef struct {
    PFN_vkGetInstanceProcAddr get_instance_proc_addr;
    VkInstance instance;
    VkPhysicalDevice physical;
    VkDevice device;
    VkQueue queue;
    uint32_t family, logical_api_version, drm_modifier_enabled, shader_write_without_format_enabled;
    uint32_t width,height;
} AllyRifeExternalContext;
typedef struct {
    VkDevice device;
    VkQueue queue;
    VkImage image;
    VkImageView view;
    uint32_t family,width,height,format,usage,layout,tiling;
} AllyRifeExternalTarget;
/* Caller-provided exact retained source identity, not a receipt or hardware
   authority mint. Receipt/current validation remains external. */
typedef struct {
    uint64_t generation,pair,first,second;
    uint32_t width,height;
    uint64_t a_pts,b_pts,deadline_ns;
} AllyRifeExternalPair;
typedef struct {
    AllyRifeExternalPair pair;
    const uint8_t *frame_a,*frame_b,*flow,*mask;
    size_t frame_a_bytes,frame_b_bytes,flow_bytes,mask_bytes;
    uint32_t width,height;
} AllyRifeExternalInput;
typedef struct {
    uint64_t owner_id,serial;
    VkCommandBuffer command;
    AllyRifeExternalPair pair;
} AllyRifeExternalTicket;
enum { ALLY_RIFE_EXTERNAL_OK=0, ALLY_RIFE_EXTERNAL_HOLD=1, ALLY_RIFE_EXTERNAL_RECORDED_EXPIRED=2 };
enum { ALLY_RIFE_EXTERNAL_OPTIMAL=0, ALLY_RIFE_EXTERNAL_DRM_LINEAR=1 };
/* Linux x86-64 ABI, explicitly build with Cargo feature neutral-test;
   default build exports nothing. Trusted exact Vulkan loader/handles and validated shader.
   No dlopen, no ownership of caller instance/device/queue/target/command.
   All calls serialized on owner control thread. Pointers are valid and
   aligned; unique output storage does not alias any input or owner. Input
   byte spans immutable throughout record, no pointer retained. `*out` for
   create must be initialized NULL. All other output values written only on
   success (including RECORDED_EXPIRED, which must be reset/retired, not
   submitted). HOLD is not a GPU completion or receipt assertion. */
int ally_rife_external_create(const AllyRifeExternalContext*,const uint32_t*,size_t,AllyRifeExternal**);
int ally_rife_external_record(AllyRifeExternal*,VkCommandBuffer,const AllyRifeExternalTarget*,const AllyRifeExternalInput*,const AllyRifeExternalPair*,AllyRifeExternalTicket*);
int ally_rife_external_outstanding(const AllyRifeExternal*,AllyRifeExternalTicket*);
/* Actual caller-owned completion (or never submitted) AND definitive
   command reset/free/discard are required. No boolean proof mint. */
int ally_rife_external_retire(AllyRifeExternal*,const AllyRifeExternalTicket*);
/* Destroy refuses pending and leaves the sole owner untouched. Quarantine
   consumes only an outstanding owner without Vulkan calls, intentional
   leak; caller must quarantine the actual device/target/loader. */
int ally_rife_external_destroy(AllyRifeExternal**);
int ally_rife_external_quarantine(AllyRifeExternal**);
#ifdef __cplusplus
}
#endif
#endif
