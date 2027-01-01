#include "dedicated_output_allocator.h"
#include "generated_output_preflight.h"
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int has_extension(const VkExtensionProperties *props,uint32_t n,const char *name)
{
    for(uint32_t i=0;i<n;++i)
        if(!strncmp(props[i].extensionName,name,VK_MAX_EXTENSION_NAME_SIZE))return 1;
    return 0;
}
static int node_valid(int64_t major,int64_t minor)
{return major>0 && major<=UINT32_MAX && minor>=0 && minor<=UINT32_MAX;}
static int node_equal(AllyDrmNode a,AllyDrmNode b)
{return a.major==b.major && a.minor==b.minor;}
int ally_output_physical_identity(const AllyOutputDispatch *d,VkPhysicalDevice gpu,
                                  uint8_t uuid[VK_UUID_SIZE],AllyDrmNode *primary,
                                  int *has_primary,AllyDrmNode *render)
{
    if(!d||!d->enumerate_extensions||!d->properties||!gpu||!uuid||!primary||!has_primary||!render)
        return 0;
    memset(uuid,0,VK_UUID_SIZE);*primary=(AllyDrmNode){0};*has_primary=0;*render=(AllyDrmNode){0};
    uint32_t n=0;
    VkExtensionProperties props[256]={0};
    if(d->enumerate_extensions(gpu,NULL,&n,NULL)!=VK_SUCCESS||!n||n>256)return 0;
    const uint32_t count=n;
    if(d->enumerate_extensions(gpu,NULL,&n,props)!=VK_SUCCESS||n!=count)return 0;
    if(!has_extension(props,n,VK_EXT_PHYSICAL_DEVICE_DRM_EXTENSION_NAME)||
       !has_extension(props,n,VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME)||
       !has_extension(props,n,VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME)||
       !has_extension(props,n,VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME))return 0;
    VkPhysicalDeviceDrmPropertiesEXT drm={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRM_PROPERTIES_EXT};
    VkPhysicalDeviceIDProperties id={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES,.pNext=&drm};
    VkPhysicalDeviceProperties2 p={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,.pNext=&id};
    d->properties(gpu,&p);
    if(p.properties.apiVersion<VK_API_VERSION_1_2||
       (p.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU&&
        p.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU)||
       !drm.hasRender||!node_valid(drm.renderMajor,drm.renderMinor)||
       (drm.hasPrimary&&!node_valid(drm.primaryMajor,drm.primaryMinor)))return 0;
    unsigned nonzero=0;for(unsigned i=0;i<VK_UUID_SIZE;++i)nonzero|=id.deviceUUID[i];
    if(!nonzero)return 0;
    memcpy(uuid,id.deviceUUID,VK_UUID_SIZE);
    *render=(AllyDrmNode){(uint32_t)drm.renderMajor,(uint32_t)drm.renderMinor};
    if(drm.hasPrimary){*primary=(AllyDrmNode){(uint32_t)drm.primaryMajor,(uint32_t)drm.primaryMinor};*has_primary=1;}
    return 1;
}

