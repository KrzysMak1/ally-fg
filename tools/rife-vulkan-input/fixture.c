/* Synthetic-only Vulkan input conversion fixture. No capture, model or
 * presentation; stdout is fixed-size generated tensor for reference test. */
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <math.h>
#include <stdatomic.h>

enum { W=384, H=256, N=3*W*H, BYTES=N*sizeof(float) };
_Static_assert(sizeof(float)==4,"FLOAT32 fixture");
typedef struct { VkBuffer b; VkDeviceMemory m; } Buf;
static VkDevice dev;
static VkPhysicalDeviceMemoryProperties memories;
static atomic_uint validation_errors;
static VKAPI_ATTR VkBool32 VKAPI_CALL validation_message(VkDebugUtilsMessageSeverityFlagBitsEXT severity,
    VkDebugUtilsMessageTypeFlagsEXT types,const VkDebugUtilsMessengerCallbackDataEXT *data,void *user){
    (void)user;
    const char *id=data&&data->pMessageIdName?data->pMessageIdName:"unknown";
    const char *message=data&&data->pMessage?data->pMessage:"missing message";
    const bool error=(severity&VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT)||strstr(id,"SYNC-HAZARD")||strstr(message,"SYNC-HAZARD");
    if(error)atomic_fetch_add(&validation_errors,1);
    fprintf(stderr,"Vulkan %s severity=0x%x type=0x%x [%s]: %s\n",error?"Validation Error":"diagnostic",(unsigned)severity,(unsigned)types,id,message);
    return VK_FALSE;
}
static bool instance_extension(const char *layer,const char *name){
    uint32_t n=0;if(vkEnumerateInstanceExtensionProperties(layer,&n,NULL)!=VK_SUCCESS||!n||n>1024)return false;
    VkExtensionProperties props[1024];
    if(vkEnumerateInstanceExtensionProperties(layer,&n,props)!=VK_SUCCESS)return false;
    for(uint32_t i=0;i<n;++i)if(!strcmp(props[i].extensionName,name))return true;
    return false;
}
static bool validation_layer(void){
    uint32_t n=0;if(vkEnumerateInstanceLayerProperties(&n,NULL)!=VK_SUCCESS||!n||n>128)return false;
    VkLayerProperties props[128];if(vkEnumerateInstanceLayerProperties(&n,props)!=VK_SUCCESS)return false;
    for(uint32_t i=0;i<n;++i)if(!strcmp(props[i].layerName,"VK_LAYER_KHRONOS_validation"))return true;
    return false;
}

#define VK(call) do { VkResult r=(call); if(r!=VK_SUCCESS){fprintf(stderr,"%s: %d\n",#call,r);goto out;} }while(0)
#define MUST(x) do { if(!(x)){fprintf(stderr,"%s failed\n",#x);goto out;} }while(0)

