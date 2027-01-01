// TEST ONLY: actual neutral receipt -> caller-owned CPU Vulkan render.
#ifdef NDEBUG
#error "fixture requires checked assertions"
#endif
#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "bridge.hpp"
#include "../gamescope-integration/rife_reduced_pair.hpp"
#include <cassert>
#include <array>
#include <vector>
#include <fstream>
#include <cstring>
#include <cstdio>
#include <cmath>
using namespace allyfg::rife_composition_bridge;
using namespace allyfg::rife_neutral_control;
using namespace allyfg::gamescope_integration;
using namespace std::chrono_literals;
static void ok(VkResult r){assert(r==VK_SUCCESS);}
struct Full {RifeReducedPairView reduced;std::span<const uint8_t> a_native,b_native;};
static bool wait(NeutralControlBridge& b,ControlPhase desired,uint64_t limit){
    while(monotonic_ns()<limit){auto phase=b.step();if(phase==desired)return true;
        if(phase==ControlPhase::Quarantined||phase==ControlPhase::Retired)return false;
        std::this_thread::sleep_for(2ms);}
    return false;
}
// Analytic byte pattern and independent double-precision backward-gather
// oracle. Neither uses the producer buffers after their deliberate mutation.
static uint8_t sample_byte(bool b,unsigned x,unsigned y,unsigned c){
    if(c==3)return b?4:3;
    return uint8_t((x*(b?79:51)+y*(b?37:83)+c*97+(b?113:7))%256);
}
static double gather(bool b,double x,double y,unsigned c,unsigned w,unsigned h){
    x=std::clamp(x,0.,double(w-1));y=std::clamp(y,0.,double(h-1));
    unsigned x0=unsigned(x),y0=unsigned(y),x1=std::min(x0+1,w-1),y1=std::min(y0+1,h-1);
    const double tx=x-x0,ty=y-y0;
    return (1-ty)*((1-tx)*sample_byte(b,x0,y0,c)+tx*sample_byte(b,x1,y0,c))+
        ty*((1-tx)*sample_byte(b,x0,y1,c)+tx*sample_byte(b,x1,y1,c));
}
struct Record {
    ExactPair key{};
    AllyRifeExternal* owner{};
    VkCommandBuffer cmd{};
    AllyRifeExternalTarget target{};
    AllyRifeExternalTicket ticket{};
    bool valid=true,revoke=false;
    unsigned calls=0;
    static bool current(void* p,const ExactPair& v) noexcept {
        const auto& m=*static_cast<Record*>(p);const auto& k=m.key;const auto now=monotonic_ns();
        return now&&m.valid&&same_key(k.key,v.key)&&k.revocation==v.revocation&&
           k.diagnostic_serial==v.diagnostic_serial&&k.app==v.app&&k.window==v.window&&
           k.surface_epoch==v.surface_epoch&&k.geometry_epoch==v.geometry_epoch&&
           k.display_epoch==v.display_epoch&&k.a==v.a&&k.b==v.b&&now<k.key.deadline;
    }
    static bool record(void* p,const DiagnosticView& v) noexcept {
        auto& m=*static_cast<Record*>(p);
        assert(!m.calls++&&current(p,v.pair)&&!v.evidence.hardware_verified&&!v.evidence.reserved);
        assert(same_key(v.evidence.key,m.key.key));
        const auto& k=m.key.key;
        assert(v.a_native.size()==size_t(k.width)*k.height*4&&v.b_native.size()==v.a_native.size());
        for(unsigned y=0;y<k.height;++y)for(unsigned x=0;x<k.width;++x)for(unsigned c=0;c<4;++c){
            const auto i=(size_t(y)*k.width+x)*4+c;
            assert(v.a_native[i]==sample_byte(false,x,y,c)&&v.b_native[i]==sample_byte(true,x,y,c));
        }
        assert(v.flow.size()==ALLY_RIFE_FLOW_BYTES&&v.mask.size()==ALLY_RIFE_MASK_BYTES);
        constexpr std::array<uint32_t,4> flow_bits{0x3f800000u,0xc0000000u,0x40400000u,0xc0800000u};
        for(size_t i=0;i<v.flow.size();i+=4){uint32_t lane=0;std::memcpy(&lane,v.flow.data()+i,4);assert(lane==flow_bits[(i/4)%4]);}
        for(size_t i=0;i<v.mask.size();i+=4)assert(v.mask[i]==0&&v.mask[i+1]==0&&v.mask[i+2]==0x80&&v.mask[i+3]==0x3e);
        auto pair=external_pair(k);
        const AllyRifeExternalInput in{pair,v.a_native.data(),v.b_native.data(),v.flow.data(),v.mask.data(),
            v.a_native.size(),v.b_native.size(),v.flow.size(),v.mask.size(),k.width,k.height};
        assert(ally_rife_external_record(m.owner,m.cmd,&m.target,&in,&pair,&m.ticket)==ALLY_RIFE_EXTERNAL_OK);
        if(m.revoke)m.valid=false; // outer consume must reject, never submit
        return true;
    }
};
int main(int argc,char** argv){
    assert(argc==4);
    const bool revoke=std::strcmp(argv[3],"--revoke")==0;
    assert(revoke||std::strcmp(argv[3],"--success")==0);
    AllyRifeExternal* owner=nullptr;
    std::ifstream f(argv[2],std::ios::binary|std::ios::ate);assert(f);auto size=f.tellg();
    assert(size>=20&&size<=1024*1024&&size%4==0);std::vector<uint32_t> shader(size_t(size)/4);
    f.seekg(0);assert(f.read(reinterpret_cast<char*>(shader.data()),size));
    VkApplicationInfo app{};app.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO;app.apiVersion=VK_API_VERSION_1_3;
    VkInstanceCreateInfo ii{};ii.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;ii.pApplicationInfo=&app;VkInstance instance{};ok(vkCreateInstance(&ii,nullptr,&instance));
    uint32_t count=0;ok(vkEnumeratePhysicalDevices(instance,&count,nullptr));assert(count==1);VkPhysicalDevice gpu{};ok(vkEnumeratePhysicalDevices(instance,&count,&gpu));
    VkPhysicalDeviceProperties props{};vkGetPhysicalDeviceProperties(gpu,&props);assert(props.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU);
    uint32_t qn=0;vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,nullptr);assert(qn&&qn<=64);std::array<VkQueueFamilyProperties,64> qs{};vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,qs.data());uint32_t family=0;while(family<qn&&!(qs[family].queueFlags&VK_QUEUE_COMPUTE_BIT))++family;assert(family<qn);
    float priority=1;VkDeviceQueueCreateInfo qi{};qi.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
    VkPhysicalDeviceFeatures enabled{};enabled.shaderStorageImageWriteWithoutFormat=VK_TRUE;VkDeviceCreateInfo di{};di.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;di.queueCreateInfoCount=1;di.pQueueCreateInfos=&qi;di.pEnabledFeatures=&enabled;
    VkDevice device{};ok(vkCreateDevice(gpu,&di,nullptr,&device));VkQueue queue{};vkGetDeviceQueue(device,family,0,&queue);
    constexpr uint32_t w=41,h=23;constexpr size_t bytes=w*h*4;
    AllyRifeExternalContext ctx{vkGetInstanceProcAddr,instance,gpu,device,queue,family,VK_API_VERSION_1_3,0,1,w,h};
    assert(ally_rife_external_create(&ctx,shader.data(),shader.size(),&owner)==ALLY_RIFE_EXTERNAL_OK&&owner);
    VkPhysicalDeviceMemoryProperties memories{};vkGetPhysicalDeviceMemoryProperties(gpu,&memories);auto type=[&](uint32_t bits,VkMemoryPropertyFlags fl){for(uint32_t n=0;n<memories.memoryTypeCount;++n)if((bits&(1u<<n))&&(memories.memoryTypes[n].propertyFlags&fl)==fl)return n;assert(false);return 0u;};
    VkImageCreateInfo image_info{};image_info.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;image_info.imageType=VK_IMAGE_TYPE_2D;image_info.format=VK_FORMAT_B8G8R8A8_UNORM;image_info.extent={w,h,1};image_info.mipLevels=1;image_info.arrayLayers=1;image_info.samples=VK_SAMPLE_COUNT_1_BIT;image_info.tiling=VK_IMAGE_TILING_OPTIMAL;image_info.usage=VK_IMAGE_USAGE_STORAGE_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT;image_info.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
    VkImage image{};ok(vkCreateImage(device,&image_info,nullptr,&image));VkMemoryRequirements req{};vkGetImageMemoryRequirements(device,image,&req);VkMemoryAllocateInfo ai{};ai.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;ai.allocationSize=req.size;ai.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);VkDeviceMemory im{};ok(vkAllocateMemory(device,&ai,nullptr,&im));ok(vkBindImageMemory(device,image,im,0));
    VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};VkImageViewCreateInfo vi{};vi.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;vi.image=image;vi.viewType=VK_IMAGE_VIEW_TYPE_2D;vi.format=image_info.format;vi.subresourceRange=range;VkImageView view{};ok(vkCreateImageView(device,&vi,nullptr,&view));
    VkBufferCreateInfo bi{};bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;bi.size=bytes;bi.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;VkBuffer rb{};ok(vkCreateBuffer(device,&bi,nullptr,&rb));vkGetBufferMemoryRequirements(device,rb,&req);ai.allocationSize=req.size;ai.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);VkDeviceMemory rm{};ok(vkAllocateMemory(device,&ai,nullptr,&rm));ok(vkBindBufferMemory(device,rb,rm,0));
    VkCommandPoolCreateInfo pi{};pi.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;pi.queueFamilyIndex=family;pi.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;VkCommandPool pool{};ok(vkCreateCommandPool(device,&pi,nullptr,&pool));VkCommandBufferAllocateInfo ca{};ca.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;ca.commandPool=pool;ca.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ca.commandBufferCount=1;VkCommandBuffer cmd{};ok(vkAllocateCommandBuffers(device,&ca,&cmd));VkFenceCreateInfo fi{};fi.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;VkFence fence{};ok(vkCreateFence(device,&fi,nullptr,&fence));
    Record m{};m.owner=owner;m.cmd=cmd;m.revoke=revoke;
    m.target={device,queue,image,view,family,w,h,VK_FORMAT_B8G8R8A8_UNORM,image_info.usage,VK_IMAGE_LAYOUT_GENERAL,ALLY_RIFE_EXTERNAL_OPTIMAL};
    NeutralControlBridge control(&Record::current,&m);
    assert(control.start(argv[1],1,9,ALLY_RIFE_FIXTURE_NORMAL,monotonic_ns()+5'000'000'000ull));
    assert(wait(control,ControlPhase::Idle,monotonic_ns()+5'000'000'000ull));
    const auto n=monotonic_ns();ally_rife_pair_v1 k{1,1,7,8,w,h,n-100,n-95,n+5'000'000'000ull};
    m.key={k,9,1,42,11,1,1,1,{0,1,11,1},{1,2,12,2}};
    Domain domain{42,11,1,1,1,w,h,true};
    std::vector<uint8_t> a(bytes),b(bytes),ra(ALLY_RIFE_REDUCED_BYTES),rb_reduced(ALLY_RIFE_REDUCED_BYTES);
    for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x)for(unsigned c=0;c<4;++c){
        const auto i=(size_t(y)*w+x)*4+c;
        a[i]=sample_byte(false,x,y,c);b[i]=sample_byte(true,x,y,c);
    }
    Full full={{{{0,1},1,11,{domain,7,k.a_pts,true,true,false,true},9,1},
                {{1,2},1,12,{domain,8,k.b_pts,true,true,false,true},9,2},1,1,ra,rb_reduced},a,b};
    std::thread producer([&]{
        assert(control.offer(full,k)==OfferStatus::Accepted);
        std::fill(a.begin(),a.end(),0);std::fill(b.begin(),b.end(),0);
        std::fill(ra.begin(),ra.end(),0xff);std::fill(rb_reduced.begin(),rb_reduced.end(),0xff);
    });producer.join();
    assert(wait(control,ControlPhase::ResultReady,k.deadline));
        VkCommandBufferBeginInfo begin{};begin.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;begin.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;ok(vkBeginCommandBuffer(cmd,&begin));
        VkImageMemoryBarrier bar{};bar.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;bar.image=image;bar.subresourceRange=range;bar.srcQueueFamilyIndex=bar.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;bar.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;bar.newLayout=VK_IMAGE_LAYOUT_GENERAL;bar.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,nullptr,0,nullptr,1,&bar);
    AllyRifeExternalTicket empty{},recovered{};
    assert(ally_rife_external_outstanding(owner,&empty)==ALLY_RIFE_EXTERNAL_HOLD&&same_ticket(empty,{}));
    const bool consumed=control.consume(&Record::record,&m);
    assert(m.calls==1&&consumed==!revoke);
    assert(m.ticket.owner_id&&m.ticket.serial==1&&m.ticket.command==cmd&&same_pair(m.ticket.pair,external_pair(k)));
    assert(ally_rife_external_outstanding(owner,&recovered)==ALLY_RIFE_EXTERNAL_OK&&same_ticket(recovered,m.ticket));
    unsigned submits=0;double max_error=0.;
    if(consumed&&Record::current(&m,m.key)){
        bar.oldLayout=VK_IMAGE_LAYOUT_GENERAL;bar.newLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;bar.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;bar.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&bar);
        VkBufferImageCopy copy{};copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={w,h,1};vkCmdCopyImageToBuffer(cmd,image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,rb,1,&copy);VkMemoryBarrier host{};host.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER;host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        ok(vkEndCommandBuffer(cmd));VkSubmitInfo sub{};sub.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO;sub.commandBufferCount=1;sub.pCommandBuffers=&cmd;ok(vkResetFences(device,1,&fence));assert(Record::current(&m,m.key));ok(vkQueueSubmit(queue,1,&sub,fence));++submits;ok(vkWaitForFences(device,1,&fence,VK_TRUE,5'000'000'000));
        void* mapped=nullptr;ok(vkMapMemory(device,rm,0,bytes,0,&mapped));auto pixels=static_cast<uint8_t*>(mapped);
        unsigned nontrivial=0;
        for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x){
            const size_t i=(size_t(y)*w+x)*4;
            assert(pixels[i+3]==255);
            for(unsigned c=0;c<3;++c){
                const double da=gather(false,x+double(w-1)/383.,y-2.*(h-1)/255.,c,w,h);
                const double db=gather(true,x+3.*(w-1)/383.,y-4.*(h-1)/255.,c,w,h);
                const double expect=.25*da+.75*db;
                const double error=std::abs(double(pixels[i+c])-expect);
                max_error=std::max(max_error,error);assert(error<=2.);
                if(std::abs(expect-(.25*sample_byte(false,x,y,c)+.75*sample_byte(true,x,y,c)))>4.)++nontrivial;
            }
        }
        assert(nontrivial>100); // distinguish nonzero fields from a trivial blend
        vkUnmapMemory(device,rm);
    }
    assert(submits==unsigned(!revoke));
    // Fence completed in success; rejected command was never submitted.
    ok(vkResetCommandBuffer(cmd,0));
    assert(ally_rife_external_retire(owner,&m.ticket)==ALLY_RIFE_EXTERNAL_OK);
    recovered={};assert(ally_rife_external_outstanding(owner,&recovered)==ALLY_RIFE_EXTERNAL_HOLD&&same_ticket(recovered,{}));
    assert(!control.consume(&Record::record,&m)&&m.calls==1);
    control.request_cancel();
    assert(wait(control,ControlPhase::Retired,monotonic_ns()+10'000'000'000ull));
    for(unsigned i=0;i<100&&!control.destroy_retired();++i)std::this_thread::sleep_for(2ms);
    assert(!control.handle_live()&&control.terminal_phase()==ALLY_RIFE_CANCELED&&control.destroy_status()==ALLY_RIFE_OK);
    std::printf("neutral software fixture: submits=%u pixels_checked=%zu max_channel_error=%.6f hardware_verified=false\n",submits,submits*size_t(w)*h,max_error);
    assert(ally_rife_external_destroy(&owner)==ALLY_RIFE_EXTERNAL_OK&&!owner);
    // All Vulkan target/device objects remain caller-owned.
    vkDestroyFence(device,fence,nullptr);vkDestroyCommandPool(device,pool,nullptr);vkDestroyBuffer(device,rb,nullptr);vkFreeMemory(device,rm,nullptr);vkDestroyImageView(device,view,nullptr);vkDestroyImage(device,image,nullptr);vkFreeMemory(device,im,nullptr);vkDestroyDevice(device,nullptr);vkDestroyInstance(instance,nullptr);
}
