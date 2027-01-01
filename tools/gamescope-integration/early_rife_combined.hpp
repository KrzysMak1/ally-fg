#pragma once
#include "early_rife_private_allocator.hpp"
namespace allyfg::gamescope_integration {
struct EarlyRifeCommands {PFN_vkCmdBindPipeline bind_pipeline{};PFN_vkCmdBindDescriptorSets bind_sets{};PFN_vkCmdDispatch dispatch{};};
// Embedded only inside EarlyCopyOwner; the parent's one command/fence/reset
// is sole recording/retirement authority. Never borrow stock resources.
class EarlyRifeCompoundResources {
public:
    static constexpr bool enabled=true;
    EarlyRifeCompoundResources(EarlyCopyDispatch copy,EarlyCopyDevice device,EarlyRifeDispatch vk,EarlyRifeCommands commands) noexcept:
        allocator_(copy,vk,device),commands_(commands){}
private:
    template<class> friend class EarlyCopyOwner;
    bool init() noexcept {return commands_.bind_pipeline&&commands_.bind_sets&&commands_.dispatch&&allocator_.init();}
    void record(VkCommandBuffer cmd,VkImageView view) noexcept {
        auto& r=allocator_.r_;VkDescriptorImageInfo image{r.sampler,view,VK_IMAGE_LAYOUT_GENERAL};
        VkWriteDescriptorSet w{};w.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;w.dstSet=r.set;w.dstBinding=0;w.descriptorCount=1;w.descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;w.pImageInfo=&image;
        allocator_.d_.update(allocator_.dev_.device,1,&w,0,nullptr);
        commands_.bind_pipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,r.pipeline);
        commands_.bind_sets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,r.layout,0,1,&r.set,0,nullptr);
        commands_.dispatch(cmd,rife_capture_groups_x,rife_capture_groups_y,1);
    }
    VkBufferMemoryBarrier host_barrier() const noexcept {
        VkBufferMemoryBarrier b{};b.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;b.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;b.dstAccessMask=VK_ACCESS_HOST_READ_BIT;b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.buffer=allocator_.r_.tensor;b.size=rife_capture_bytes;return b;
    }
    bool valid_words() const noexcept {const auto* p=static_cast<const uint8_t*>(allocator_.r_.mapped);for(size_t i=0;i<rife_capture_bytes;i+=4){uint32_t bits;std::memcpy(&bits,p+i,4);if(!rife_capture_word_valid(bits))return false;}return true;}
    void copy(std::span<uint8_t> dst) const noexcept{std::memcpy(dst.data(),allocator_.r_.mapped,rife_capture_bytes);}
    void cleanup() noexcept{(void)allocator_.destroy_unsubmitted();}
    void quarantine() noexcept{(void)allocator_.quarantine_for_recording();}
    EarlyRifePrivateAllocator allocator_;const EarlyRifeCommands commands_;
};
using EarlyRifeCombinedCopy=EarlyCopyOwner<EarlyRifeCompoundResources>;
}
