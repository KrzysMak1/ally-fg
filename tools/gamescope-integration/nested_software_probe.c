/*
 * Read-only Vulkan capability check for the exact Gamescope 7b1e43e0
 * no-device validation boundary. Run through nested_software_probe.py.
 * Opt-in --verify-create tests extension admission on a CPU Vulkan device
 * only. Never opens DRM, connects to a display, captures, or runs a model.
 */
#include <vulkan/vulkan.h>
#include "generated_output_preflight.h"
#include "dedicated_output_allocator.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int has_ext(const VkExtensionProperties *props,uint32_t count,const char *name)
{
    for(uint32_t i=0;i<count;i++) if(!strcmp(props[i].extensionName,name))return 1;
    return 0;
}
static const char *yn(int value){return value?"yes":"no";}
static void path_metadata(const char *name)
{
    struct stat s;
    printf("%s_present=%s\n",name,yn(stat(name,&s)==0));
}
int main(int argc,char **argv)
{
    int verify_create=argc==2&&!strcmp(argv[1],"--verify-create");
    const char *icd=getenv("VK_DRIVER_FILES");
    const char *legacy_icd=getenv("VK_ICD_FILENAMES");
    if((argc!=1&&!verify_create)||!icd||icd[0]!='/'||!legacy_icd||strcmp(icd,legacy_icd)||
        geteuid()==0||getuid()!=geteuid()||getgid()!=getegid()||
        strchr(icd,':')||!getenv("ALLYFG_EXPLICIT_SOFTWARE_PROBE")){
        fprintf(stderr,"Use nested_software_probe.py with one trusted Lavapipe manifest.\n");
        return 2;
    }
    VkApplicationInfo ai={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.apiVersion=VK_API_VERSION_1_3};
    VkInstanceCreateInfo ci={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&ai};
    VkInstance inst=VK_NULL_HANDLE;
    VkResult r=vkCreateInstance(&ci,NULL,&inst);
    printf("instance_result=%d\n",r);
    if(r!=VK_SUCCESS)return 1;
    uint32_t n=0;
    if(vkEnumeratePhysicalDevices(inst,&n,NULL)!=VK_SUCCESS||n!=1){
        fprintf(stderr,"Expected exactly one explicitly selected software device.\n");
        vkDestroyInstance(inst,NULL);return 2;
    }
    VkPhysicalDevice gpu=VK_NULL_HANDLE;
    if(vkEnumeratePhysicalDevices(inst,&n,&gpu)!=VK_SUCCESS){
        vkDestroyInstance(inst,NULL);return 1;
    }
    VkPhysicalDeviceProperties props;vkGetPhysicalDeviceProperties(gpu,&props);
    printf("device=%s type=%d api=%u.%u.%u\n",props.deviceName,props.deviceType,
        VK_API_VERSION_MAJOR(props.apiVersion),VK_API_VERSION_MINOR(props.apiVersion),VK_API_VERSION_PATCH(props.apiVersion));
    if(props.deviceType!=VK_PHYSICAL_DEVICE_TYPE_CPU){
        fprintf(stderr,"Refusing non-CPU Vulkan device.\n");vkDestroyInstance(inst,NULL);return 2;
    }
    uint32_t count=0;
    if(vkEnumerateDeviceExtensionProperties(gpu,NULL,&count,NULL)!=VK_SUCCESS||count>4096){
        vkDestroyInstance(inst,NULL);return 1;
    }
    VkExtensionProperties *ext=calloc(count?count:1,sizeof(*ext));
    if(!ext||vkEnumerateDeviceExtensionProperties(gpu,NULL,&count,ext)!=VK_SUCCESS){
        free(ext);vkDestroyInstance(inst,NULL);return 1;
    }
    /* Exact unconditional extension list in pinned createDevice(). */
    const char *required[]={VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,
        VK_KHR_EXTERNAL_SEMAPHORE_FD_EXTENSION_NAME,VK_EXT_ROBUSTNESS_2_EXTENSION_NAME};
    const char *extra[]={VK_EXT_PHYSICAL_DEVICE_DRM_EXTENSION_NAME,VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME,
        VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME};
    int missing=0;
    for(size_t i=0;i<sizeof(required)/sizeof(*required);i++){
        const int yes=has_ext(ext,count,required[i]);printf("required %s=%s\n",required[i],yn(yes));missing+=!yes;
    }
    for(size_t i=0;i<sizeof(extra)/sizeof(*extra);i++)
        printf("extra %s=%s\n",extra[i],yn(has_ext(ext,count,extra[i])));
    /* Strict fixed diagnostic query, no image/device allocation. The actual
       parent device, exact export and asynchronous host import remain HOLD. */
    const int output_ext=has_ext(ext,count,VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME)
        && has_ext(ext,count,VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME)
        && has_ext(ext,count,VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME);
    AllyOutputResult output=ally_output_preflight(gpu,vkGetPhysicalDeviceFormatProperties2,
        vkGetPhysicalDeviceImageFormatProperties2,1920,1080,output_ext);
    printf("generated_output_1920x1080_linear_argb_query=%s\n",ally_output_result_name(output));
    const AllyOutputDispatch physical_query={
        .enumerate_extensions=vkEnumerateDeviceExtensionProperties,.properties=vkGetPhysicalDeviceProperties2,
        .formats=vkGetPhysicalDeviceFormatProperties2};
    uint8_t device_uuid[VK_UUID_SIZE];AllyDrmNode primary,render;int has_primary;
    printf("generated_output_physical_identity=%s\n",
        ally_output_physical_identity(&physical_query,gpu,device_uuid,&primary,&has_primary,&render)
        ?"query-only":"hold");
    printf("generated_output_rife_formatless_linear=%s\n",
        ally_output_rife_feature_preflight(&physical_query,vkGetPhysicalDeviceFeatures,gpu,output_ext)
        ?"query-only":"hold");
    puts("generated_output_rife_allocation_ready=false");
    puts("generated_output_host_device_proven=false\ngenerated_output_allocation_ready=false");
    VkPhysicalDeviceDrmPropertiesEXT drm={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRM_PROPERTIES_EXT};
    if(has_ext(ext,count,VK_EXT_PHYSICAL_DEVICE_DRM_EXTENSION_NAME)){
        VkPhysicalDeviceProperties2 p2={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,.pNext=&drm};
        vkGetPhysicalDeviceProperties2(gpu,&p2);
        printf("drm_render=%s drm_primary=%s\n",yn(drm.hasRender),yn(drm.hasPrimary));
    }else puts("drm_render=not-advertised");
    VkSemaphoreTypeCreateInfo type={.sType=VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO,.semaphoreType=VK_SEMAPHORE_TYPE_TIMELINE};
    VkPhysicalDeviceExternalSemaphoreInfo si={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_SEMAPHORE_INFO,
        .pNext=&type,.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT};
    VkExternalSemaphoreProperties sp={.sType=VK_STRUCTURE_TYPE_EXTERNAL_SEMAPHORE_PROPERTIES};
    vkGetPhysicalDeviceExternalSemaphoreProperties(gpu,&si,&sp);
    printf("opaque_fd_timeline_features=%#x exportable=%s importable=%s\n",sp.externalSemaphoreFeatures,
        yn(sp.externalSemaphoreFeatures&VK_EXTERNAL_SEMAPHORE_FEATURE_EXPORTABLE_BIT),
        yn(sp.externalSemaphoreFeatures&VK_EXTERNAL_SEMAPHORE_FEATURE_IMPORTABLE_BIT));
    VkPhysicalDeviceVulkan12Features f12={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    VkPhysicalDeviceVulkan13Features f13={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES,.pNext=&f12};
    VkPhysicalDeviceSamplerYcbcrConversionFeatures yc={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SAMPLER_YCBCR_CONVERSION_FEATURES,.pNext=&f13};
    VkPhysicalDeviceRobustness2FeaturesEXT f2r={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ROBUSTNESS_2_FEATURES_EXT,.pNext=&yc};
    VkPhysicalDeviceFeatures2 f2={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,.pNext=&f2r};
    vkGetPhysicalDeviceFeatures2(gpu,&f2);
    printf("core timeline=%u scalar=%u dynamicRendering=%u ycbcr=%u nullDescriptor=%u storageWriteWithoutFormat=%u\n",
        f12.timelineSemaphore,f12.scalarBlockLayout,f13.dynamicRendering,yc.samplerYcbcrConversion,f2r.nullDescriptor,f2.features.shaderStorageImageWriteWithoutFormat);
    if(verify_create){
        uint32_t qn=0;vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,NULL);
        if(!qn||qn>1024){free(ext);vkDestroyInstance(inst,NULL);return 1;}
        VkQueueFamilyProperties *qs=calloc(qn,sizeof(*qs));
        if(!qs){free(ext);vkDestroyInstance(inst,NULL);return 1;}
        vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,qs);
        uint32_t family=0;while(family<qn&&!(qs[family].queueFlags&VK_QUEUE_COMPUTE_BIT))family++;
        if(family==qn){free(qs);free(ext);vkDestroyInstance(inst,NULL);return 1;}
        float priority=1.0;VkDeviceQueueCreateInfo q={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=family,.queueCount=1,.pQueuePriorities=&priority};
        VkDeviceCreateInfo dc={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&q,
            .enabledExtensionCount=sizeof(required)/sizeof(*required),.ppEnabledExtensionNames=required};
        VkDevice dev=VK_NULL_HANDLE;r=vkCreateDevice(gpu,&dc,NULL,&dev);
        printf("create_device_with_pinned_unconditional_extensions=%d\n",r);
        if(dev)vkDestroyDevice(dev,NULL);
        free(qs);
    }else puts("create_device_with_pinned_unconditional_extensions=not-requested");
    path_metadata("/dev/dri");path_metadata("/dev/udmabuf");path_metadata("/dev/syncobj");
    printf("mandatory_missing=%d\n",missing);
    puts("probe_complete=true\nnested_runtime_ready=false\nnpu_inference_tested=false\nresult=HOLD");
    free(ext);vkDestroyInstance(inst,NULL);
    /* Even a fully capable CPU extension list can't prove DRM timeline,
       actual compositor capture, display or NPU runtime. */
    return 3;
}
