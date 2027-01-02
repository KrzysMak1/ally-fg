#pragma once
// Private image and buffer ownership is held by the surrounding two-slot
// stock command owner. No external semaphore, worker, submit or export.
#include "composite_reduced_pair.hpp"
#include <array>
#include <bit>
namespace allyfg::gamescope_integration {
class CompositeReducedCompute final {
    struct Slot { VkBuffer buffer{};VkDeviceMemory memory{};void* mapped=nullptr;VkDescriptorSet set{}; };
    static constexpr VkDeviceSize allocation_cap=2*1024*1024;
public:
    CompositeReducedCompute()=default;
    CompositeReducedCompute(const CompositeReducedCompute&)=delete;
    CompositeReducedCompute& operator=(const CompositeReducedCompute&)=delete;
    bool init(const uint32_t* code,size_t bytes) noexcept {
        if(attempted_)return false;
        attempted_=true;
        if(!code||bytes<20||bytes%4||bytes>1024*1024||code[0]!=0x07230203u||std::endian::native!=std::endian::little)return false;
        auto& vk=g_device.vk;auto dev=g_device.device();
        if(!dev||!g_device.physDev()||!g_device.queue()||!vk.GetDeviceProcAddr||!vk.GetPhysicalDeviceProperties||
           !vk.GetPhysicalDeviceFormatProperties||!vk.GetPhysicalDeviceMemoryProperties||!vk.GetPhysicalDeviceQueueFamilyProperties||
           !vk.CreateSampler||!vk.DestroySampler||!vk.CreateDescriptorSetLayout||!vk.DestroyDescriptorSetLayout||
           !vk.CreatePipelineLayout||!vk.DestroyPipelineLayout||!vk.CreateShaderModule||!vk.CreateComputePipelines||!vk.DestroyPipeline||
           !vk.CreateDescriptorPool||!vk.DestroyDescriptorPool||!vk.AllocateDescriptorSets||!vk.UpdateDescriptorSets||
           !vk.CreateBuffer||!vk.DestroyBuffer||!vk.GetBufferMemoryRequirements||!vk.AllocateMemory||!vk.FreeMemory||
           !vk.BindBufferMemory||!vk.MapMemory||!vk.UnmapMemory||!vk.CmdBindPipeline||!vk.CmdBindDescriptorSets||
           !vk.CmdDispatch||!vk.CmdPipelineBarrier)return false;
        VkPhysicalDeviceProperties props{};vk.GetPhysicalDeviceProperties(g_device.physDev(),&props);const auto& l=props.limits;
        VkFormatProperties format{};vk.GetPhysicalDeviceFormatProperties(g_device.physDev(),VK_FORMAT_B8G8R8A8_UNORM,&format);
        if(!(format.optimalTilingFeatures&VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT)||l.maxStorageBufferRange<rife_capture_bytes||
           l.maxComputeWorkGroupCount[0]<rife_capture_groups_x||l.maxComputeWorkGroupCount[1]<rife_capture_groups_y||
           l.maxComputeWorkGroupCount[2]<1||l.maxComputeWorkGroupSize[0]<rife_capture_local_size||
           l.maxComputeWorkGroupSize[1]<rife_capture_local_size||l.maxComputeWorkGroupSize[2]<1||
           l.maxComputeWorkGroupInvocations<rife_capture_local_size*rife_capture_local_size)return false;
        uint32_t n=0;vk.GetPhysicalDeviceQueueFamilyProperties(g_device.physDev(),&n,nullptr);
        std::array<VkQueueFamilyProperties,64> q{};if(!n||n>q.size()||g_device.queueFamily()>=n)return false;
        vk.GetPhysicalDeviceQueueFamilyProperties(g_device.physDev(),&n,q.data());
        if(n>q.size()||g_device.queueFamily()>=n||!(q[g_device.queueFamily()].queueFlags&VK_QUEUE_COMPUTE_BIT))return false;
        destroy_shader_=reinterpret_cast<PFN_vkDestroyShaderModule>(vk.GetDeviceProcAddr(dev,"vkDestroyShaderModule"));
        if(!destroy_shader_)return false;
        VkSamplerCreateInfo si{};si.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;
        si.magFilter=si.minFilter=VK_FILTER_NEAREST;si.mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST;
        si.addressModeU=si.addressModeV=si.addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        if(vk.CreateSampler(dev,&si,nullptr,&sampler_)!=VK_SUCCESS||!sampler_)return false;
        const std::array<VkDescriptorSetLayoutBinding,2> bindings{{
            {0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},
            {1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}}};
        VkDescriptorSetLayoutCreateInfo dl{};dl.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
        dl.bindingCount=bindings.size();dl.pBindings=bindings.data();
        if(vk.CreateDescriptorSetLayout(dev,&dl,nullptr,&layout_)!=VK_SUCCESS||!layout_)return false;
        VkPipelineLayoutCreateInfo pl{};pl.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;pl.setLayoutCount=1;pl.pSetLayouts=&layout_;
        if(vk.CreatePipelineLayout(dev,&pl,nullptr,&pipeline_layout_)!=VK_SUCCESS||!pipeline_layout_)return false;
        VkShaderModuleCreateInfo sm{};sm.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;sm.codeSize=bytes;sm.pCode=code;
        VkShaderModule shader{};if(vk.CreateShaderModule(dev,&sm,nullptr,&shader)!=VK_SUCCESS||!shader)return false;
        VkComputePipelineCreateInfo cp{};cp.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO;cp.layout=pipeline_layout_;
        cp.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;cp.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;cp.stage.module=shader;cp.stage.pName="main";
        const VkResult res=vk.CreateComputePipelines(dev,VK_NULL_HANDLE,1,&cp,nullptr,&pipeline_);
        destroy_shader_(dev,shader,nullptr);if(res!=VK_SUCCESS||!pipeline_)return false;
        const std::array<VkDescriptorPoolSize,2> sizes{{{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,2},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2}}};
        VkDescriptorPoolCreateInfo dp{};dp.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
        dp.maxSets=2;dp.poolSizeCount=sizes.size();dp.pPoolSizes=sizes.data();
        if(vk.CreateDescriptorPool(dev,&dp,nullptr,&pool_)!=VK_SUCCESS||!pool_)return false;
        const std::array<VkDescriptorSetLayout,2> layouts{layout_,layout_};
        std::array<VkDescriptorSet,2> sets{};
        VkDescriptorSetAllocateInfo da{};da.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
        da.descriptorPool=pool_;da.descriptorSetCount=sets.size();da.pSetLayouts=layouts.data();
        if(vk.AllocateDescriptorSets(dev,&da,sets.data())!=VK_SUCCESS)return false;
        for(size_t i=0;i<slots_.size();++i){auto& s=slots_[i];s.set=sets[i];
            if(!s.set||!allocate(s))return false;
            VkDescriptorBufferInfo b{s.buffer,0,rife_capture_bytes};
            VkWriteDescriptorSet w{};w.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;w.dstSet=s.set;w.dstBinding=1;
            w.descriptorCount=1;w.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;w.pBufferInfo=&b;vk.UpdateDescriptorSets(dev,1,&w,0,nullptr);
        }
        ready_=true;return true;
    }
    bool can_record(size_t i,const CVulkanTexture& t) const noexcept {
        return ready_&&i<slots_.size()&&t.AllyPrivateCompositeCopyTarget()&&t.format()==VK_FORMAT_B8G8R8A8_UNORM;
    }
    // Called only after copyImage retained this exact private texture in
    // the same stock command; slot/descriptor and mapped output are retired.
    void record_after_copy(size_t i,CVulkanCmdBuffer& cmd,CVulkanTexture& image) noexcept {
        auto& vk=g_device.vk;auto& slot=slots_[i];VkDescriptorImageInfo info{sampler_,image.srgbView(),VK_IMAGE_LAYOUT_GENERAL};
        VkWriteDescriptorSet w{};w.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;w.dstSet=slot.set;w.dstBinding=0;
        w.descriptorCount=1;w.descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;w.pImageInfo=&info;
        vk.UpdateDescriptorSets(g_device.device(),1,&w,0,nullptr);
        cmd.prepareSrcImage(&image);cmd.insertBarrier(); // actual stock transfer-write -> shader-read
        vk.CmdBindPipeline(cmd.rawBuffer(),VK_PIPELINE_BIND_POINT_COMPUTE,pipeline_);
        vk.CmdBindDescriptorSets(cmd.rawBuffer(),VK_PIPELINE_BIND_POINT_COMPUTE,pipeline_layout_,0,1,&slot.set,0,nullptr);
        vk.CmdDispatch(cmd.rawBuffer(),rife_capture_groups_x,rife_capture_groups_y,1);
        VkBufferMemoryBarrier b{};b.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
        b.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;b.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.buffer=slot.buffer;b.size=rife_capture_bytes;
        vk.CmdPipelineBarrier(cmd.rawBuffer(),VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&b,0,nullptr);
    }
    std::span<const uint8_t> retired(size_t i)const noexcept{
        if(!ready_||i>=slots_.size()||!slots_[i].mapped)return {};
        return {static_cast<const uint8_t*>(slots_[i].mapped),rife_capture_bytes};
    }
    ~CompositeReducedCompute(){ // surrounding owner only deletes after exact command reset
        auto& vk=g_device.vk;auto dev=g_device.device();
        if(pool_)vk.DestroyDescriptorPool(dev,pool_,nullptr);
        for(auto& s:slots_){if(s.mapped)vk.UnmapMemory(dev,s.memory);if(s.buffer)vk.DestroyBuffer(dev,s.buffer,nullptr);if(s.memory)vk.FreeMemory(dev,s.memory,nullptr);}
        if(pipeline_)vk.DestroyPipeline(dev,pipeline_,nullptr);
        if(pipeline_layout_)vk.DestroyPipelineLayout(dev,pipeline_layout_,nullptr);
        if(layout_)vk.DestroyDescriptorSetLayout(dev,layout_,nullptr);
        if(sampler_)vk.DestroySampler(dev,sampler_,nullptr);
    }
private:
    bool allocate(Slot& s) noexcept {
        auto& vk=g_device.vk;auto dev=g_device.device();
        VkBufferCreateInfo bi{};bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        bi.size=rife_capture_bytes;bi.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        if(vk.CreateBuffer(dev,&bi,nullptr,&s.buffer)!=VK_SUCCESS||!s.buffer)return false;
        VkMemoryRequirements req{};vk.GetBufferMemoryRequirements(dev,s.buffer,&req);
        if(req.size<rife_capture_bytes||req.size>allocation_cap||!req.alignment)return false;
        VkPhysicalDeviceMemoryProperties mem{};vk.GetPhysicalDeviceMemoryProperties(g_device.physDev(),&mem);
        constexpr auto desired=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        uint32_t n=0;for(;n<mem.memoryTypeCount&&n<32;++n)if((req.memoryTypeBits&(1u<<n))&&(mem.memoryTypes[n].propertyFlags&desired)==desired)break;
        if(n>=mem.memoryTypeCount||n>=32)return false;
        VkMemoryAllocateInfo ma{};ma.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;ma.allocationSize=req.size;ma.memoryTypeIndex=n;
        if(vk.AllocateMemory(dev,&ma,nullptr,&s.memory)!=VK_SUCCESS||!s.memory)return false;
        return vk.BindBufferMemory(dev,s.buffer,s.memory,0)==VK_SUCCESS&&vk.MapMemory(dev,s.memory,0,VK_WHOLE_SIZE,0,&s.mapped)==VK_SUCCESS&&s.mapped;
    }
    bool attempted_=false,ready_=false;
    std::array<Slot,2> slots_{};VkSampler sampler_{};VkDescriptorSetLayout layout_{};VkPipelineLayout pipeline_layout_{};
    VkPipeline pipeline_{};VkDescriptorPool pool_{};PFN_vkDestroyShaderModule destroy_shader_{};
};
}
