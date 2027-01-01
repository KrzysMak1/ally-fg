#include "early_rife_private_allocator.hpp"
#include <cassert>
using namespace allyfg::gamescope_integration;
template<class T>T h(unsigned n){return reinterpret_cast<T>(uintptr_t(n));}
static unsigned calls,fail_at,live;static bool bad_limits;static uint8_t bytes[1];
static bool fail(){return ++calls==fail_at;}
template<class T>VkResult create(T* out){if(fail())return VK_ERROR_OUT_OF_HOST_MEMORY;*out=h<T>(++live+100);return VK_SUCCESS;}
#define CREATE(fn,Info,Type) static VkResult fn(VkDevice,const Info*,const VkAllocationCallbacks*,Type* out){return create(out);}
#define DESTROY(fn,Type) static void fn(VkDevice,Type,const VkAllocationCallbacks*){assert(live);--live;}
CREATE(sampler,VkSamplerCreateInfo,VkSampler) DESTROY(ds,VkSampler)
CREATE(set_layout,VkDescriptorSetLayoutCreateInfo,VkDescriptorSetLayout) DESTROY(dsl,VkDescriptorSetLayout)
CREATE(layout,VkPipelineLayoutCreateInfo,VkPipelineLayout) DESTROY(dl,VkPipelineLayout)
DESTROY(dshader,VkShaderModule) DESTROY(dp,VkPipeline) CREATE(pool,VkDescriptorPoolCreateInfo,VkDescriptorPool) DESTROY(dpool,VkDescriptorPool)
DESTROY(db,VkBuffer) CREATE(alloc,VkMemoryAllocateInfo,VkDeviceMemory) DESTROY(free_mem,VkDeviceMemory)
static VkResult shader(VkDevice,const VkShaderModuleCreateInfo* p,const VkAllocationCallbacks*,VkShaderModule* o){assert(p->codeSize==6884&&p->pCode==rife_private_spirv.data()&&p->pCode[0]==0x07230203);return create(o);}
static VkResult pipeline(VkDevice,VkPipelineCache,uint32_t n,const VkComputePipelineCreateInfo* p,const VkAllocationCallbacks*,VkPipeline* o){assert(n==1&&p->stage.stage==VK_SHADER_STAGE_COMPUTE_BIT&&p->layout&&p->stage.module);return create(o);}
static VkResult set(VkDevice,const VkDescriptorSetAllocateInfo* p,VkDescriptorSet* o){assert(p->descriptorSetCount==1&&p->descriptorPool);if(fail())return VK_ERROR_OUT_OF_HOST_MEMORY;*o=h<VkDescriptorSet>(99);return VK_SUCCESS;}
static void update(VkDevice,uint32_t n,const VkWriteDescriptorSet* w,uint32_t,const VkCopyDescriptorSet*){assert(n==1&&w->dstBinding==1&&w->descriptorType==VK_DESCRIPTOR_TYPE_STORAGE_BUFFER&&w->pBufferInfo->range==1179648);}
static VkResult buffer(VkDevice,const VkBufferCreateInfo* p,const VkAllocationCallbacks*,VkBuffer* o){assert(p->size==1179648&&p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);return create(o);}
static void req(VkDevice,VkBuffer,VkMemoryRequirements* o){o->size=1179648;o->alignment=4096;o->memoryTypeBits=1;}
static VkResult bind(VkDevice,VkBuffer,VkDeviceMemory,VkDeviceSize){return fail()?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS;}
static VkResult map(VkDevice,VkDeviceMemory,VkDeviceSize,VkDeviceSize n,VkMemoryMapFlags,void** o){assert(n==1179648);if(fail())return VK_ERROR_MEMORY_MAP_FAILED;*o=bytes;return VK_SUCCESS;}
static void unmap(VkDevice,VkDeviceMemory){}
static void queue(VkDevice,uint32_t f,uint32_t i,VkQueue* o){assert(f==0&&i==0);*o=h<VkQueue>(3);}
static void families(VkPhysicalDevice,uint32_t* n,VkQueueFamilyProperties* p){*n=1;if(p){p->queueCount=1;p->queueFlags=VK_QUEUE_COMPUTE_BIT;}}
static void memory(VkPhysicalDevice,VkPhysicalDeviceMemoryProperties* p){p->memoryTypeCount=1;p->memoryHeapCount=1;p->memoryTypes[0].propertyFlags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;p->memoryHeaps[0].size=4*1024*1024;}
static void props(VkPhysicalDevice,VkPhysicalDeviceProperties* p){auto& l=p->limits;l.maxComputeWorkGroupSize[0]=l.maxComputeWorkGroupSize[1]=16;l.maxComputeWorkGroupSize[2]=1;l.maxComputeWorkGroupInvocations=bad_limits?255:256;l.maxComputeWorkGroupCount[0]=24;l.maxComputeWorkGroupCount[1]=16;l.maxComputeWorkGroupCount[2]=1;l.maxStorageBufferRange=1179648;l.maxBoundDescriptorSets=l.maxPerStageDescriptorSamplers=l.maxPerStageDescriptorSampledImages=l.maxPerStageDescriptorStorageBuffers=l.maxDescriptorSetSamplers=l.maxDescriptorSetSampledImages=l.maxDescriptorSetStorageBuffers=1;l.maxPerStageResources=2;}
int main(){EarlyCopyDispatch c{};c.get_queue=queue;c.families=families;c.memory_properties=memory;c.create_buffer=buffer;c.destroy_buffer=db;c.requirements=req;c.allocate=alloc;c.free_memory=free_mem;c.bind=bind;c.map=map;c.unmap=unmap;
    EarlyRifeDispatch d{props,sampler,ds,set_layout,dsl,layout,dl,shader,dshader,pipeline,dp,pool,dpool,set,update};EarlyCopyDevice dev{h<VkPhysicalDevice>(1),h<VkDevice>(2),h<VkQueue>(3),0,true,true};
    for(fail_at=1;fail_at<=11;++fail_at){calls=0;EarlyRifePrivateAllocator a(c,d,dev);assert(!a.init()&&!a.ready()&&live==0);assert(a.destroy_unsubmitted());}
    fail_at=0;calls=0;bad_limits=true;{EarlyRifePrivateAllocator a(c,d,dev);assert(!a.init()&&calls==0&&live==0);}bad_limits=false;
    {EarlyRifePrivateAllocator a(c,d,dev);assert(a.init()&&a.ready()&&calls==11&&live==7);assert(a.destroy_unsubmitted()&&live==0&&!a.ready());}
    calls=0;{EarlyRifePrivateAllocator a(c,d,dev);assert(a.init());auto held=a.quarantine_for_recording();assert(held&&held->mapped==bytes&&!a.ready()&&!a.destroy_unsubmitted()&&!a.quarantine_for_recording());}assert(live==7);
}