static int complete_dispatch(const AllyOutputDispatch *d)
{
    return d&&d->enumerate_extensions&&d->properties&&d->formats&&d->query_image&&
        d->memory_properties&&d->create_image&&d->destroy_image&&d->modifier&&d->requirements&&
        d->allocate&&d->free_memory&&d->bind&&d->layout&&d->create_view&&d->destroy_view&&d->get_fd;
}
static int empty(const AllyDedicatedOutput *out)
{
    return out&&out->fd==-1&&!out->device&&!out->image&&!out->memory&&!out->raw_view&&
        !out->width&&!out->height&&!out->offset&&!out->stride&&!out->allocation_bytes&&
        !out->connection_epoch&&!out->feedback_serial;
}
static void cleanup(const AllyOutputDispatch *d,AllyDedicatedOutput *x)
{
    if(x->fd>=0)close(x->fd);
    if(x->raw_view)d->destroy_view(x->device,x->raw_view,NULL);
    if(x->image)d->destroy_image(x->device,x->image,NULL);
    if(x->memory)d->free_memory(x->device,x->memory,NULL);
    *x=ALLY_DEDICATED_OUTPUT_EMPTY;
}
int ally_output_destroy_unsubmitted(const AllyOutputDispatch *d,AllyDedicatedOutput *out)
{
    if(!complete_dispatch(d)||!out||!out->device||!out->image||!out->memory||
       !out->raw_view||out->fd<0)return 0;
    cleanup(d,out);return 1;
}
int ally_output_rife_feature_preflight(const AllyOutputDispatch *d,
    PFN_vkGetPhysicalDeviceFeatures get_features,VkPhysicalDevice physical,
    int modifier_extensions_advertised)
{
    if(!d||!d->properties||!d->formats||!get_features||!physical||!modifier_extensions_advertised)
        return 0;
    VkPhysicalDeviceProperties2 properties={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    d->properties(physical,&properties);
    if(properties.properties.apiVersion<VK_API_VERSION_1_3||
       (properties.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU&&
        properties.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU))return 0;
    VkPhysicalDeviceFeatures features={0};get_features(physical,&features);
    if(features.shaderStorageImageWriteWithoutFormat!=VK_TRUE)return 0;
    VkDrmFormatModifierPropertiesList2EXT list={.sType=VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_2_EXT};
    VkFormatProperties3 p3={.sType=VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3,.pNext=&list};
    VkFormatProperties2 p2={.sType=VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2,.pNext=&p3};
    d->formats(physical,VK_FORMAT_B8G8R8A8_UNORM,&p2);
    uint32_t count=list.drmFormatModifierCount;
    VkDrmFormatModifierProperties2EXT entries[129]={0};
    if(!count||count>128)return 0;
    /* The second query reports the number written, not the full count if
       its capacity truncates growth. Always provide one sentinel beyond
       the admitted maximum, then require exactly the first count. */
    list.drmFormatModifierCount=129;
    list.pDrmFormatModifierProperties=entries;
    d->formats(physical,VK_FORMAT_B8G8R8A8_UNORM,&p2);
    if(list.drmFormatModifierCount!=count)return 0;
    const VkFormatFeatureFlags2 required=VK_FORMAT_FEATURE_2_STORAGE_IMAGE_BIT|
        VK_FORMAT_FEATURE_2_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_2_SAMPLED_IMAGE_BIT|
        VK_FORMAT_FEATURE_2_STORAGE_WRITE_WITHOUT_FORMAT_BIT;
    unsigned matches=0;
    for(uint32_t n=0;n<count;++n){
        const VkDrmFormatModifierProperties2EXT *entry=&entries[n];
        if(entry->drmFormatModifier!=0)continue;
        ++matches;
        if(entry->drmFormatModifierPlaneCount!=1||
           (entry->drmFormatModifierTilingFeatures&required)!=required)return 0;
    }
    /* Neither p3.optimalTilingFeatures nor another modifier is authority
       for explicit linear modifier 0, even when the ordinary query passed. */
    return matches==1;
}
static AllyAllocationResult allocate_impl(const AllyOutputDispatch *d,
    const AllyOutputEvidence *e,const AllyRifeOutputFeatures *rife,int require_rife,
    uint64_t current_epoch,uint64_t current_feedback,
    uint32_t width,uint32_t height,AllyDedicatedOutput *out)
{
    if(!complete_dispatch(d)||!empty(out)||!width||!height||width>4096||height>4096)
        return ALLY_ALLOC_ARGUMENT_HOLD;
    if(!e||!e->physical||!e->logical||!current_epoch||!current_feedback||
       e->connection_epoch!=current_epoch||e->feedback_serial!=current_feedback||
       e->drm_format!=ALLY_OUTPUT_ARGB8888||e->modifier!=0||
       e->logical_api_version<VK_API_VERSION_1_2||
       (e->enabled_external_extensions&ALLY_OUTPUT_REQUIRED_LOGICAL_EXTENSIONS)!=ALLY_OUTPUT_REQUIRED_LOGICAL_EXTENSIONS)
        return ALLY_ALLOC_EVIDENCE_HOLD;
    uint8_t uuid[VK_UUID_SIZE];AllyDrmNode primary,render;int has_primary;
    if(!ally_output_physical_identity(d,e->physical,uuid,&primary,&has_primary,&render))
        return ALLY_ALLOC_PHYSICAL_HOLD;
    if(memcmp(uuid,e->device_uuid,VK_UUID_SIZE)||
       (!node_equal(e->main_node,render)&&!(has_primary&&node_equal(e->main_node,primary)))||
       (!node_equal(e->target_node,render)&&!(has_primary&&node_equal(e->target_node,primary))))
        return ALLY_ALLOC_EVIDENCE_HOLD;
    if(ally_output_preflight(e->physical,d->formats,d->query_image,width,height,1)!=ALLY_OUTPUT_QUERY_ONLY)
        return ALLY_ALLOC_QUERY_HOLD;
    if(require_rife&&(!rife||!rife->get_features||rife->shader_write_without_format_enabled!=VK_TRUE||
       e->logical_api_version<VK_API_VERSION_1_3||
       !ally_output_rife_feature_preflight(d,rife->get_features,e->physical,1)))
        return ALLY_ALLOC_RIFE_FEATURE_HOLD;

    AllyDedicatedOutput x=ALLY_DEDICATED_OUTPUT_EMPTY;
    x.device=e->logical;x.width=width;x.height=height;x.connection_epoch=current_epoch;x.feedback_serial=current_feedback;
    AllyAllocationResult result=ALLY_ALLOC_IMAGE_HOLD;
    const uint64_t linear_modifier=0;
    const VkImageDrmFormatModifierListCreateInfoEXT modifiers={
        .sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_LIST_CREATE_INFO_EXT,
        .drmFormatModifierCount=1,.pDrmFormatModifiers=&linear_modifier};
    const VkExternalMemoryImageCreateInfo external={.sType=VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO,
        .pNext=&modifiers,.handleTypes=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    const VkFormat formats[]={VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_SRGB};
    const VkImageFormatListCreateInfo list={.sType=VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO,
        .pNext=&external,.viewFormatCount=2,.pViewFormats=formats};
    const VkImageCreateInfo info={.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.pNext=&list,
        .flags=VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT,.imageType=VK_IMAGE_TYPE_2D,.format=formats[0],
        .extent={width,height,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,
        .tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,.usage=ALLY_OUTPUT_USAGE,
        .sharingMode=VK_SHARING_MODE_EXCLUSIVE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};
    VkImage image=VK_NULL_HANDLE;
    if(d->create_image(x.device,&info,NULL,&image)!=VK_SUCCESS||!image)goto fail;
    x.image=image;
    result=ALLY_ALLOC_MODIFIER_HOLD;
    VkImageDrmFormatModifierPropertiesEXT modifier={.sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_PROPERTIES_EXT};
    if(d->modifier(x.device,x.image,&modifier)!=VK_SUCCESS||modifier.drmFormatModifier!=linear_modifier)goto fail;

    result=ALLY_ALLOC_MEMORY_TYPE_HOLD;
    VkMemoryDedicatedRequirements dedicated={.sType=VK_STRUCTURE_TYPE_MEMORY_DEDICATED_REQUIREMENTS};
    VkMemoryRequirements2 req={.sType=VK_STRUCTURE_TYPE_MEMORY_REQUIREMENTS_2,.pNext=&dedicated};
    const VkImageMemoryRequirementsInfo2 ri={.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_REQUIREMENTS_INFO_2,.image=x.image};
    d->requirements(x.device,&ri,&req);
    const VkMemoryRequirements *r=&req.memoryRequirements;
    if(r->size<(uint64_t)width*height*4||r->size>ALLY_OUTPUT_MAX_ALLOCATION||
       !r->alignment||(r->alignment&(r->alignment-1))||!r->memoryTypeBits)goto fail;
    VkPhysicalDeviceMemoryProperties mp={0};d->memory_properties(e->physical,&mp);
    if(!mp.memoryTypeCount||mp.memoryTypeCount>VK_MAX_MEMORY_TYPES||
       !mp.memoryHeapCount||mp.memoryHeapCount>VK_MAX_MEMORY_HEAPS)goto fail;
    uint32_t type=UINT32_MAX;
    for(uint32_t i=0;i<mp.memoryTypeCount;++i){
        VkMemoryType t=mp.memoryTypes[i];
        if((r->memoryTypeBits&(UINT32_C(1)<<i))&&t.heapIndex<mp.memoryHeapCount&&
           (t.propertyFlags&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)&&
           !(t.propertyFlags&(VK_MEMORY_PROPERTY_PROTECTED_BIT|VK_MEMORY_PROPERTY_LAZILY_ALLOCATED_BIT))&&
           mp.memoryHeaps[t.heapIndex].size>=r->size){type=i;break;}
    }
    if(type==UINT32_MAX)goto fail;
    result=ALLY_ALLOC_MEMORY_HOLD;
    const VkExportMemoryAllocateInfo export_info={.sType=VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO,
        .handleTypes=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    const VkMemoryDedicatedAllocateInfo dedicated_info={.sType=VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO,
        .pNext=&export_info,.image=x.image};
    const VkMemoryAllocateInfo allocate_info={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .pNext=&dedicated_info,.allocationSize=r->size,.memoryTypeIndex=type};
    VkDeviceMemory memory=VK_NULL_HANDLE;
    if(d->allocate(x.device,&allocate_info,NULL,&memory)!=VK_SUCCESS||!memory)goto fail;
    x.memory=memory;x.allocation_bytes=r->size;
    result=ALLY_ALLOC_BIND_HOLD;
    if(d->bind(x.device,x.image,x.memory,0)!=VK_SUCCESS)goto fail;

    result=ALLY_ALLOC_LAYOUT_HOLD;
    const VkImageSubresource sub={.aspectMask=VK_IMAGE_ASPECT_MEMORY_PLANE_0_BIT_EXT};
    VkSubresourceLayout layout={0};d->layout(x.device,x.image,&sub,&layout);
    if(layout.offset>UINT32_MAX||layout.rowPitch>UINT32_MAX||
       (layout.offset&3)||(layout.rowPitch&3)||layout.rowPitch<(uint64_t)width*4||
       layout.size<layout.rowPitch*height||layout.offset>x.allocation_bytes||
       layout.size>x.allocation_bytes-layout.offset)goto fail;
    x.offset=(uint32_t)layout.offset;x.stride=(uint32_t)layout.rowPitch;
    result=ALLY_ALLOC_VIEW_HOLD;
    const VkImageViewCreateInfo vi={.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image=x.image,.viewType=VK_IMAGE_VIEW_TYPE_2D,.format=formats[0],
        .components={VK_COMPONENT_SWIZZLE_IDENTITY,VK_COMPONENT_SWIZZLE_IDENTITY,
            VK_COMPONENT_SWIZZLE_IDENTITY,VK_COMPONENT_SWIZZLE_IDENTITY},
        .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    VkImageView view=VK_NULL_HANDLE;
    if(d->create_view(x.device,&vi,NULL,&view)!=VK_SUCCESS||!view)goto fail;
    x.raw_view=view;
    result=ALLY_ALLOC_EXPORT_HOLD;
    const VkMemoryGetFdInfoKHR fi={.sType=VK_STRUCTURE_TYPE_MEMORY_GET_FD_INFO_KHR,
        .memory=x.memory,.handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    int fd=-1;
    if(d->get_fd(x.device,&fi,&fd)!=VK_SUCCESS||fd<0)goto fail;
    x.fd=fd; /* Adopt immediately only on successful Vulkan export. */
    int flags=fcntl(fd,F_GETFD);struct stat st;
    if(flags<0||(!(flags&FD_CLOEXEC)&&fcntl(fd,F_SETFD,flags|FD_CLOEXEC)<0)||
       fstat(fd,&st)<0||st.st_size<0||(uint64_t)st.st_size<x.allocation_bytes)goto fail;
    *out=x;return ALLY_ALLOCATED_UNSUBMITTED;
fail:
    cleanup(d,&x);return result;
}

AllyAllocationResult ally_output_allocate_unsubmitted(const AllyOutputDispatch *d,
    const AllyOutputEvidence *e,uint64_t current_epoch,uint64_t current_feedback,
    uint32_t width,uint32_t height,AllyDedicatedOutput *out)
{
    return allocate_impl(d,e,NULL,0,current_epoch,current_feedback,width,height,out);
}
AllyAllocationResult ally_output_allocate_rife_unsubmitted(const AllyOutputDispatch *d,
    const AllyOutputEvidence *e,const AllyRifeOutputFeatures *rife,uint64_t current_epoch,
    uint64_t current_feedback,uint32_t width,uint32_t height,AllyDedicatedOutput *out)
{
    return allocate_impl(d,e,rife,1,current_epoch,current_feedback,width,height,out);
}