static bool alloc(VkMemoryRequirements rq,VkMemoryPropertyFlags flags,VkDeviceMemory *m) {
    for(uint32_t i=0;i<memories.memoryTypeCount;++i)
        if((rq.memoryTypeBits&(1u<<i)) && (memories.memoryTypes[i].propertyFlags&flags)==flags){
            VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=rq.size,.memoryTypeIndex=i};
            return vkAllocateMemory(dev,&ai,NULL,m)==VK_SUCCESS;
        }
    return false;
}
static bool buffer(VkDeviceSize n,VkBufferUsageFlags usage,Buf *b){
    VkBufferCreateInfo ci={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=n,.usage=usage,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    if(vkCreateBuffer(dev,&ci,NULL,&b->b)!=VK_SUCCESS)return false;
    VkMemoryRequirements rq;vkGetBufferMemoryRequirements(dev,b->b,&rq);
    return alloc(rq,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,&b->m)
        && vkBindBufferMemory(dev,b->b,b->m,0)==VK_SUCCESS;
}
static void freebuf(Buf b){vkDestroyBuffer(dev,b.b,NULL);vkFreeMemory(dev,b.m,NULL);}
static uint8_t sample(unsigned x,unsigned y,unsigned c,unsigned alpha){
    if(c==3)return (uint8_t)(x*17+y*31+alpha);
    return (uint8_t)(x*(11+7*c)+y*(19+13*c)+3*x*y+(c+1)*43);
}
static unsigned dimension(const char *s){
    char *end=NULL;unsigned long v=strtoul(s,&end,10);
    return *s && !*end && v>=2 && v<=4096?(unsigned)v:0;
}
int main(int argc,char **argv){
    if(argc!=6){fprintf(stderr,"usage: fixture shader.spv width height rgba|bgra alpha-seed\n");return 2;}
    unsigned w=dimension(argv[2]),h=dimension(argv[3]),alpha;
    bool bgra=!strcmp(argv[4],"bgra");
    if(!w||!h||(uint64_t)w*h*4>(32u<<20)||(!bgra&&strcmp(argv[4],"rgba"))||
       (strcmp(argv[5],"0")&&strcmp(argv[5],"255")))return 2;
    alpha=!strcmp(argv[5],"255")?255:0;
    VkFormat fmt=bgra?VK_FORMAT_B8G8R8A8_UNORM:VK_FORMAT_R8G8B8A8_UNORM;
    VkInstance instance=VK_NULL_HANDLE;VkPhysicalDevice phys=VK_NULL_HANDLE;
    VkDebugUtilsMessengerEXT messenger=VK_NULL_HANDLE;PFN_vkDestroyDebugUtilsMessengerEXT destroy_messenger=NULL;
    VkQueue queue=VK_NULL_HANDLE;uint32_t family=0;
    VkPhysicalDevice physical[64];VkQueueFamilyProperties families[64];
    VkImage image=VK_NULL_HANDLE;VkDeviceMemory imem=VK_NULL_HANDLE;VkImageView view=VK_NULL_HANDLE;
    VkSampler sampler=VK_NULL_HANDLE;Buf src={0},dst={0};
#ifdef ALLY_RIFE_COCOPY
    Buf native={0};
#endif
    VkDescriptorSetLayout dl=VK_NULL_HANDLE;VkDescriptorPool dp=VK_NULL_HANDLE;
    VkPipelineLayout pl=VK_NULL_HANDLE;VkShaderModule sm=VK_NULL_HANDLE;VkPipeline pipeline=VK_NULL_HANDLE;
    VkCommandPool cp=VK_NULL_HANDLE;VkFence fence=VK_NULL_HANDLE;
    FILE *f=NULL;uint32_t *words=NULL;long size=0;void *p=NULL;
    int rc=1;bool submitted=false;
    VkApplicationInfo ai={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="RIFE input fixture",.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ii={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&ai};
    const char *required=getenv("ALLY_RIFE_REQUIRE_VALIDATION"),*layer_env=getenv("VK_INSTANCE_LAYERS");
    const bool validate=(required&&!strcmp(required,"1"))||(layer_env&&strstr(layer_env,"VK_LAYER_KHRONOS_validation"));
    const char *layer="VK_LAYER_KHRONOS_validation";
    const char *extensions[]={VK_EXT_DEBUG_UTILS_EXTENSION_NAME,VK_EXT_VALIDATION_FEATURES_EXTENSION_NAME};
    VkValidationFeatureEnableEXT sync=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT;
    VkValidationFeaturesEXT features={.sType=VK_STRUCTURE_TYPE_VALIDATION_FEATURES_EXT,.enabledValidationFeatureCount=1,.pEnabledValidationFeatures=&sync};
    VkDebugUtilsMessengerCreateInfoEXT debug={.sType=VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT,
        .messageSeverity=VK_DEBUG_UTILS_MESSAGE_SEVERITY_VERBOSE_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_SEVERITY_INFO_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_SEVERITY_WARNING_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT,
        .messageType=VK_DEBUG_UTILS_MESSAGE_TYPE_GENERAL_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_TYPE_PERFORMANCE_BIT_EXT,.pfnUserCallback=validation_message};
    if(validate){
        MUST(validation_layer()&&instance_extension(NULL,extensions[0])&&instance_extension(layer,extensions[1]));
        // pNext messenger catches instance creation/destruction diagnostics;
        // persistent messenger below covers the entire ordinary Vulkan run.
        debug.pNext=&features;ii.pNext=&debug;ii.enabledLayerCount=1;ii.ppEnabledLayerNames=&layer;
        ii.enabledExtensionCount=2;ii.ppEnabledExtensionNames=extensions;
    }
    VK(vkCreateInstance(&ii,NULL,&instance));
    if(validate){
        PFN_vkCreateDebugUtilsMessengerEXT create_messenger=(PFN_vkCreateDebugUtilsMessengerEXT)vkGetInstanceProcAddr(instance,"vkCreateDebugUtilsMessengerEXT");
        destroy_messenger=(PFN_vkDestroyDebugUtilsMessengerEXT)vkGetInstanceProcAddr(instance,"vkDestroyDebugUtilsMessengerEXT");
        MUST(create_messenger&&destroy_messenger);debug.pNext=NULL;
        VK(create_messenger(instance,&debug,NULL,&messenger));
        fprintf(stderr,"validation=explicit synchronization=enabled\n");
    }
    uint32_t count=0;VK(vkEnumeratePhysicalDevices(instance,&count,NULL));MUST(count&&count<=64);
    VK(vkEnumeratePhysicalDevices(instance,&count,physical));
    for(uint32_t i=0;i<count&&!phys;++i){
        VkPhysicalDeviceProperties props;VkFormatProperties fp;
        vkGetPhysicalDeviceProperties(physical[i],&props);vkGetPhysicalDeviceFormatProperties(physical[i],fmt,&fp);
        VkFormatFeatureFlags needed=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
#ifdef ALLY_RIFE_COCOPY
        needed|=VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
        if(props.deviceType!=VK_PHYSICAL_DEVICE_TYPE_CPU)continue;
#endif
        if(props.apiVersion<VK_API_VERSION_1_1 || props.limits.maxImageDimension2D<w ||
           props.limits.maxImageDimension2D<h || props.limits.maxStorageBufferRange<BYTES ||
           (fp.optimalTilingFeatures&needed)!=needed)continue;
        uint32_t nf=0;vkGetPhysicalDeviceQueueFamilyProperties(physical[i],&nf,NULL);if(nf>64)continue;
        vkGetPhysicalDeviceQueueFamilyProperties(physical[i],&nf,families);
        for(uint32_t j=0;j<nf;++j)if(families[j].queueCount&&(families[j].queueFlags&VK_QUEUE_COMPUTE_BIT)){
            phys=physical[i];family=j;fprintf(stderr,"device=%s type=%u\n",props.deviceName,props.deviceType);break;
        }
    }
    MUST(phys);vkGetPhysicalDeviceMemoryProperties(phys,&memories);
    float priority=1.0f;
    VkDeviceQueueCreateInfo qi={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=family,.queueCount=1,.pQueuePriorities=&priority};
    VkDeviceCreateInfo di={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&qi};
    VK(vkCreateDevice(phys,&di,NULL,&dev));vkGetDeviceQueue(dev,family,0,&queue);
    MUST(buffer((VkDeviceSize)w*h*4,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,&src));
    MUST(buffer(BYTES,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,&dst));
#ifdef ALLY_RIFE_COCOPY
    MUST(buffer((VkDeviceSize)w*h*4,VK_BUFFER_USAGE_TRANSFER_DST_BIT,&native));
#endif
    VK(vkMapMemory(dev,src.m,0,VK_WHOLE_SIZE,0,&p));
    for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x)for(unsigned c=0;c<4;++c)
        ((uint8_t*)p)[4u*(y*w+x)+c]=sample(x,y,bgra&&c!=1&&c!=3?2-c:c,alpha);
    vkUnmapMemory(dev,src.m);p=NULL;
    VK(vkMapMemory(dev,dst.m,0,VK_WHOLE_SIZE,0,&p));
    for(unsigned i=0;i<N;++i)((float*)p)[i]=NAN;
    vkUnmapMemory(dev,dst.m);p=NULL;
    VkImageCreateInfo ic={.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,
        .format=fmt,.extent={w,h,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,
        .tiling=VK_IMAGE_TILING_OPTIMAL,.usage=VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,
        .sharingMode=VK_SHARING_MODE_EXCLUSIVE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};

#ifdef ALLY_RIFE_COCOPY
    ic.usage|=VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
#endif
    VK(vkCreateImage(dev,&ic,NULL,&image));VkMemoryRequirements rq;vkGetImageMemoryRequirements(dev,image,&rq);
    MUST(alloc(rq,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,&imem));VK(vkBindImageMemory(dev,image,imem,0));
    VkImageSubresourceRange range={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    VkImageViewCreateInfo vi={.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,.image=image,.viewType=VK_IMAGE_VIEW_TYPE_2D,.format=fmt,.subresourceRange=range};
    VK(vkCreateImageView(dev,&vi,NULL,&view));
    VkSamplerCreateInfo si={.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,.magFilter=VK_FILTER_NEAREST,.minFilter=VK_FILTER_NEAREST,
        .mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST,.addressModeU=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,.addressModeV=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,.addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE};
    VK(vkCreateSampler(dev,&si,NULL,&sampler));
    VkDescriptorSetLayoutBinding bindings[2]={{0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,NULL},{1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,NULL}};
    VkDescriptorSetLayoutCreateInfo dli={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=2,.pBindings=bindings};
    VK(vkCreateDescriptorSetLayout(dev,&dli,NULL,&dl));
    VkDescriptorPoolSize ps[2]={{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1}};
    VkDescriptorPoolCreateInfo dpi={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=2,.pPoolSizes=ps};
    VK(vkCreateDescriptorPool(dev,&dpi,NULL,&dp));
    VkDescriptorSet ds;VkDescriptorSetAllocateInfo da={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=dp,.descriptorSetCount=1,.pSetLayouts=&dl};
    VK(vkAllocateDescriptorSets(dev,&da,&ds));
    VkDescriptorImageInfo imageinfo={sampler,view,VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
#ifdef ALLY_RIFE_COCOPY
    imageinfo.imageLayout=VK_IMAGE_LAYOUT_GENERAL;
#endif
    VkDescriptorBufferInfo bufinfo={dst.b,0,BYTES};
    VkWriteDescriptorSet writes[2]={{.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=ds,.dstBinding=0,.descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,.pImageInfo=&imageinfo},
        {.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=ds,.dstBinding=1,.descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&bufinfo}};
    vkUpdateDescriptorSets(dev,2,writes,0,NULL);
    VkPipelineLayoutCreateInfo pli={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,.pSetLayouts=&dl};
    VK(vkCreatePipelineLayout(dev,&pli,NULL,&pl));
    f=fopen(argv[1],"rb");MUST(f);MUST(!fseek(f,0,SEEK_END));size=ftell(f);
    MUST(size>=20&&size<=4*1024*1024&&size%4==0);MUST(!fseek(f,0,SEEK_SET));
    words=malloc((size_t)size);MUST(words);MUST(fread(words,1,(size_t)size,f)==(size_t)size&&words[0]==0x07230203u);
    VkShaderModuleCreateInfo smi={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=(size_t)size,.pCode=words};
    VK(vkCreateShaderModule(dev,&smi,NULL,&sm));
    VkComputePipelineCreateInfo pc={.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_COMPUTE_BIT,.module=sm,.pName="main"},.layout=pl};
    VK(vkCreateComputePipelines(dev,VK_NULL_HANDLE,1,&pc,NULL,&pipeline));
    VkCommandPoolCreateInfo cpi={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.queueFamilyIndex=family};
    VK(vkCreateCommandPool(dev,&cpi,NULL,&cp));
    VkCommandBuffer cmd;VkCommandBufferAllocateInfo ca={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=cp,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    VK(vkAllocateCommandBuffers(dev,&ca,&cmd));
    VkCommandBufferBeginInfo cb={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    VK(vkBeginCommandBuffer(cmd,&cb));
    VkImageMemoryBarrier ib={.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,
        .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED,.newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.image=image,.subresourceRange=range};
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,NULL,0,NULL,1,&ib);
    VkBufferImageCopy copy={.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},.imageExtent={w,h,1}};
    vkCmdCopyBufferToImage(cmd,src.b,image,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,1,&copy);
    ib.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;ib.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
    ib.oldLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;ib.newLayout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    #ifdef ALLY_RIFE_COCOPY
    // Ordinary caller-owned upload: no FOREIGN acquire/release or external
    // semaphore proof. Both read operations use the same GENERAL image.
    ib.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT|VK_ACCESS_SHADER_READ_BIT;
    ib.newLayout=VK_IMAGE_LAYOUT_GENERAL;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,NULL,0,NULL,1,&ib);
    vkCmdCopyImageToBuffer(cmd,image,VK_IMAGE_LAYOUT_GENERAL,native.b,1,&copy);
#else
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,NULL,0,NULL,1,&ib);
#endif
    vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);
    vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pl,0,1,&ds,0,NULL);
    vkCmdDispatch(cmd,W/16,H/16,1);
    VkBufferMemoryBarrier bb={.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT,.dstAccessMask=VK_ACCESS_HOST_READ_BIT,
        .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.buffer=dst.b,.size=BYTES};
    #ifdef ALLY_RIFE_COCOPY
    VkBufferMemoryBarrier both[2]={bb,bb};
    both[1].srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;both[1].buffer=native.b;both[1].size=(VkDeviceSize)w*h*4;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,NULL,2,both,0,NULL);
