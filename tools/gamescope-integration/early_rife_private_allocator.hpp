#pragma once
#include "early_private_copy.hpp"
#include "rife_private_spirv.hpp"
#include "rife_capture_profile.hpp"
namespace allyfg::gamescope_integration {
struct EarlyRifeDispatch {
    PFN_vkGetPhysicalDeviceProperties properties{};
    PFN_vkCreateSampler sampler{};PFN_vkDestroySampler destroy_sampler{};
    PFN_vkCreateDescriptorSetLayout set_layout{};PFN_vkDestroyDescriptorSetLayout destroy_set_layout{};
    PFN_vkCreatePipelineLayout layout{};PFN_vkDestroyPipelineLayout destroy_layout{};
    PFN_vkCreateShaderModule shader{};PFN_vkDestroyShaderModule destroy_shader{};
    PFN_vkCreateComputePipelines pipeline{};PFN_vkDestroyPipeline destroy_pipeline{};
    PFN_vkCreateDescriptorPool pool{};PFN_vkDestroyDescriptorPool destroy_pool{};
    PFN_vkAllocateDescriptorSets set{};PFN_vkUpdateDescriptorSets update{};
};
struct EarlyRifeResources {VkSampler sampler{};VkDescriptorSetLayout set_layout{};VkPipelineLayout layout{};VkPipeline pipeline{};VkDescriptorPool pool{};VkDescriptorSet set{};VkBuffer tensor{};VkDeviceMemory memory{};void* mapped{};};
// Actual private allocation, no command/source or stock descriptor access.
// Once handed to a future recorder, this allocator cannot prove retirement;
// it deliberately quarantines rather than freeing possibly live handles.
class EarlyRifePrivateAllocator {
public:
    EarlyRifePrivateAllocator(EarlyCopyDispatch copy,EarlyRifeDispatch dispatch,EarlyCopyDevice device) noexcept:c_(copy),d_(dispatch),dev_(device),owner_(std::this_thread::get_id()){}
    EarlyRifePrivateAllocator(const EarlyRifePrivateAllocator&)=delete;
    EarlyRifePrivateAllocator& operator=(const EarlyRifePrivateAllocator&)=delete;
    ~EarlyRifePrivateAllocator(){if(!handed_&&owner_==std::this_thread::get_id())clean();}
    bool init() noexcept {
        if(owner_!=std::this_thread::get_id()||attempted_)return false;
        attempted_=true;
        if(!dev_.device||!dev_.physical||!dev_.queue||!functions()||std::endian::native!=std::endian::little)return false;
        uint32_t n=0;c_.families(dev_.physical,&n,nullptr);if(!n||n>64||dev_.family>=n)return false;
        std::array<VkQueueFamilyProperties,64> q{};auto expected=n;c_.families(dev_.physical,&n,q.data());
        if(n!=expected||!q[dev_.family].queueCount||!(q[dev_.family].queueFlags&VK_QUEUE_COMPUTE_BIT))return false;
        VkQueue actual{};c_.get_queue(dev_.device,dev_.family,0,&actual);if(actual!=dev_.queue)return false;
        VkPhysicalDeviceProperties props{};d_.properties(dev_.physical,&props);auto& l=props.limits;
        if(l.maxComputeWorkGroupSize[0]<16||l.maxComputeWorkGroupSize[1]<16||!l.maxComputeWorkGroupSize[2]||l.maxComputeWorkGroupInvocations<256||l.maxComputeWorkGroupCount[0]<24||l.maxComputeWorkGroupCount[1]<16||!l.maxComputeWorkGroupCount[2]||l.maxStorageBufferRange<rife_capture_bytes||!l.maxBoundDescriptorSets||!l.maxPerStageDescriptorSamplers||!l.maxPerStageDescriptorSampledImages||!l.maxPerStageDescriptorStorageBuffers||!l.maxDescriptorSetSamplers||!l.maxDescriptorSetSampledImages||!l.maxDescriptorSetStorageBuffers||l.maxPerStageResources<2)return false;
        auto fail=[&]() noexcept{clean();return false;};auto dev=dev_.device;
        VkSamplerCreateInfo si{};si.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;si.magFilter=si.minFilter=VK_FILTER_NEAREST;si.mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST;si.addressModeU=si.addressModeV=si.addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        std::array<VkDescriptorSetLayoutBinding,2> bindings{{{0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},{1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}}};
        VkDescriptorSetLayoutCreateInfo sli{};sli.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;sli.bindingCount=2;sli.pBindings=bindings.data();
        if(d_.sampler(dev,&si,nullptr,&r_.sampler)!=VK_SUCCESS||!r_.sampler||d_.set_layout(dev,&sli,nullptr,&r_.set_layout)!=VK_SUCCESS||!r_.set_layout)return fail();
        VkPipelineLayoutCreateInfo pli{};pli.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;pli.setLayoutCount=1;pli.pSetLayouts=&r_.set_layout;
        if(d_.layout(dev,&pli,nullptr,&r_.layout)!=VK_SUCCESS||!r_.layout)return fail();
        VkShaderModuleCreateInfo sm{};sm.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;sm.codeSize=rife_private_spirv.size()*4;sm.pCode=rife_private_spirv.data();VkShaderModule shader{};
        if(d_.shader(dev,&sm,nullptr,&shader)!=VK_SUCCESS||!shader)return fail();
        VkComputePipelineCreateInfo pi{};pi.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO;pi.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;pi.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;pi.stage.module=shader;pi.stage.pName="main";pi.layout=r_.layout;
        auto result=d_.pipeline(dev,VK_NULL_HANDLE,1,&pi,nullptr,&r_.pipeline);d_.destroy_shader(dev,shader,nullptr);if(result!=VK_SUCCESS||!r_.pipeline)return fail();
        std::array<VkDescriptorPoolSize,2> sizes{{{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1}}};VkDescriptorPoolCreateInfo pool{};pool.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;pool.maxSets=1;pool.poolSizeCount=2;pool.pPoolSizes=sizes.data();
        if(d_.pool(dev,&pool,nullptr,&r_.pool)!=VK_SUCCESS||!r_.pool)return fail();
        VkDescriptorSetAllocateInfo set{};set.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;set.descriptorPool=r_.pool;set.descriptorSetCount=1;set.pSetLayouts=&r_.set_layout;
        if(d_.set(dev,&set,&r_.set)!=VK_SUCCESS||!r_.set)return fail();
        VkBufferCreateInfo b{};b.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;b.size=rife_capture_bytes;b.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;b.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        if(c_.create_buffer(dev,&b,nullptr,&r_.tensor)!=VK_SUCCESS||!r_.tensor)return fail();
        VkMemoryRequirements req{};c_.requirements(dev,r_.tensor,&req);if(req.size<rife_capture_bytes||req.size>2*1024*1024||!req.alignment||!req.memoryTypeBits)return fail();
        VkPhysicalDeviceMemoryProperties mem{};c_.memory_properties(dev_.physical,&mem);if(mem.memoryTypeCount>VK_MAX_MEMORY_TYPES||mem.memoryHeapCount>VK_MAX_MEMORY_HEAPS)return fail();
        uint32_t type=UINT32_MAX;for(uint32_t i=0;i<mem.memoryTypeCount;++i){auto& m=mem.memoryTypes[i];constexpr auto flags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;if((req.memoryTypeBits&(1u<<i))&&(m.propertyFlags&flags)==flags&&m.heapIndex<mem.memoryHeapCount&&mem.memoryHeaps[m.heapIndex].size>=req.size){type=i;break;}}
        if(type==UINT32_MAX)return fail();
        VkMemoryAllocateInfo a{};a.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;a.allocationSize=req.size;a.memoryTypeIndex=type;
        if(c_.allocate(dev,&a,nullptr,&r_.memory)!=VK_SUCCESS||!r_.memory||c_.bind(dev,r_.tensor,r_.memory,0)!=VK_SUCCESS||c_.map(dev,r_.memory,0,rife_capture_bytes,0,&r_.mapped)!=VK_SUCCESS||!r_.mapped)return fail();
        VkDescriptorBufferInfo info{r_.tensor,0,rife_capture_bytes};VkWriteDescriptorSet w{};w.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;w.dstSet=r_.set;w.dstBinding=1;w.descriptorCount=1;w.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;w.pBufferInfo=&info;d_.update(dev,1,&w,0,nullptr);
        ready_=true;return true;
    }
    bool ready() const noexcept{return ready_&&!handed_;}
    // Future command owner must implement exact fence/reset retirement before
    // this transfer can be used. No reset/recycle or actual recording here.
    std::optional<EarlyRifeResources> quarantine_for_recording() noexcept {if(owner_!=std::this_thread::get_id()||!ready())return {};handed_=true;return r_;}
    bool destroy_unsubmitted() noexcept{if(owner_!=std::this_thread::get_id()||handed_)return false;clean();return true;}
private:
    friend class EarlyRifeCompoundResources;
    bool functions() const noexcept{return c_.get_queue&&c_.families&&c_.memory_properties&&c_.create_buffer&&c_.destroy_buffer&&c_.requirements&&c_.allocate&&c_.free_memory&&c_.bind&&c_.map&&c_.unmap&&d_.properties&&d_.sampler&&d_.destroy_sampler&&d_.set_layout&&d_.destroy_set_layout&&d_.layout&&d_.destroy_layout&&d_.shader&&d_.destroy_shader&&d_.pipeline&&d_.destroy_pipeline&&d_.pool&&d_.destroy_pool&&d_.set&&d_.update;}
    void clean() noexcept{auto dev=dev_.device;if(r_.pool)d_.destroy_pool(dev,r_.pool,nullptr);if(r_.pipeline)d_.destroy_pipeline(dev,r_.pipeline,nullptr);if(r_.layout)d_.destroy_layout(dev,r_.layout,nullptr);if(r_.set_layout)d_.destroy_set_layout(dev,r_.set_layout,nullptr);if(r_.sampler)d_.destroy_sampler(dev,r_.sampler,nullptr);if(r_.mapped)c_.unmap(dev,r_.memory);if(r_.tensor)c_.destroy_buffer(dev,r_.tensor,nullptr);if(r_.memory)c_.free_memory(dev,r_.memory,nullptr);r_={};ready_=false;}
    const EarlyCopyDispatch c_;const EarlyRifeDispatch d_;const EarlyCopyDevice dev_;const std::thread::id owner_;EarlyRifeResources r_{};bool attempted_=false,ready_=false,handed_=false;
};
}
