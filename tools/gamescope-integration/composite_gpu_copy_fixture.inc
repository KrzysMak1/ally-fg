// Actual stock command fragments inserted by verify_composite_gpu_copy_source.py.
#include "rc.h"
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cassert>
#include <bit>
#include <array>
#include <span>
#include <map>
#include <unordered_map>
#include <vector>
#include <new>
#include <cstdio>
#include "composite_gpu_copy_stamp.hpp"
using namespace allyfg::gamescope_integration;
constexpr uint32_t DRM_FORMAT_ARGB8888=1;
static uintptr_t next_handle=100;
template<class H> H handle(){if constexpr(std::is_pointer_v<H>)return reinterpret_cast<H>(++next_handle);else return static_cast<H>(++next_handle);}
static unsigned created=0,destroyed=0,cap_cleanup=0,copies=0,barriers=0;
static bool fail_init=false,force_alloc_failure=false;
static VkDeviceSize req_bytes=32;
static uint32_t mem_type=0;
static VkImage expected_output{},expected_base{};
static std::vector<VkImageMemoryBarrier> seen_barriers;
struct CVulkanDevice {
    VkDevice device(){return reinterpret_cast<VkDevice>(1);}
    VkQueue queue(){return reinterpret_cast<VkQueue>(2);}
    uint32_t queueFamily(){return 5;}
    bool supportsModifiers(){return true;}
    struct {
        void DestroyImage(VkDevice,VkImage image,const VkAllocationCallbacks*){assert(image);++cap_cleanup;}
        void CmdCopyImage(VkCommandBuffer cmd,VkImage in,VkImageLayout il,VkImage out,VkImageLayout ol,uint32_t n,const VkImageCopy* copy){
            assert(cmd&&in==expected_output&&in!=expected_base&&in!=out&&ol==VK_IMAGE_LAYOUT_GENERAL&&il==VK_IMAGE_LAYOUT_GENERAL&&n==1);
            assert(copy->srcSubresource.layerCount==1&&copy->dstSubresource.layerCount==1&&copy->extent.width==4&&copy->extent.height==2&&copy->extent.depth==1);
            assert(std::any_of(seen_barriers.begin(),seen_barriers.end(),[&](const auto& b){return b.image==in&&(b.srcAccessMask&VK_ACCESS_SHADER_WRITE_BIT)&&(b.dstAccessMask&VK_ACCESS_TRANSFER_READ_BIT);}));
            assert(std::any_of(seen_barriers.begin(),seen_barriers.end(),[&](const auto& b){return b.image==out&&b.oldLayout==VK_IMAGE_LAYOUT_UNDEFINED&&b.newLayout==VK_IMAGE_LAYOUT_GENERAL;}));
            ++copies;
        }
        void CmdPipelineBarrier(VkCommandBuffer cmd,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags,uint32_t,const VkMemoryBarrier*,uint32_t,const VkBufferMemoryBarrier*,uint32_t n,const VkImageMemoryBarrier* image){
            assert(cmd&&src==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT&&dst==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);++barriers;
            if(n)seen_barriers.insert(seen_barriers.end(),image,image+n);
        }
    } vk;
};
CVulkanDevice g_device;
struct Backend {VkImageLayout GetPresentLayout(){return VK_IMAGE_LAYOUT_GENERAL;}};
Backend* GetBackend(){static Backend b;return &b;}
class CVulkanTexture:public gamescope::RcObjectOverridable {
    VkImage m_vkImage{};VkImageView view_{};bool m_allyPrivateCompositeCopyTarget=false;
    bool external_=false,output_=false,transfer_=true;uint32_t w_=4,h_=2;
public:
    struct createFlags {bool bSampled=false,bTransferSrc=false,bTransferDst=false,bFlippable=false,bExportable=false,bMappable=false,bLinear=false,bStorage=false,bOutputImage=false,bColorAttachment=false;VkImageType imageType=VK_IMAGE_TYPE_2D;};
    uint32_t queueFamily=VK_QUEUE_FAMILY_IGNORED;
    CVulkanTexture()=default;
    CVulkanTexture(bool output,bool external):m_vkImage(handle<VkImage>()),view_(handle<VkImageView>()),external_(external),output_(output){}
    ~CVulkanTexture(){if(m_allyPrivateCompositeCopyTarget){++destroyed;assert(m_vkImage);}}
    bool BInit(uint32_t width,uint32_t height,uint32_t depth,uint32_t drmFormat,createFlags flags,void* pDMA,uint32_t contentWidth,uint32_t contentHeight,void* pExistingImageToReuseMemory,void* pBackendFb,VkDeviceSize allyPrivateAllocationCap){
// CAP_FLAGS
        if(fail_init)return false;
        m_vkImage=handle<VkImage>();
        struct {VkDeviceSize alignment=16;} memRequirements;
        VkMemoryAllocateInfo allocInfo{};allocInfo.allocationSize=req_bytes;allocInfo.memoryTypeIndex=mem_type;
// CAP_MEMORY
        if(force_alloc_failure){
// CAP_FAILURE
            return false;
        }
        m_allyPrivateCompositeCopyTarget=allyPrivateAllocationCap!=0;view_=handle<VkImageView>();w_=width;h_=height;++created;return true;
    }
    bool AllyPrivateCompositeCopyTarget()const{return m_allyPrivateCompositeCopyTarget;}
    bool outputImage(){return output_;}bool externalImage(){return external_;}bool transferSrc()const{return transfer_;}
    void* GetBackendFb(){return external_?this:nullptr;}void* mappedData(){return nullptr;}
    VkFormat format()const{return VK_FORMAT_B8G8R8A8_UNORM;}uint32_t width(){return w_;}uint32_t height(){return h_;}uint32_t depth(){return 1;}
    uint32_t contentWidth(){return w_;}uint32_t contentHeight(){return h_;}VkDeviceSize totalSize()const{return 32;}
    VkImage vkImage(){return m_vkImage;}VkImageView srgbView(){return view_;}VkImageView linearView(){return view_;}
};
// TEXTURE_STATE
class CVulkanCmdBuffer {
    CVulkanDevice* m_device=&g_device;VkCommandBuffer m_cmdBuffer=reinterpret_cast<VkCommandBuffer>(3);
    VkQueue m_queue=g_device.queue();uint32_t m_queueFamily=g_device.queueFamily();
    CVulkanTexture* m_target=nullptr;std::array<CVulkanTexture*,4> m_boundTextures{};
    std::unordered_map<CVulkanTexture*,TextureState> m_textureState;
    std::vector<gamescope::Rc<CVulkanTexture>> m_textureRefs;
public:
    bool AllyPreparedCompositeSource(CVulkanTexture*,const CVulkanTexture*)const noexcept;
    bool AllyCopyPreparedComposite(const gamescope::Rc<CVulkanTexture>&,const gamescope::Rc<CVulkanTexture>&,const CVulkanTexture*)noexcept;
    void copyImage(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>);
    void copyImageRegions(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>,std::span<const VkImageCopy>);
    void prepareSrcImage(CVulkanTexture*);void prepareDestImage(CVulkanTexture*);void discardImage(CVulkanTexture*);void markDirty(CVulkanTexture*);void insertBarrier(bool flush=false);
    void stock_blit(const gamescope::Rc<CVulkanTexture>& base,const gamescope::Rc<CVulkanTexture>& output,bool overlay=false){
        m_boundTextures[0]=base.get();if(overlay)m_boundTextures[1]=base.get();m_target=output.get();
        m_textureRefs.emplace_back(base);m_textureRefs.emplace_back(output);
        prepareSrcImage(base.get());prepareDestImage(output.get());insertBarrier();markDirty(output.get());
    }
    void reset(){m_textureRefs.clear();m_textureState.clear();m_boundTextures={};m_target=nullptr;}
    void wrong_queue(){m_queueFamily=1;}
};
// COPY_METHODS
#include "composite_private_gpu_copy.hpp"
int main(){
    // Exact guarded cap refusal/cleanup and stock failure fragment, neutral allocations.
    CVulkanTexture::createFlags flags;flags.bSampled=flags.bTransferSrc=flags.bTransferDst=true;
    auto attempt=[&](VkDeviceSize cap){gamescope::Rc<CVulkanTexture> t=new CVulkanTexture();return t->BInit(4,2,1,DRM_FORMAT_ARGB8888,flags,nullptr,0,0,nullptr,nullptr,cap);};
    assert(!attempt(1)&&cap_cleanup==0);
    req_bytes=CompositePrivateGpuCopy::allocation_cap+1;assert(!attempt(CompositePrivateGpuCopy::allocation_cap)&&cap_cleanup==1);
    req_bytes=31;assert(!attempt(CompositePrivateGpuCopy::allocation_cap)&&cap_cleanup==2);
    req_bytes=32;mem_type=~0u;assert(!attempt(CompositePrivateGpuCopy::allocation_cap)&&cap_cleanup==3);mem_type=0;
    force_alloc_failure=true;assert(!attempt(CompositePrivateGpuCopy::allocation_cap)&&cap_cleanup==4);force_alloc_failure=false;
    assert(!created&&!destroyed);
    struct State {uint32_t seq=1;int width=4,height=2,buffer_width=4,buffer_height=2,scale=1,transform=0;
        struct{bool has_src=false,has_dst=false;ViewportBox src{};int dst_width=0,dst_height=0;}viewport;} state;
    auto meta=snapshot_viewport(state,4,2,[]{return ViewportBox{0,0,4,2};});assert(composite_gpu_copy_identity_viewport(meta,4,2));
    state.transform=2;auto rotated=snapshot_viewport(state,4,2,[]{return ViewportBox{0,0,4,2};});assert(!composite_gpu_copy_identity_viewport(rotated,4,2));
    state.transform=0;state.viewport.has_src=true;state.viewport.has_dst=true;state.viewport.src={1,0,3,2};state.viewport.dst_width=4;state.viewport.dst_height=2;
    auto crop=snapshot_viewport(state,4,2,[]{return ViewportBox{1,0,3,2};});assert(!composite_gpu_copy_identity_viewport(crop,4,2));
    gamescope::Rc<CVulkanTexture> base=new CVulkanTexture(false,true),output=new CVulkanTexture(true,true);
    expected_base=base->vkImage();expected_output=output->vkImage();
    CompositeGpuCopyStamp stamp{42,4,2,60000,3,7,90,11,1};
    auto* owner=CompositePrivateGpuCopy::create();assert(owner);
    CVulkanCmdBuffer a,b,c;
    assert(!owner->record(a,output,base.get(),stamp)&&created==0); // target not prepared
    a.stock_blit(base,output,true);assert(!owner->record(a,output,base.get(),stamp)&&created==0);a.reset();
    CVulkanCmdBuffer wrong;wrong.stock_blit(base,output);wrong.wrong_queue();assert(!owner->record(wrong,output,base.get(),stamp)&&created==0);wrong.reset();
    a.stock_blit(base,output);
    assert(!owner->record(a,output,output.get(),stamp)&&created==0); // wrong exact base
    auto t1=owner->record(a,output,base.get(),stamp);assert(t1&&created==2&&copies==1&&owner->recorded()==1);
    assert(owner->submitted(*t1,11));
    b.stock_blit(base,output);auto newer=stamp;newer.commit=8;newer.ready_ns=100;
    auto t2=owner->record(b,output,base.get(),newer);assert(t2&&t2->slot!=t1->slot&&owner->submitted(*t2,12));
    c.stock_blit(base,output);auto third=newer;third.commit=9;third.ready_ns=101;assert(!owner->record(c,output,base.get(),third)&&copies==2&&created==2);
    owner->note_completed_after_reset(10);owner->poll(newer);assert(!owner->ready()); // revoke first irreversibly
    a.insertBarrier(true);a.reset();owner->note_completed_after_reset(11);owner->poll(stamp);assert(!owner->ready()&&owner->discarded()==1);
    // Restore only the actual newer stamp cannot un-discard its old token after poll(stamp).
    b.insertBarrier(true);b.reset();owner->note_completed_after_reset(12);owner->poll(newer);assert(!owner->ready()&&owner->discarded()==2);
    auto t3=owner->record(c,output,base.get(),third);assert(t3&&created==2&&copies==3&&owner->submitted(*t3,13));
    assert(!CompositePrivateGpuCopy::destroy_after_reset(owner)&&owner); // unresolved pending; shuts off future records, no free
    c.insertBarrier(true);c.reset();owner->note_completed_after_reset(13);owner->poll(third);
    assert(!owner->ready()&&owner->discarded()==3&&CompositePrivateGpuCopy::destroy_after_reset(owner)&&!owner&&destroyed==2);
    // Successful completion, latest identity only, slot reuse without more allocations.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer d,e;d.stock_blit(base,output);
    auto t4=owner->record(d,output,base.get(),stamp);assert(t4&&owner->submitted(*t4,21));d.insertBarrier(true);d.reset();
    owner->note_completed_after_reset(21);owner->poll(stamp);assert(owner->ready()==1);
    e.stock_blit(base,output);auto t5=owner->record(e,output,base.get(),newer);assert(t5&&created==4&&owner->submitted(*t5,22));
    e.insertBarrier(true);e.reset();owner->note_completed_after_reset(22);owner->poll(newer);assert(owner->ready()==2);
    assert(CompositePrivateGpuCopy::destroy_after_reset(owner)&&destroyed==4);
    // Allocation failure leaves stock command untouched and does not retry.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer fail;fail.stock_blit(base,output);auto before=copies;fail_init=true;
    assert(!owner->record(fail,output,base.get(),stamp)&&copies==before);fail_init=false;
    assert(!owner->record(fail,output,base.get(),stamp)&&copies==before&&CompositePrivateGpuCopy::destroy_after_reset(owner));fail.reset();
    // Known completion with command ref still retained is quarantine, not free.
    owner=CompositePrivateGpuCopy::create();CVulkanCmdBuffer unresolved;unresolved.stock_blit(base,output);
    auto t=owner->record(unresolved,output,base.get(),stamp);assert(t&&owner->submitted(*t,31));
    owner->note_completed_after_reset(31);assert(owner->faulted()&&!CompositePrivateGpuCopy::destroy_after_reset(owner)&&destroyed==4);
    unresolved.reset();assert(!CompositePrivateGpuCopy::destroy_after_reset(owner)); // intentionally bounded quarantine
}