#else
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,NULL,1,&bb,0,NULL);
#endif
    VK(vkEndCommandBuffer(cmd));
    VkFenceCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};VK(vkCreateFence(dev,&fi,NULL,&fence));
    VkSubmitInfo sub={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&cmd};
    VK(vkQueueSubmit(queue,1,&sub,fence));submitted=true;
    VK(vkWaitForFences(dev,1,&fence,VK_TRUE,10000000000ull));submitted=false;
    #ifdef ALLY_RIFE_COCOPY
    // Reset the one command after confirmed completion before mapping either
    // destination. Fixture stdout contains only synthetic data.
    VK(vkResetCommandPool(dev,cp,0));
#endif
    MUST(!atomic_load(&validation_errors));
    VK(vkMapMemory(dev,dst.m,0,VK_WHOLE_SIZE,0,&p));
    for(unsigned i=0;i<N;++i)if(!isfinite(((float*)p)[i])||((float*)p)[i]<0||((float*)p)[i]>1){fprintf(stderr,"Invalid tensor element %u\n",i);vkUnmapMemory(dev,dst.m);p=NULL;goto out;}
#ifdef ALLY_RIFE_COCOPY
    void *native_p=NULL;
    VkResult native_map=vkMapMemory(dev,native.m,0,VK_WHOLE_SIZE,0,&native_p);
    if(native_map!=VK_SUCCESS){vkUnmapMemory(dev,dst.m);p=NULL;goto out;}
    const size_t native_bytes=(size_t)w*h*4;
    bool native_wrote=fwrite(native_p,1,native_bytes,stdout)==native_bytes;
    vkUnmapMemory(dev,native.m);
    bool wrote=native_wrote&&fwrite(p,1,BYTES,stdout)==BYTES&&fflush(stdout)==0;
