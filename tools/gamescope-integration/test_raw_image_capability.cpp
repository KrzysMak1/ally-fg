#include "raw_image_capability.hpp"
#include <cassert>
#include <cstring>
#include <map>
using namespace allyfg::gamescope_integration;
static uint64_t reported=7;
static VkResult status=VK_SUCCESS;
static unsigned calls=0;
static bool write_output=true;
static VkDevice device=reinterpret_cast<VkDevice>(1);
static VkImage image=reinterpret_cast<VkImage>(2);
static VkImageView view=reinterpret_cast<VkImageView>(3);
static VKAPI_ATTR VkResult VKAPI_CALL query(VkDevice d,VkImage i,VkImageDrmFormatModifierPropertiesEXT* out){
    ++calls;assert(d==device&&i==image);
    assert(out->sType==VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_PROPERTIES_EXT);
    if(write_output){out->drmFormatModifier=reported;}
    return status;
}
int main(){
    VkImageDrmFormatModifierExplicitCreateInfoEXT explicit_info{};
    explicit_info.sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_EXPLICIT_CREATE_INFO_EXT;
    explicit_info.drmFormatModifier=7;
    VkSubresourceLayout plane{};explicit_info.drmFormatModifierPlaneCount=1;explicit_info.pPlaneLayouts=&plane;
    VkImageCreateInfo ci{};
    ci.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;ci.pNext=&explicit_info;
    ci.imageType=VK_IMAGE_TYPE_2D;ci.format=VK_FORMAT_B8G8R8A8_UNORM;
    ci.extent={1920,1080,1};ci.mipLevels=ci.arrayLayers=1;ci.samples=VK_SAMPLE_COUNT_1_BIT;
    ci.tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT;ci.usage=VK_IMAGE_USAGE_SAMPLED_BIT;
    VkImageViewCreateInfo vi{};
    vi.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;vi.image=image;vi.viewType=VK_IMAGE_VIEW_TYPE_2D;
    vi.format=ci.format;vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    auto create=[&](bool enabled=true,bool argb=true,std::optional<uint64_t> requested=7){
        return raw_sample_candidate(enabled,argb,requested,ci,vi,image,view);
    };
    assert(!create(false));assert(!create(true,false));assert(!create(true,true,{}));
    assert(!create(true,true,8));assert(calls==0);
    ci.tiling=VK_IMAGE_TILING_OPTIMAL;assert(!create());
    ci.tiling=VK_IMAGE_TILING_LINEAR;assert(!create());
    ci.tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT;
    ci.pNext=nullptr;assert(!create());ci.pNext=&explicit_info;
    explicit_info.drmFormatModifierPlaneCount=0;assert(!create());explicit_info.drmFormatModifierPlaneCount=1;
    explicit_info.pPlaneLayouts=nullptr;assert(!create());explicit_info.pPlaneLayouts=&plane;
    VkImageDrmFormatModifierExplicitCreateInfoEXT duplicate=explicit_info;
    explicit_info.pNext=&duplicate;assert(!create());explicit_info.pNext=nullptr;
    VkImageDrmFormatModifierListCreateInfoEXT list{};list.sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_LIST_CREATE_INFO_EXT;
    explicit_info.pNext=&list;assert(!create());explicit_info.pNext=nullptr;
    VkBaseInStructure long_chain[8]{};for(unsigned i=0;i<7;++i)long_chain[i].pNext=&long_chain[i+1];
    explicit_info.pNext=&long_chain[0];assert(!create());explicit_info.pNext=nullptr;
    ci.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT;assert(!create());ci.usage=VK_IMAGE_USAGE_SAMPLED_BIT;
    vi.format=VK_FORMAT_B8G8R8A8_SRGB;assert(!create());vi.format=ci.format;
    vi.components.a=VK_COMPONENT_SWIZZLE_ONE;assert(!create());vi.components.a=VK_COMPONENT_SWIZZLE_IDENTITY;
    vi.subresourceRange.layerCount=2;assert(!create());vi.subresourceRange.layerCount=1;
    ci.mipLevels=2;assert(!create());ci.mipLevels=1;
    ci.samples=VK_SAMPLE_COUNT_2_BIT;assert(!create());ci.samples=VK_SAMPLE_COUNT_1_BIT;
    vi.pNext=&explicit_info;assert(!create());vi.pNext=nullptr;
    auto candidate=create();assert(candidate);
    std::map<VkFormat,std::map<uint64_t,VkDrmFormatModifierPropertiesEXT>> props;
    constexpr auto good=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    auto add=[&](VkFormat f,uint64_t m,VkFormatFeatureFlags flags){auto& v=props[f][m];v.drmFormatModifier=m;v.drmFormatModifierPlaneCount=1;v.drmFormatModifierTilingFeatures=flags;};
    add(VK_FORMAT_B8G8R8A8_UNORM,9,good); // Other modifier cannot authorize.
    add(VK_FORMAT_B8G8R8A8_SRGB,7,good); // Other format cannot authorize.
    assert(!qualify_raw_sample(candidate,nullptr,device,props));assert(calls==0);
    assert(!qualify_raw_sample({},query,device,props));assert(calls==0);
    assert(!qualify_raw_sample(candidate,query,device,props));assert(calls==1);
    add(ci.format,7,VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT);
    assert(!qualify_raw_sample(candidate,query,device,props));
    add(ci.format,7,VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT);
    assert(!qualify_raw_sample(candidate,query,device,props));
    add(ci.format,7,good);
    status=VK_ERROR_FORMAT_NOT_SUPPORTED;assert(!qualify_raw_sample(candidate,query,device,props));status=VK_SUCCESS;
    reported=9;assert(!qualify_raw_sample(candidate,query,device,props));reported=7;
    write_output=false;assert(!qualify_raw_sample(candidate,query,device,props));write_output=true;
    props[ci.format][7].drmFormatModifierPlaneCount=2;assert(!qualify_raw_sample(candidate,query,device,props));props[ci.format][7].drmFormatModifierPlaneCount=1;
    props[ci.format][7].drmFormatModifier=9;assert(!qualify_raw_sample(candidate,query,device,props));props[ci.format][7].drmFormatModifier=7;
    auto proof=qualify_raw_sample(candidate,query,device,props);assert(proof);
    assert(proof->image==image&&proof->view==view&&proof->image_format==ci.format&&proof->view_format==ci.format);
    assert(proof->tiling==ci.tiling&&proof->usage==ci.usage&&proof->modifier==7&&proof->features==good);
    assert(proof->components.a==VK_COMPONENT_SWIZZLE_IDENTITY&&proof->modifier_plane_count==1);
    // Explicit DRM linear is numeric modifier zero, not an unknown value.
    explicit_info.drmFormatModifier=0;reported=0;add(ci.format,0,good);
    proof=qualify_raw_sample(create(true,true,0),query,device,props);assert(proof&&proof->modifier==0);
}
