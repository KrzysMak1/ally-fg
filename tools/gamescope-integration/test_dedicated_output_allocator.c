#define _GNU_SOURCE
#include "dedicated_output_allocator.h"
#include "generated_output_preflight.h"
#include <assert.h>
#include <string.h>
#include <sys/mman.h>
#include <fcntl.h>
#include <unistd.h>

static int fault,creates,images,memory,views,export_calls,export_fd=-1,stage;
static VkPhysicalDevice gpu=(VkPhysicalDevice)(uintptr_t)1;
static VkDevice device=(VkDevice)(uintptr_t)2;
static VkImage image=(VkImage)(uintptr_t)3;
static VkDeviceMemory mem=(VkDeviceMemory)(uintptr_t)4;
static VkImageView view=(VkImageView)(uintptr_t)5;

static VKAPI_ATTR VkResult VKAPI_CALL enum_ext(VkPhysicalDevice p,const char *layer,uint32_t *n,VkExtensionProperties *props)
{
    assert(p==gpu&&!layer);
    if(!props){*n=fault==19?257:4;return VK_SUCCESS;}
    const char *names[]={VK_EXT_PHYSICAL_DEVICE_DRM_EXTENSION_NAME,VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME,
        VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME};
    assert(*n==4);
    for(unsigned i=0;i<4;i++) strcpy(props[i].extensionName,names[i]);
    if(fault==1) strcpy(props[0].extensionName,"unrelated");
    return VK_SUCCESS;
}
static VKAPI_ATTR void VKAPI_CALL properties(VkPhysicalDevice p,VkPhysicalDeviceProperties2 *props)
{
    assert(p==gpu);
    props->properties.deviceType=fault==2?VK_PHYSICAL_DEVICE_TYPE_CPU:VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
    props->properties.apiVersion=fault==28?VK_API_VERSION_1_2:VK_API_VERSION_1_3;
    if(!props->pNext)return;
    VkPhysicalDeviceIDProperties *id=props->pNext;
    assert(id->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES);
    memset(id->deviceUUID,9,VK_UUID_SIZE);
    VkPhysicalDeviceDrmPropertiesEXT *drm=id->pNext;
    assert(drm->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRM_PROPERTIES_EXT);
    drm->hasPrimary=VK_TRUE;drm->hasRender=fault==20?VK_FALSE:VK_TRUE;drm->primaryMajor=drm->renderMajor=226;
    drm->primaryMinor=0;drm->renderMinor=fault==3?129:128;
}
static VKAPI_ATTR void VKAPI_CALL formats(VkPhysicalDevice p,VkFormat format,VkFormatProperties2 *props)
{
    assert(p==gpu&&format==VK_FORMAT_B8G8R8A8_UNORM);
    VkDrmFormatModifierPropertiesListEXT *list=props->pNext;
    if(!list->pDrmFormatModifierProperties){list->drmFormatModifierCount=1;return;}
    assert(list->drmFormatModifierCount==1);
    list->pDrmFormatModifierProperties[0]=(VkDrmFormatModifierPropertiesEXT){
        .drmFormatModifier=fault==4?1:0,.drmFormatModifierPlaneCount=1,.drmFormatModifierTilingFeatures=ALLY_OUTPUT_FEATURES};
}
static VKAPI_ATTR VkResult VKAPI_CALL query_image(VkPhysicalDevice p,const VkPhysicalDeviceImageFormatInfo2 *info,VkImageFormatProperties2 *out)
{
    assert(p==gpu&&info->usage==ALLY_OUTPUT_USAGE&&info->tiling==VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT);
    if(fault==5)return VK_ERROR_FORMAT_NOT_SUPPORTED;
    out->imageFormatProperties=(VkImageFormatProperties){{4096,4096,1},1,1,VK_SAMPLE_COUNT_1_BIT,128u*1024u*1024u};
    VkExternalImageFormatProperties *ext=out->pNext;
    ext->externalMemoryProperties=(VkExternalMemoryProperties){VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT,
        0,VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    return VK_SUCCESS;
}
static VKAPI_ATTR VkResult VKAPI_CALL create_image(VkDevice d,const VkImageCreateInfo *info,const VkAllocationCallbacks *a,VkImage *out)
{
    assert(d==device&&!a&&info->format==VK_FORMAT_B8G8R8A8_UNORM&&info->flags==VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT);
    assert(info->imageType==VK_IMAGE_TYPE_2D&&info->extent.width==4&&info->extent.height==4&&info->extent.depth==1);
    assert(info->usage==ALLY_OUTPUT_USAGE&&info->tiling==VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT&&info->initialLayout==VK_IMAGE_LAYOUT_UNDEFINED);
    const VkImageFormatListCreateInfo *list=info->pNext;
    assert(list->sType==VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO&&list->viewFormatCount==2);
    assert(list->pViewFormats[0]==VK_FORMAT_B8G8R8A8_UNORM&&list->pViewFormats[1]==VK_FORMAT_B8G8R8A8_SRGB);
    const VkExternalMemoryImageCreateInfo *ext=list->pNext;assert(ext->handleTypes==VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    const VkImageDrmFormatModifierListCreateInfoEXT *modifier=ext->pNext;
    assert(modifier->drmFormatModifierCount==1&&modifier->pDrmFormatModifiers[0]==0&&!modifier->pNext);
    ++creates;if(fault==6)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if(fault==21){*out=VK_NULL_HANDLE;return VK_SUCCESS;}
    *out=image;++images;stage=1;return VK_SUCCESS;
}
static VKAPI_ATTR void VKAPI_CALL destroy_image(VkDevice d,VkImage x,const VkAllocationCallbacks *a)
{assert(d==device&&x==image&&!a&&images==1&&!views);--images;stage=10;}
static VKAPI_ATTR VkResult VKAPI_CALL actual_modifier(VkDevice d,VkImage x,VkImageDrmFormatModifierPropertiesEXT *out)
{assert(d==device&&x==image&&stage==1);if(fault==7)return VK_ERROR_DEVICE_LOST;out->drmFormatModifier=fault==8?1:0;return VK_SUCCESS;}
static VKAPI_ATTR void VKAPI_CALL requirements(VkDevice d,const VkImageMemoryRequirementsInfo2 *info,VkMemoryRequirements2 *out)
{
    assert(d==device&&info->image==image);
    assert(((VkMemoryDedicatedRequirements*)out->pNext)->sType==VK_STRUCTURE_TYPE_MEMORY_DEDICATED_REQUIREMENTS);
    out->memoryRequirements=(VkMemoryRequirements){fault==9?0:64,4,fault==22?0:1};
}
static VKAPI_ATTR void VKAPI_CALL memory_props(VkPhysicalDevice p,VkPhysicalDeviceMemoryProperties *out)
{
    assert(p==gpu);out->memoryTypeCount=1;out->memoryHeapCount=1;
    out->memoryTypes[0]=(VkMemoryType){fault==10?VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT:VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,0};
    out->memoryHeaps[0].size=fault==23?32:1024;
}
static VKAPI_ATTR VkResult VKAPI_CALL allocate(VkDevice d,const VkMemoryAllocateInfo *info,const VkAllocationCallbacks *a,VkDeviceMemory *out)
{
    assert(d==device&&!a&&info->memoryTypeIndex==0&&info->allocationSize==64);
    const VkMemoryDedicatedAllocateInfo *ded=info->pNext;assert(ded->image==image&&ded->buffer==VK_NULL_HANDLE);
    const VkExportMemoryAllocateInfo *ext=ded->pNext;assert(ext->handleTypes==VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT&&!ext->pNext);
    if(fault==11)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if(fault==24){*out=VK_NULL_HANDLE;return VK_SUCCESS;}
    *out=mem;++memory;return VK_SUCCESS;
}
static VKAPI_ATTR void VKAPI_CALL free_mem(VkDevice d,VkDeviceMemory x,const VkAllocationCallbacks *a)
{assert(d==device&&x==mem&&!a&&memory==1&&!images&&!views&&stage==10);--memory;}
static VKAPI_ATTR VkResult VKAPI_CALL bind(VkDevice d,VkImage x,VkDeviceMemory m,VkDeviceSize offset)
{assert(d==device&&x==image&&m==mem&&!offset);return fault==12?VK_ERROR_DEVICE_LOST:VK_SUCCESS;}
static VKAPI_ATTR void VKAPI_CALL layout(VkDevice d,VkImage x,const VkImageSubresource *sub,VkSubresourceLayout *out)
{
    assert(d==device&&x==image&&sub->aspectMask==VK_IMAGE_ASPECT_MEMORY_PLANE_0_BIT_EXT);
    *out=(VkSubresourceLayout){fault==13?UINT64_MAX:0,fault==25?32:64,fault==14?12:16,0,0};
}
static VKAPI_ATTR VkResult VKAPI_CALL create_view(VkDevice d,const VkImageViewCreateInfo *info,const VkAllocationCallbacks *a,VkImageView *out)
{
    assert(d==device&&!a&&info->image==image&&info->format==VK_FORMAT_B8G8R8A8_UNORM&&info->viewType==VK_IMAGE_VIEW_TYPE_2D);
    assert(info->components.a==VK_COMPONENT_SWIZZLE_IDENTITY&&info->subresourceRange.aspectMask==VK_IMAGE_ASPECT_COLOR_BIT);
    if(fault==15)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if(fault==26){*out=VK_NULL_HANDLE;return VK_SUCCESS;}
    *out=view;++views;return VK_SUCCESS;
}
static VKAPI_ATTR void VKAPI_CALL destroy_view(VkDevice d,VkImageView x,const VkAllocationCallbacks *a)
{assert(d==device&&x==view&&!a&&views==1&&images==1);--views;}
static VKAPI_ATTR VkResult VKAPI_CALL get_fd(VkDevice d,const VkMemoryGetFdInfoKHR *info,int *out)
{
    assert(d==device&&info->memory==mem&&info->handleType==VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    ++export_calls;if(fault==16)return VK_ERROR_TOO_MANY_OBJECTS;
    if(fault==17){*out=-1;return VK_SUCCESS;}
    if(fault==27){*out=INT32_MAX;return VK_SUCCESS;}
    export_fd=memfd_create("neutral-vulkan-export-fault",0);assert(export_fd>=0);
    assert(ftruncate(export_fd,fault==18?32:64)==0&&pwrite(export_fd,"X",1,0)==1);*out=export_fd;return VK_SUCCESS;
}
#ifndef ALLY_ALLOCATOR_TEST_FIXTURE_ONLY
static int rife_fault,rife_query_calls;
static VKAPI_ATTR void VKAPI_CALL rife_features(VkPhysicalDevice p,VkPhysicalDeviceFeatures *out)
{assert(p==gpu);out->shaderStorageImageWriteWithoutFormat=rife_fault==1?VK_FALSE:VK_TRUE;}
static VKAPI_ATTR void VKAPI_CALL rife_formats(VkPhysicalDevice p,VkFormat format,VkFormatProperties2 *props)
{
    const VkBaseOutStructure *next=props->pNext;
    if(next->sType==VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT){formats(p,format,props);return;}
    assert(p==gpu&&format==VK_FORMAT_B8G8R8A8_UNORM);
    VkFormatProperties3 *p3=props->pNext;
    assert(p3->sType==VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3);
    /* Aggregate optimal support must never substitute for exact modifier. */
    p3->optimalTilingFeatures=VK_FORMAT_FEATURE_2_STORAGE_WRITE_WITHOUT_FORMAT_BIT;
    VkDrmFormatModifierPropertiesList2EXT *list=p3->pNext;
    assert(list->sType==VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_2_EXT&&!list->pNext);
    ++rife_query_calls;
    uint32_t first=rife_fault==2?129:rife_fault==3?0:
        (rife_fault==4||rife_fault==13)?2:(rife_fault>=14&&rife_fault<=16)?128:1;
    if(!list->pDrmFormatModifierProperties){list->drmFormatModifierCount=first;return;}
    /* Vulkan reports the number of entries written, limited by the actual
       input capacity. Growing lists must not hide a new duplicate. */
    uint32_t actual=rife_fault==8?0:rife_fault==12?2:rife_fault==13?1:
        rife_fault==14?129:rife_fault==15?127:first;
    uint32_t capacity=list->drmFormatModifierCount;
    uint32_t count=actual<capacity?actual:capacity;
    for(uint32_t n=0;n<count;++n)list->pDrmFormatModifierProperties[n]=(VkDrmFormatModifierProperties2EXT){
        .drmFormatModifier=rife_fault==5?1:
            (rife_fault==4||(rife_fault==12&&n==1)||(rife_fault==14&&n==128))?0:n,
        .drmFormatModifierPlaneCount=rife_fault==6?2:1,
        .drmFormatModifierTilingFeatures=VK_FORMAT_FEATURE_2_STORAGE_IMAGE_BIT|VK_FORMAT_FEATURE_2_TRANSFER_SRC_BIT|
            VK_FORMAT_FEATURE_2_SAMPLED_IMAGE_BIT|(rife_fault==7?0:VK_FORMAT_FEATURE_2_STORAGE_WRITE_WITHOUT_FORMAT_BIT)};
    list->drmFormatModifierCount=count;
    if(rife_fault==9)list->pDrmFormatModifierProperties[0].drmFormatModifierTilingFeatures&=~VK_FORMAT_FEATURE_2_STORAGE_IMAGE_BIT;
    if(rife_fault==10)list->pDrmFormatModifierProperties[0].drmFormatModifierTilingFeatures&=~VK_FORMAT_FEATURE_2_TRANSFER_SRC_BIT;
    if(rife_fault==11)list->pDrmFormatModifierProperties[0].drmFormatModifierTilingFeatures&=~VK_FORMAT_FEATURE_2_SAMPLED_IMAGE_BIT;
}
#endif
static AllyOutputDispatch dispatch={
    enum_ext,properties,formats,query_image,memory_props,
    create_image,destroy_image,actual_modifier,requirements,allocate,free_mem,bind,layout,create_view,destroy_view,get_fd
};
static AllyOutputEvidence test_evidence(void)
{
    AllyOutputEvidence evidence={.physical=gpu,.logical=device,.connection_epoch=11,.feedback_serial=22,
        .drm_format=ALLY_OUTPUT_ARGB8888,.modifier=0,.main_node={226,0},.target_node={226,128},
        .logical_api_version=VK_API_VERSION_1_3,.enabled_external_extensions=ALLY_OUTPUT_REQUIRED_LOGICAL_EXTENSIONS};
    memset(evidence.device_uuid,9,VK_UUID_SIZE);return evidence;
}
#ifdef ALLY_ALLOCATOR_TEST_FIXTURE_ONLY
const AllyOutputDispatch *ally_test_dispatch(void){return &dispatch;}
AllyOutputEvidence ally_test_evidence(void){return test_evidence();}
int ally_test_live_resources(void){return images+memory+views;}
int ally_test_export_fd(void){return export_fd;}
int ally_test_create_calls(void){return creates;}
void ally_test_reset(int injected_fault){
    assert(!images&&!memory&&!views);
    fault=injected_fault;creates=images=memory=views=export_calls=stage=0;export_fd=-1;
}
#else
int main(void)
{
    AllyOutputEvidence evidence=test_evidence();
    for(fault=0;fault<=27;++fault){
        creates=images=memory=views=export_calls=stage=0;export_fd=-1;
        AllyDedicatedOutput output=ALLY_DEDICATED_OUTPUT_EMPTY;
        AllyAllocationResult result=ally_output_allocate_unsubmitted(&dispatch,&evidence,11,22,4,4,&output);
        static const AllyAllocationResult expected[]={
            ALLY_ALLOCATED_UNSUBMITTED,ALLY_ALLOC_PHYSICAL_HOLD,ALLY_ALLOC_PHYSICAL_HOLD,
            ALLY_ALLOC_EVIDENCE_HOLD,ALLY_ALLOC_QUERY_HOLD,ALLY_ALLOC_QUERY_HOLD,
            ALLY_ALLOC_IMAGE_HOLD,ALLY_ALLOC_MODIFIER_HOLD,ALLY_ALLOC_MODIFIER_HOLD,
            ALLY_ALLOC_MEMORY_TYPE_HOLD,ALLY_ALLOC_MEMORY_TYPE_HOLD,ALLY_ALLOC_MEMORY_HOLD,
            ALLY_ALLOC_BIND_HOLD,ALLY_ALLOC_LAYOUT_HOLD,ALLY_ALLOC_LAYOUT_HOLD,
            ALLY_ALLOC_VIEW_HOLD,ALLY_ALLOC_EXPORT_HOLD,ALLY_ALLOC_EXPORT_HOLD,ALLY_ALLOC_EXPORT_HOLD,
            ALLY_ALLOC_PHYSICAL_HOLD,ALLY_ALLOC_PHYSICAL_HOLD,ALLY_ALLOC_IMAGE_HOLD,
            ALLY_ALLOC_MEMORY_TYPE_HOLD,ALLY_ALLOC_MEMORY_TYPE_HOLD,ALLY_ALLOC_MEMORY_HOLD,
            ALLY_ALLOC_LAYOUT_HOLD,ALLY_ALLOC_VIEW_HOLD,ALLY_ALLOC_EXPORT_HOLD};
        assert(result==expected[fault]);
        if(!fault){
            assert(result==ALLY_ALLOCATED_UNSUBMITTED&&output.fd==export_fd&&output.stride==16&&output.allocation_bytes==64);
            assert(images==1&&memory==1&&views==1&&export_calls==1);
            int fd_flags=fcntl(output.fd,F_GETFD);assert(fd_flags>=0&&(fd_flags&FD_CLOEXEC));
            assert(ally_output_destroy_unsubmitted(&dispatch,&output));
            assert(!ally_output_destroy_unsubmitted(&dispatch,&output));
        }else assert(result!=ALLY_ALLOCATED_UNSUBMITTED);
        assert(output.fd==-1&&!output.image&&!output.memory&&!output.raw_view&&!images&&!memory&&!views);
        if(export_fd>=0)assert(fcntl(export_fd,F_GETFD)==-1);
        if((fault>=1&&fault<=5)||fault==19||fault==20)assert(!creates);
        if((fault<16&&fault>0)||(fault>=19&&fault<=26))assert(!export_calls);
    }
    fault=0;creates=0;AllyDedicatedOutput out=ALLY_DEDICATED_OUTPUT_EMPTY;
    assert(ally_output_allocate_unsubmitted(&dispatch,&evidence,11,23,4,4,&out)==ALLY_ALLOC_EVIDENCE_HOLD);
    evidence.target_node.minor=5;
    assert(ally_output_allocate_unsubmitted(&dispatch,&evidence,11,22,4,4,&out)==ALLY_ALLOC_EVIDENCE_HOLD);
    evidence.target_node.minor=128;evidence.device_uuid[0]=0;
    assert(ally_output_allocate_unsubmitted(&dispatch,&evidence,11,22,4,4,&out)==ALLY_ALLOC_EVIDENCE_HOLD);
    evidence.device_uuid[0]=9;evidence.enabled_external_extensions=3;
    assert(ally_output_allocate_unsubmitted(&dispatch,&evidence,11,22,4,4,&out)==ALLY_ALLOC_EVIDENCE_HOLD);
    evidence.enabled_external_extensions=7;out.fd=10;
    assert(ally_output_allocate_unsubmitted(&dispatch,&evidence,11,22,4,4,&out)==ALLY_ALLOC_ARGUMENT_HOLD);
    assert(!creates);
    /* Explicit RIFE opt-in: ordinary allocation remains unchanged even
       when exact formatless capability is absent; RIFE never allocates. */
    evidence.enabled_external_extensions=7;out=ALLY_DEDICATED_OUTPUT_EMPTY;
    AllyOutputDispatch rife_dispatch=dispatch;rife_dispatch.formats=rife_formats;
    AllyRifeOutputFeatures extra={.get_features=rife_features,.shader_write_without_format_enabled=VK_TRUE};
    for(rife_fault=0;rife_fault<=16;++rife_fault){
        creates=images=memory=views=export_calls=stage=rife_query_calls=0;export_fd=-1;
        AllyAllocationResult res=ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,22,4,4,&out);
        if(!rife_fault||rife_fault==16){assert(res==ALLY_ALLOCATED_UNSUBMITTED&&creates==1&&rife_query_calls==2);assert(ally_output_destroy_unsubmitted(&rife_dispatch,&out));}
        else{assert(res==ALLY_ALLOC_RIFE_FEATURE_HOLD&&!creates&&!export_calls&&!out.image);}
        assert(!images&&!memory&&!views&&out.fd==-1);
    }
    rife_fault=7;creates=rife_query_calls=0;
    assert(ally_output_allocate_unsubmitted(&rife_dispatch,&evidence,11,22,4,4,&out)==ALLY_ALLOCATED_UNSUBMITTED);
    assert(creates==1&&!rife_query_calls);assert(ally_output_destroy_unsubmitted(&rife_dispatch,&out));
    creates=rife_query_calls=export_calls=0;rife_fault=0;
    extra.shader_write_without_format_enabled=VK_FALSE;
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,22,4,4,&out)==ALLY_ALLOC_RIFE_FEATURE_HOLD);
    extra.shader_write_without_format_enabled=VK_TRUE;
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,NULL,11,22,4,4,&out)==ALLY_ALLOC_RIFE_FEATURE_HOLD);
    extra.get_features=NULL;
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,22,4,4,&out)==ALLY_ALLOC_RIFE_FEATURE_HOLD);
    extra.get_features=rife_features;evidence.logical_api_version=VK_API_VERSION_1_2;
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,22,4,4,&out)==ALLY_ALLOC_RIFE_FEATURE_HOLD);
    evidence.logical_api_version=VK_API_VERSION_1_3;
    fault=28;
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,22,4,4,&out)==ALLY_ALLOC_RIFE_FEATURE_HOLD);
    fault=0;
    assert(!ally_output_rife_feature_preflight(&rife_dispatch,rife_features,gpu,0));
    assert(!ally_output_rife_feature_preflight(&rife_dispatch,NULL,gpu,1));
    assert(ally_output_allocate_rife_unsubmitted(&rife_dispatch,&evidence,&extra,11,23,4,4,&out)==ALLY_ALLOC_EVIDENCE_HOLD);
    assert(!creates&&!rife_query_calls&&!export_calls&&out.fd==-1);
}

#endif