#else
    bool wrote=fwrite(p,1,BYTES,stdout)==BYTES&&fflush(stdout)==0;
#endif
    vkUnmapMemory(dev,dst.m);p=NULL;MUST(wrote);rc=0;
out:
    if(f)fclose(f);
    free(words);
    if(dev){
        if(submitted)(void)vkDeviceWaitIdle(dev);
        vkDestroyFence(dev,fence,NULL);vkDestroyCommandPool(dev,cp,NULL);vkDestroyPipeline(dev,pipeline,NULL);
        vkDestroyShaderModule(dev,sm,NULL);vkDestroyPipelineLayout(dev,pl,NULL);vkDestroyDescriptorPool(dev,dp,NULL);
        vkDestroyDescriptorSetLayout(dev,dl,NULL);vkDestroySampler(dev,sampler,NULL);vkDestroyImageView(dev,view,NULL);
        vkDestroyImage(dev,image,NULL);vkFreeMemory(dev,imem,NULL);freebuf(dst);freebuf(src);
#ifdef ALLY_RIFE_COCOPY
        freebuf(native);
#endif
        vkDestroyDevice(dev,NULL);
    }
    if(messenger&&destroy_messenger)destroy_messenger(instance,messenger,NULL);
    if(instance)vkDestroyInstance(instance,NULL);
    return atomic_load(&validation_errors)?1:rc;
}
