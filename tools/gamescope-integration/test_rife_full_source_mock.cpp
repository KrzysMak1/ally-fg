#include "AllyFG/stock_rife_full_source.hpp"
#include <cassert>
#include <unordered_map>
#include <vector>
using namespace allyfg::gamescope_integration;
namespace {
uintptr_t next_id=1;template<class H> H handle(){if constexpr(std::is_pointer_v<H>)return reinterpret_cast<H>(++next_id);else return static_cast<H>(++next_id);}
VkDevice device=handle<VkDevice>();VkPhysicalDevice physical=handle<VkPhysicalDevice>();VkQueue queue=handle<VkQueue>();
VkCommandBuffer raw=handle<VkCommandBuffer>();VkImage image=handle<VkImage>();VkImageView view=handle<VkImageView>();
std::unordered_map<VkDeviceMemory,std::vector<uint8_t>> memory;
std::unordered_map<VkBuffer,VkDeviceMemory> buffer_memory;
std::array<uint8_t,64> app_pixels{};
unsigned copies=0,barriers=0;bool fail_alloc=false,prepared=false;
VKAPI_ATTR VkResult VKAPI_CALL create_buffer(VkDevice,const VkBufferCreateInfo* p,const VkAllocationCallbacks*,VkBuffer* o){assert(p->size==RifeFullSourceCopy::max_bytes&&p->usage==VK_BUFFER_USAGE_TRANSFER_DST_BIT&&p->sharingMode==VK_SHARING_MODE_EXCLUSIVE);*o=handle<VkBuffer>();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL destroy_buffer(VkDevice,VkBuffer b,const VkAllocationCallbacks*){buffer_memory.erase(b);}
VKAPI_ATTR void VKAPI_CALL req(VkDevice,VkBuffer,VkMemoryRequirements* o){*o={RifeFullSourceCopy::max_bytes,16,1};}
VKAPI_ATTR void VKAPI_CALL memprops(VkPhysicalDevice,VkPhysicalDeviceMemoryProperties* o){*o={};o->memoryTypeCount=1;o->memoryTypes[0].propertyFlags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;}
VKAPI_ATTR VkResult VKAPI_CALL alloc(VkDevice,const VkMemoryAllocateInfo* p,const VkAllocationCallbacks*,VkDeviceMemory* o){if(fail_alloc)return VK_ERROR_OUT_OF_DEVICE_MEMORY;*o=handle<VkDeviceMemory>();memory[*o].resize(p->allocationSize);return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL free_mem(VkDevice,VkDeviceMemory m,const VkAllocationCallbacks*){assert(memory.erase(m)==1);}
VKAPI_ATTR VkResult VKAPI_CALL bind(VkDevice,VkBuffer b,VkDeviceMemory m,VkDeviceSize o){assert(o==0);buffer_memory[b]=m;return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL map(VkDevice,VkDeviceMemory m,VkDeviceSize,VkDeviceSize,VkMemoryMapFlags,void** o){*o=memory.at(m).data();return VK_SUCCESS;}
VKAPI_ATTR void VKAPI_CALL unmap(VkDevice,VkDeviceMemory m){assert(memory.contains(m));}
VKAPI_ATTR void VKAPI_CALL copy(VkCommandBuffer c,VkImage img,VkImageLayout l,VkBuffer b,uint32_t n,const VkBufferImageCopy* p){assert(prepared&&c==raw&&img==image&&l==VK_IMAGE_LAYOUT_GENERAL&&n==1&&p->imageExtent.width==4&&p->imageExtent.height==4&&p->imageExtent.depth==1&&p->bufferOffset==0&&p->bufferRowLength==0&&p->bufferImageHeight==0&&p->imageSubresource.aspectMask==VK_IMAGE_ASPECT_COLOR_BIT&&p->imageSubresource.layerCount==1);std::copy(app_pixels.begin(),app_pixels.end(),memory.at(buffer_memory.at(b)).begin());++copies;}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL get_proc(VkDevice,const char* s){return std::string_view(s)=="vkCmdCopyImageToBuffer"?reinterpret_cast<PFN_vkVoidFunction>(copy):nullptr;}
VKAPI_ATTR void VKAPI_CALL barrier(VkCommandBuffer c,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags,uint32_t,const VkMemoryBarrier*,uint32_t n,const VkBufferMemoryBarrier* b,uint32_t,const VkImageMemoryBarrier*){assert(c==raw&&src==VK_PIPELINE_STAGE_TRANSFER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT&&n==1&&b->size==64&&b->srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT&&b->srcQueueFamilyIndex==VK_QUEUE_FAMILY_IGNORED&&b->dstQueueFamilyIndex==VK_QUEUE_FAMILY_IGNORED);++barriers;}
}
CVulkanDevice g_device{};
VkDevice CVulkanDevice::device(){return ::device;}VkPhysicalDevice CVulkanDevice::physDev(){return physical;}VkQueue CVulkanDevice::queue(){return ::queue;}uint32_t CVulkanDevice::queueFamily(){return 0;}
VkQueue CVulkanCmdBuffer::queue(){return ::queue;}uint32_t CVulkanCmdBuffer::queueFamily(){return 0;}VkCommandBuffer CVulkanCmdBuffer::rawBuffer(){return raw;}
uint32_t CVulkanTexture::width(){return 4;}uint32_t CVulkanTexture::height(){return 4;}uint32_t CVulkanTexture::depth(){return 1;}uint32_t CVulkanTexture::contentWidth(){return 4;}uint32_t CVulkanTexture::contentHeight(){return 4;}
VkFormat CVulkanTexture::format() const{return VK_FORMAT_B8G8R8A8_UNORM;}bool CVulkanTexture::transferSrc() const{return true;}bool CVulkanTexture::outputImage(){return false;}bool CVulkanTexture::externalImage(){return true;}bool CVulkanTexture::isYcbcr() const{return false;}
VkImage CVulkanTexture::vkImage(){return image;}VkImageView CVulkanTexture::srgbView(){return view;}void* CVulkanTexture::GetBackendFb(){return this;}
bool gamescope::CTimeline::IsValid() const{return true;}uint64_t gamescope::CAcquireTimelinePoint::GetPoint() const{return 7;}
std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline(){static auto t=std::make_shared<gamescope::CTimeline>();return t;}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CAcquireTimelinePoint::GetTimeline() const{return const_cast<gamescope::CAcquireTimelinePoint*>(this)->GetTimeline();}
const std::shared_ptr<gamescope::CTimeline>& gamescope::CReleaseTimelinePoint::GetTimeline() const{static auto t=std::make_shared<gamescope::CTimeline>();return t;}
int main(){
    setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);auto& vk=g_device.vk;
    vk.GetDeviceProcAddr=get_proc;vk.CreateBuffer=create_buffer;vk.DestroyBuffer=destroy_buffer;vk.GetBufferMemoryRequirements=req;
    vk.GetPhysicalDeviceMemoryProperties=memprops;vk.AllocateMemory=alloc;vk.FreeMemory=free_mem;vk.BindBufferMemory=bind;vk.MapMemory=map;vk.UnmapMemory=unmap;vk.CmdPipelineBarrier=barrier;
    {RifeFullSourceCopy f;fail_alloc=true;assert(!f.init());fail_alloc=false;}assert(memory.empty());
    SnapshotSlots slots;RifeFullSourceCopy full;assert(full.init());assert(memory.size()==2);
    auto store=std::make_unique<RifeFullPairStore>();assert(store->init());
    Domain domain{42,3,7,8,9,4,4,true};assert(store->arm({domain,5,11,12,13},6));
    auto tex=std::make_shared<CVulkanTexture>();auto acq=std::make_shared<gamescope::CAcquireTimelinePoint>();auto rel=std::make_shared<gamescope::CReleaseTimelinePoint>();
    auto* surface=reinterpret_cast<wlr_surface*>(0x1000);
    FrameInfo_t::AllyFgBase tag{42,3,1,surface,tex.get(),acq,rel,raw_source_color(std::nullopt,false)};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR,{}};CVulkanCmdBuffer cmd;
    tex->proof=RawSampleCapability{{image,view,VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_SAMPLED_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,{},7,1},VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT|VK_FORMAT_FEATURE_TRANSFER_SRC_BIT};
    const auto now=RifeStage4Adapter::monotonic_now();const uint64_t pts=now-100000000,deadline=now+10000000000ull;
    auto current=[](const RifePairIdentity&,uint64_t revocation) noexcept{return revocation==6;};
    std::vector<uint8_t> reduced(rife_input_bytes);
    auto fill_reduced=[&](uint32_t val){for(size_t i=0;i<reduced.size();i+=4)std::memcpy(reduced.data()+i,&val,4);};
    // Use real Stage5/7 SDR evidence and view enum (LINEAR=0, SRGB=1).
    // Any rejected color must leave the slot and Vulkan copy untouched.
    {auto t=slots.reserve();assert(t);tex->allyFgSourceCommit=1;tex->queueFamily=0;cmd.allyFgTransferWait=true;prepared=true;
        RealCommit r{domain,1,pts,true,true,false,true};
        auto reject=[&]{assert(!full.record_prepared(slots,*t,cmd,tag,layer,5,6,r));assert(copies==0);};
        for(auto cs:{VK_COLOR_SPACE_HDR10_ST2084_EXT,VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT,VK_COLOR_SPACE_MAX_ENUM_KHR}){
            tag.color=raw_source_color(cs,false);reject();}
        tag.color={};reject();tag.color=raw_source_color({},true);reject();
        tag.color=raw_source_color({},false);layer.hdr_metadata_blob=std::make_shared<int>(1);reject();layer.hdr_metadata_blob.reset();
        layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;reject();layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;
        layer.opacity=std::bit_cast<float>(0x7fc00000u);reject();layer.opacity=0.5f;reject();layer.opacity=1.0f;
        assert(slots.abort_record(*t));
    }
    // Wrong raw format capability and mismatching source owner must never record.
    {auto t=slots.reserve();assert(t);tex->allyFgSourceCommit=1;tex->queueFamily=0;cmd.allyFgTransferWait=true;prepared=true;
        auto bad=domain;bad.window_seq=99;
        assert(!full.record_prepared(slots,*t,cmd,tag,layer,5,6,RealCommit{bad,1,pts,true,true,false,true}));
        tex->proof->features&=~VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
        assert(!full.record_prepared(slots,*t,cmd,tag,layer,5,6,RealCommit{domain,1,pts,true,true,false,true}));
        tex->proof->features|=VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
        assert(slots.abort_record(*t)&&copies==0);
    }
    auto add=[&](uint64_t id,uint64_t seq,uint8_t val){
        auto t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=id;tex->queueFamily=0;cmd.allyFgTransferWait=true;prepared=true;
        app_pixels.fill(val);RealCommit r{domain,id,pts+id*1000000,true,true,false,true};
        assert(full.record_prepared(slots,*t,cmd,tag,layer,5,6,r));
        assert(!full.copy_completed(slots,*t,RifeFullStamp{*t,5,seq,r,6},std::span<uint8_t>(app_pixels)));
        assert(slots.submitted(*t)&&full.submitted(slots,*t,seq));
        assert(!full.seal(slots,*t,seq,5,6,domain)); // no completion yet
        app_pixels.fill(0xff); // source may be reused after stock release
        assert(full.note_completed_after_reset(seq));assert(full.seal(slots,*t,seq,5,6,domain));assert(slots.completed(*t,true));
        return *t;
    };
    fill_reduced(0x3e800000);auto a=add(1,11,0x21);auto reduced_a=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,11,RealCommit{domain,1,pts+1000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,reduced_a,{},current)==RifeCaptureStatus::Seed);assert(slots.reclaim(a.index));
    fill_reduced(0x3f000000);auto b=add(2,12,0x42);RifePairIdentity key{domain,{5,1,2,pts+1000000,pts+2000000,0,deadline},1};
    // Pair gap >=2; use a different exact timestamps via id3 rather than invalid midpoint.
    auto reduced_b=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,12,RealCommit{domain,2,pts+2000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,reduced_b,key,current)==RifeCaptureStatus::Seed);assert(slots.reclaim(b.index));
    fill_reduced(0x3f400000);auto c=add(4,13,0x63);key={domain,{5,2,4,pts+2000000,pts+4000000,pts+3000000,deadline},2};
    auto reduced_c=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,13,RealCommit{domain,4,pts+4000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,reduced_c,key,current)==RifeCaptureStatus::Ready);assert(slots.reclaim(c.index));
    fill_reduced(0);unsigned seen=0;auto use=[&](RifeOwnedFullPair v) noexcept {assert(v.identity==key&&v.a_stamp.ticket==b&&v.b_stamp.ticket==c&&v.a_stamp.stock_sequence==12&&v.b_stamp.stock_sequence==13);assert(v.a_native.size()==64&&v.b_native.size()==64&&v.a_native.front()==0x42&&v.b_native.back()==0x63);assert(v.a_reduced.size()==rife_input_bytes&&v.b_reduced.size()==rife_input_bytes);uint32_t ra=0,rb=0;std::memcpy(&ra,v.a_reduced.data(),4);std::memcpy(&rb,v.b_reduced.data(),4);assert(ra==0x3f000000&&rb==0x3f400000);++seen;return true;};
    assert(store->consume(key,current,use)&&seen==1);assert(!store->consume(key,current,use));
    // Reduced bytes from a different sequence cannot be joined to full native data.
    auto d=add(6,14,0x77);auto wrong=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,999,RealCommit{domain,6,pts+6000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,wrong,{},current)==RifeCaptureStatus::Dropped);assert(slots.reclaim(d.index));
    auto e=add(8,15,0x88);auto wrong_stamp=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,15,RealCommit{domain,99,pts+8000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,wrong_stamp,{},current)==RifeCaptureStatus::Dropped);assert(slots.reclaim(e.index));
    auto f=add(10,16,0x99);fill_reduced(0x7fc00000);auto nan=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,16,RealCommit{domain,10,pts+10000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,nan,{},current)==RifeCaptureStatus::Dropped);assert(slots.reclaim(f.index));fill_reduced(0);
    auto h=add(11,17,0xab);auto revoked=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{return RifeReducedCapture{{t,5,17,RealCommit{domain,11,pts+11000000,true,true,false,true},7},reduced};};
    assert(store->capture_latest(slots,full,revoked,{},current)==RifeCaptureStatus::Dropped);assert(slots.reclaim(h.index));
    auto g=add(12,18,0xaa);auto canceled=[&](auto t) noexcept -> std::optional<RifeReducedCapture>{store->disarm();return RifeReducedCapture{{t,5,18,RealCommit{domain,12,pts+12000000,true,true,false,true},6},reduced};};
    assert(store->capture_latest(slots,full,canceled,{},current)==RifeCaptureStatus::Unqualified);assert(slots.reclaim(g.index));
    assert(!store->arm({domain,5,11,12,13},6));
    // Exact completion but changed owner revocation is terminal: reverting
    // to the old token must not republish a discarded capture.
    {auto t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=13;
        RealCommit r{domain,13,pts+13000000,true,true,false,true};
        tag.color=raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false); // actual explicit SDR also qualifies
        assert(full.record_prepared(slots,*t,cmd,tag,layer,5,6,r));assert(slots.submitted(*t)&&full.submitted(slots,*t,19));
        assert(!full.seal(slots,*t,19,5,7,domain)); // even before completion, irrevocably discard
        assert(full.note_completed_after_reset(19));assert(!full.seal(slots,*t,19,5,6,domain));
        assert(slots.completed(*t,false));
        // The newer observed revocation is also a watermark for new copies.
        t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=14;r.commit_id=14;r.ready_ns=pts+14000000;
        assert(!full.record_prepared(slots,*t,cmd,tag,layer,5,6,r));assert(slots.abort_record(*t));
    }
    // A changed domain after completion is also terminal. Fresh later
    // capture with current generation/revocation remains separately usable.
    {auto t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=15;
        RealCommit r{domain,15,pts+15000000,true,true,false,true};
        assert(full.record_prepared(slots,*t,cmd,tag,layer,6,7,r));assert(slots.submitted(*t)&&full.submitted(slots,*t,20));
        assert(full.note_completed_after_reset(20));auto mismatch=domain;++mismatch.geometry_epoch;
        assert(!full.seal(slots,*t,20,6,7,mismatch));assert(!full.seal(slots,*t,20,6,7,domain));assert(slots.completed(*t,false));
        t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=16;r.commit_id=16;r.ready_ns=pts+16000000;
        assert(full.record_prepared(slots,*t,cmd,tag,layer,6,7,r));assert(slots.submitted(*t)&&full.submitted(slots,*t,21));
        assert(full.note_completed_after_reset(21));assert(full.seal(slots,*t,21,6,7,domain));assert(slots.completed(*t,false));
        t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=17;r.commit_id=17;r.ready_ns=pts+17000000;
        assert(full.record_prepared(slots,*t,cmd,tag,layer,6,7,r));assert(slots.submitted(*t)&&full.submitted(slots,*t,22));
        assert(full.note_completed_after_reset(22));assert(!full.seal(slots,*t,22,7,7,domain));assert(!full.seal(slots,*t,22,6,7,domain));assert(slots.completed(*t,false));
        t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=18;r.commit_id=18;r.ready_ns=pts+18000000;
        assert(!full.record_prepared(slots,*t,cmd,tag,layer,6,7,r));assert(slots.abort_record(*t));
    }
    assert(copies==12&&barriers==12);assert(full.shutdown_after_worker_join(slots));assert(memory.empty());
    // Unknown submit/retirement must quarantine rather than free mapped buffers.
    {RifeFullSourceCopy unknown;assert(unknown.init());auto t=slots.reserve();assert(t);tag.commit_id=tex->allyFgSourceCommit=7;
        assert(unknown.record_prepared(slots,*t,cmd,tag,layer,5,6,RealCommit{domain,7,pts+7000000,true,true,false,true}));
        assert(!unknown.shutdown_after_worker_join(slots));assert(memory.size()==2);}
    assert(memory.size()==2);memory.clear();buffer_memory.clear(); // only fake mock handles
    std::puts("PASS exact stock full source copy, own A/B after reuse, reduced/sequence and retirement refusals");
}
