#include <vulkan/vulkan.h>
#include <cassert>
#include "composite_gpu_copy_stamp.hpp"
constexpr uint32_t DRM_FORMAT_ARGB8888=1;
static unsigned destroys=0;
struct Device {VkDevice device(){return {};}struct {void DestroyImage(VkDevice,VkImage,const VkAllocationCallbacks*){++destroys;}} vk;}g_device;
struct Texture {
    bool m_allyPrivateCompositeCopyTarget=false,m_allyPrivateCompositeRenderTarget=false;
    VkImage m_vkImage=reinterpret_cast<VkImage>(1);
    struct Flags{bool bSampled=true,bTransferSrc=true,bTransferDst=true,bFlippable=false,bExportable=false,bMappable=false,bLinear=false,bStorage=false,bOutputImage=false,bColorAttachment=false;VkImageType imageType=VK_IMAGE_TYPE_2D;};
    bool init(Flags flags,VkDeviceSize allyPrivateAllocationCap,bool allyPrivateRenderTarget,VkDeviceSize req,bool imported=false){
        uint32_t width=4,height=2,depth=1,drmFormat=DRM_FORMAT_ARGB8888,contentWidth=0,contentHeight=0;
        void* pDMA=imported?this:nullptr;void* pExistingImageToReuseMemory=nullptr;void* pBackendFb=nullptr;
        m_vkImage=reinterpret_cast<VkImage>(1);
// CAP_FLAGS
        struct {VkDeviceSize alignment=16;} memRequirements;VkMemoryAllocateInfo allocInfo{};
        allocInfo.allocationSize=req;allocInfo.memoryTypeIndex=0;
// CAP_MEMORY
// CAP_MARK
        return true;
    }
};
int main(){
    using namespace allyfg::gamescope_integration;
    constexpr auto cap=composite_gpu_copy_allocation_cap;Texture t;Texture::Flags f;
    assert(t.init(f,cap,false,32)&&t.m_allyPrivateCompositeCopyTarget&&!t.m_allyPrivateCompositeRenderTarget);
    assert(!t.init(f,cap,true,32));f.bStorage=true;
    assert(!t.init(f,cap,false,32)&&!t.init(f,0,true,32));
    assert(!t.init(f,cap,true,32,true));
    assert(t.init(f,cap,true,32)&&!t.m_allyPrivateCompositeCopyTarget&&t.m_allyPrivateCompositeRenderTarget);
    assert(!t.init(f,cap,true,cap+1)&&destroys==1&&!t.m_vkImage);
    f.bExportable=true;assert(!t.init(f,cap,true,32));f.bExportable=false;
    f.bMappable=true;assert(!t.init(f,cap,true,32));f.bMappable=false;
    f.bOutputImage=true;assert(!t.init(f,cap,true,32));f.bOutputImage=false;
    f.bColorAttachment=true;assert(!t.init(f,cap,true,32));f.bColorAttachment=false;
    assert(t.init(f,cap,true,32));
}
