#pragma once
// Proposed diagnostic-only compute in the ordinary stock command.
#include "stock_snapshot.hpp"
#include <bit>

namespace allyfg::gamescope_integration {
inline uint32_t downscale_requested_app_id() {
    static const auto target=parse_observe_app_id(std::getenv("ALLYFG_DOWNSCALE_APPID"));
    return target;
}
inline uint32_t downscale_target_app_id() {
    return !snapshot_target_app_id()&&raw_image_capability_enabled()?downscale_requested_app_id():0;
}
inline uint32_t capture_target_app_id() {
    // Do not run two capture modes, even for the same selected AppID.
    if(snapshot_target_app_id()&&downscale_requested_app_id())return 0;
    return snapshot_target_app_id()?snapshot_target_app_id():downscale_target_app_id();
}

class StockDownscale {
public:
    static_assert(SnapshotSlots::count==2);
    static constexpr VkDeviceSize bytes=384ull*256ull*4ull;
    static constexpr VkDeviceSize max_allocation=2ull*1024ull*1024ull;
    StockDownscale()=default;
    StockDownscale(const StockDownscale&)=delete;
    StockDownscale& operator=(const StockDownscale&)=delete;

    bool init(const uint32_t* code,size_t code_bytes,PFN_vkGetPhysicalDeviceExternalSemaphoreProperties external_properties,
              CheckedWorker::Create create=&pthread_create) {
        if(init_attempted_)return false;
        init_attempted_=true;
        if(!code||code_bytes<20||code_bytes>1024*1024||code_bytes%4||code[0]!=0x07230203u||
           std::endian::native!=std::endian::little)return false;
        auto& vk=g_device.vk;
        const auto device=g_device.device();
        if(!device||!g_device.queue()||!g_device.physDev()||!vk.GetDeviceProcAddr||
           !vk.GetPhysicalDeviceProperties||!vk.GetPhysicalDeviceQueueFamilyProperties||
           !vk.CreateShaderModule||!vk.CreateComputePipelines||!vk.DestroyPipeline||
           !vk.CreateDescriptorSetLayout||!vk.DestroyDescriptorSetLayout||!vk.CreatePipelineLayout||!vk.DestroyPipelineLayout||
           !vk.CreateDescriptorPool||!vk.DestroyDescriptorPool||!vk.AllocateDescriptorSets||!vk.UpdateDescriptorSets||
           !vk.CreateSampler||!vk.DestroySampler||!vk.CreateBuffer||!vk.DestroyBuffer||!vk.GetBufferMemoryRequirements||
           !vk.GetPhysicalDeviceMemoryProperties||!vk.AllocateMemory||!vk.FreeMemory||!vk.BindBufferMemory||!vk.MapMemory||!vk.UnmapMemory||
           !vk.CreateSemaphore||!vk.DestroySemaphore||!vk.ImportSemaphoreFdKHR||!vk.GetSemaphoreCounterValue||
           !vk.CmdBindPipeline||!vk.CmdBindDescriptorSets||!vk.CmdDispatch||!vk.CmdPipelineBarrier)return false;
        destroy_shader_=reinterpret_cast<PFN_vkDestroyShaderModule>(vk.GetDeviceProcAddr(device,"vkDestroyShaderModule"));
        if(!destroy_shader_||!device_supported()||!external_timeline_supported(external_properties))return false;

        VkSamplerCreateInfo si{};si.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;
        si.magFilter=si.minFilter=VK_FILTER_LINEAR;si.mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST;
        si.addressModeU=si.addressModeV=si.addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        VkSampler sampler=VK_NULL_HANDLE;
        if(vk.CreateSampler(device,&si,nullptr,&sampler)!=VK_SUCCESS||!sampler)return false;
        sampler_=sampler;
        std::array<VkDescriptorSetLayoutBinding,2> bindings{};
        bindings[0]={0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
        bindings[1]={1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
        VkDescriptorSetLayoutCreateInfo li{};li.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
        li.bindingCount=bindings.size();li.pBindings=bindings.data();
        VkDescriptorSetLayout set_layout=VK_NULL_HANDLE;
        if(vk.CreateDescriptorSetLayout(device,&li,nullptr,&set_layout)!=VK_SUCCESS||!set_layout)return false;
        set_layout_=set_layout;
        VkPipelineLayoutCreateInfo pli{};pli.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
        pli.setLayoutCount=1;pli.pSetLayouts=&set_layout_;
        VkPipelineLayout pipeline_layout=VK_NULL_HANDLE;
        if(vk.CreatePipelineLayout(device,&pli,nullptr,&pipeline_layout)!=VK_SUCCESS||!pipeline_layout)return false;
        pipeline_layout_=pipeline_layout;
        VkShaderModuleCreateInfo shader_info{};shader_info.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
        shader_info.codeSize=code_bytes;shader_info.pCode=code;
        VkShaderModule shader=VK_NULL_HANDLE;
        if(vk.CreateShaderModule(device,&shader_info,nullptr,&shader)!=VK_SUCCESS||!shader)return false;
        VkComputePipelineCreateInfo pi{};pi.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO;
        pi.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;pi.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;
        pi.stage.module=shader;pi.stage.pName="main";pi.layout=pipeline_layout_;
        const VkResult pipeline_result=vk.CreateComputePipelines(device,VK_NULL_HANDLE,1,&pi,nullptr,&pipeline_);
        destroy_shader_(device,shader,nullptr);
        if(pipeline_result!=VK_SUCCESS||!pipeline_)return false;
        std::array<VkDescriptorPoolSize,2> sizes{{
            {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,2},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2}}};
        VkDescriptorPoolCreateInfo pool{};pool.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
        pool.maxSets=2;pool.poolSizeCount=sizes.size();pool.pPoolSizes=sizes.data();
        VkDescriptorPool descriptor_pool=VK_NULL_HANDLE;
        if(vk.CreateDescriptorPool(device,&pool,nullptr,&descriptor_pool)!=VK_SUCCESS||!descriptor_pool)return false;
        pool_=descriptor_pool;
        std::array<VkDescriptorSetLayout,2> layouts{set_layout_,set_layout_};
        std::array<VkDescriptorSet,2> sets{};
        VkDescriptorSetAllocateInfo alloc_info{};alloc_info.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
        alloc_info.descriptorPool=pool_;alloc_info.descriptorSetCount=sets.size();alloc_info.pSetLayouts=layouts.data();
        if(vk.AllocateDescriptorSets(device,&alloc_info,sets.data())!=VK_SUCCESS)return false;
        for(size_t i=0;i<storage_.size();++i){
            auto& s=storage_[i];s.set=sets[i];
            if(!s.set||!allocate(s)||!allocate_semaphore(s))return false;
            VkDescriptorBufferInfo buffer{s.buffer,0,bytes};
            VkWriteDescriptorSet write{};write.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            write.dstSet=s.set;write.dstBinding=1;write.descriptorCount=1;write.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
            write.pBufferInfo=&buffer;vk.UpdateDescriptorSets(device,1,&write,0,nullptr);
        }
        return worker_.start([](void* self){static_cast<StockDownscale*>(self)->consume();},this,create);
    }

    static bool source_admitted(CVulkanCmdBuffer& cmd,const FrameInfo_t::AllyFgBase& tag,const FrameInfo_t::Layer_t& layer) {
        if(!tag.app_id||tag.app_id!=downscale_target_app_id()||!tag.window_seq||!tag.commit_id||!tag.surface||
           !layer.tex||tag.texture!=layer.tex.get()||tag.acquire.expired()||tag.release.expired())return false;
        auto* src=layer.tex.get();const auto w=src->width(),h=src->height();
        const auto& proof=src->AllyRawSampleCapability();
        constexpr VkFormatFeatureFlags needed=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
        return proof&&proof->image==src->vkImage()&&proof->view&&proof->view==src->srgbView()&&
            proof->tiling==VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT&&proof->image_format==VK_FORMAT_B8G8R8A8_UNORM&&
            proof->view_format==proof->image_format&&identity_components(proof->components)&&(proof->features&needed)==needed&&
            (proof->usage&VK_IMAGE_USAGE_SAMPLED_BIT)&&w>=2&&h>=2&&w<=1920&&h<=1080&&src->depth()==1&&
            src->contentWidth()==w&&src->contentHeight()==h&&src->format()==VK_FORMAT_B8G8R8A8_UNORM&&src->transferSrc()&&
            !src->outputImage()&&src->externalImage()&&!src->isYcbcr()&&src->GetBackendFb()&&
            src->allyFgSourceCommit==tag.commit_id&&layer.colorspace==GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB&&layer.opacity==1.0f&&
            cmd.queue()==g_device.queue()&&cmd.queueFamily()==g_device.queueFamily()&&
            (src->queueFamily==VK_QUEUE_FAMILY_IGNORED||src->queueFamily==cmd.queueFamily());
    }

    std::optional<SnapshotSlots::Ticket> record(CVulkanCmdBuffer& cmd,const FrameInfo_t::AllyFgBase& tag,const FrameInfo_t::Layer_t& layer) {
        if(worker_fault_.load(std::memory_order_acquire)){quarantined_=disabled_=true;return {};}
        if(disabled_||!worker_.started()||tag.commit_id<=last_recorded_||!source_admitted(cmd,tag,layer))return {};
        auto acquire=tag.acquire.lock();auto release=tag.release.lock();
        if(!acquire||!release||!acquire->GetTimeline()||!acquire->GetTimeline()->IsValid()||
           !release->GetTimeline()||!release->GetTimeline()->IsValid())return {};
        const uint64_t acquire_point=acquire->GetPoint();
        auto ticket=states_.reserve();if(!ticket)return {};
        auto& s=storage_[ticket->index];
        // A reclaimed slot must have no outstanding stock command ref. It
        // must never reimport a semaphore still used by a pending submit.
        if(s.semaphore.use_count()!=1){quarantined_=disabled_=true;return {};}
        if(!import_acquire(s,acquire->GetTimeline()->GetSyncobjFd())){
            if(!states_.abort_record(*ticket))quarantined_=true;
            disabled_=true;return {};
        }
        uint64_t counter=0;
        auto& vk=g_device.vk;
        auto result=vk.GetSemaphoreCounterValue(g_device.device(),s.semaphore->pVkSemaphore,&counter);
        if(result!=VK_SUCCESS||counter<acquire_point){
            if(!states_.abort_record(*ticket)){quarantined_=disabled_=true;}
            if(result!=VK_SUCCESS)disabled_=true;
            return {};
        }
        auto* source=layer.tex.get();
        // No optional failing operation after attaching command ownership.
        // The ordinary composite immediately rebinds its own pipeline/set
        // and retains the exact texture as part of normal stock composition.
        VkDescriptorImageInfo image{sampler_,source->srgbView(),VK_IMAGE_LAYOUT_GENERAL};
        VkWriteDescriptorSet write{};write.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        write.dstSet=s.set;write.dstBinding=0;write.descriptorCount=1;write.descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        write.pImageInfo=&image;vk.UpdateDescriptorSets(g_device.device(),1,&write,0,nullptr);
        cmd.AddDependency(s.semaphore,acquire_point);cmd.AddReleasePoint(std::move(release));
        cmd.allyFgTransferWait=true; // Include stock import barrier in the wait scope as Stage1 does.
        cmd.prepareSrcImage(source);cmd.insertBarrier();
        vk.CmdBindPipeline(cmd.rawBuffer(),VK_PIPELINE_BIND_POINT_COMPUTE,pipeline_);
        vk.CmdBindDescriptorSets(cmd.rawBuffer(),VK_PIPELINE_BIND_POINT_COMPUTE,pipeline_layout_,0,1,&s.set,0,nullptr);
        vk.CmdDispatch(cmd.rawBuffer(),48,32,1);
        VkBufferMemoryBarrier barrier{};barrier.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
        barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        barrier.srcQueueFamilyIndex=barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.buffer=s.buffer;barrier.size=bytes;
        vk.CmdPipelineBarrier(cmd.rawBuffer(),VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
            0,0,nullptr,1,&barrier,0,nullptr);
        s.ticket=*ticket;s.sequence=0;s.app=tag.app_id;s.window=tag.window_seq;s.surface=tag.surface;
        last_recorded_=tag.commit_id;return ticket;
    }
    void submitted(SnapshotSlots::Ticket ticket,uint64_t sequence) {
        if(ticket.index>=storage_.size()||!sequence||storage_[ticket.index].ticket!=ticket||!states_.submitted(ticket)){
            quarantined_=disabled_=true;return;
        }
        storage_[ticket.index].sequence=sequence;
    }
    void note_completed(uint64_t seq) {if(seq<completed_){quarantined_=disabled_=true;return;}completed_=seq;}
    void poll(uint32_t app,uint64_t window,const wlr_surface* surface) {
        if(worker_fault_.load(std::memory_order_acquire)){quarantined_=disabled_=true;}
        if(quarantined_)return;
        for(size_t i=0;i<storage_.size();++i){
            auto& s=storage_[i];
            if(states_.state(i)==SnapshotSlots::State::WorkerDone&&!states_.reclaim(i)){
                quarantined_=disabled_=true;return;
            }
            if(states_.state(i)!=SnapshotSlots::State::GpuPending||!s.ticket||!s.sequence||s.sequence>completed_)continue;
            if(s.semaphore.use_count()!=1){quarantined_=disabled_=true;return;}
            const bool publish=!disabled_&&app&&surface&&app==s.app&&window==s.window&&surface==s.surface;
            if(!states_.completed(*s.ticket,publish)){quarantined_=disabled_=true;return;}
            if(publish)wake_.notify_one();
        }
    }
    uint64_t diagnostic_count() const {return count_.load(std::memory_order_acquire);}
    bool shutdown() {
        disabled_=true;worker_.request_stop();wake_.notify_all();worker_.join();
        std::fprintf(stderr,"AllyFG stock downscale (diagnostic only): completed=%llu\n",static_cast<unsigned long long>(diagnostic_count()));
        if(quarantined_||worker_fault_.load(std::memory_order_acquire))return false;
        for(size_t i=0;i<storage_.size();++i){
            auto st=states_.state(i);
            if(st==SnapshotSlots::State::Recording||st==SnapshotSlots::State::Poisoned||
               (st==SnapshotSlots::State::GpuPending&&(!storage_[i].sequence||storage_[i].sequence>completed_))||
               (storage_[i].semaphore&&storage_[i].semaphore.use_count()!=1))return false;
        }
        return true;
    }
    ~StockDownscale(){
        auto& vk=g_device.vk;const auto device=g_device.device();
        if(pool_)vk.DestroyDescriptorPool(device,pool_,nullptr);
        for(auto& s:storage_){
            if(s.mapped)vk.UnmapMemory(device,s.memory);
            if(s.buffer)vk.DestroyBuffer(device,s.buffer,nullptr);
            if(s.memory)vk.FreeMemory(device,s.memory,nullptr);
        }
        if(pipeline_)vk.DestroyPipeline(device,pipeline_,nullptr);
        if(pipeline_layout_)vk.DestroyPipelineLayout(device,pipeline_layout_,nullptr);
        if(set_layout_)vk.DestroyDescriptorSetLayout(device,set_layout_,nullptr);
        if(sampler_)vk.DestroySampler(device,sampler_,nullptr);
    }
private:
    struct Storage {
        VkBuffer buffer=VK_NULL_HANDLE;VkDeviceMemory memory=VK_NULL_HANDLE;void* mapped=nullptr;
        VkDescriptorSet set=VK_NULL_HANDLE;std::shared_ptr<VulkanTimelineSemaphore_t> semaphore;
        uint64_t sequence=0,window=0;uint32_t app=0;const wlr_surface* surface=nullptr;
        std::optional<SnapshotSlots::Ticket> ticket;
    };
    bool device_supported(){
        auto& vk=g_device.vk;VkPhysicalDeviceProperties props{};
        vk.GetPhysicalDeviceProperties(g_device.physDev(),&props);const auto& l=props.limits;
        if(l.maxStorageBufferRange<bytes||l.maxComputeWorkGroupCount[0]<48||l.maxComputeWorkGroupCount[1]<32||
           l.maxComputeWorkGroupCount[2]<1||l.maxComputeWorkGroupSize[0]<8||l.maxComputeWorkGroupSize[1]<8||
           l.maxComputeWorkGroupSize[2]<1||l.maxComputeWorkGroupInvocations<64)return false;
        uint32_t count=0;vk.GetPhysicalDeviceQueueFamilyProperties(g_device.physDev(),&count,nullptr);
        std::array<VkQueueFamilyProperties,64> q{};if(count>q.size()||g_device.queueFamily()>=count)return false;
        vk.GetPhysicalDeviceQueueFamilyProperties(g_device.physDev(),&count,q.data());
        return count<=q.size()&&g_device.queueFamily()<count&&(q[g_device.queueFamily()].queueFlags&VK_QUEUE_COMPUTE_BIT);
    }
    static bool external_timeline_supported(PFN_vkGetPhysicalDeviceExternalSemaphoreProperties query){
        if(!query)return false;
        VkSemaphoreTypeCreateInfo type{};type.sType=VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO;
        type.semaphoreType=VK_SEMAPHORE_TYPE_TIMELINE;
        VkPhysicalDeviceExternalSemaphoreInfo info{};info.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_SEMAPHORE_INFO;
        info.pNext=&type;info.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT;
        VkExternalSemaphoreProperties props{};props.sType=VK_STRUCTURE_TYPE_EXTERNAL_SEMAPHORE_PROPERTIES;
        query(g_device.physDev(),&info,&props);
        return (props.externalSemaphoreFeatures&VK_EXTERNAL_SEMAPHORE_FEATURE_IMPORTABLE_BIT)&&
               (props.compatibleHandleTypes&VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT);
    }
    bool allocate(Storage& s){
        auto& vk=g_device.vk;const auto device=g_device.device();
        VkBufferCreateInfo bi{};bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;bi.size=bytes;
        bi.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        VkBuffer buffer=VK_NULL_HANDLE;
        if(vk.CreateBuffer(device,&bi,nullptr,&buffer)!=VK_SUCCESS||!buffer)return false;
        s.buffer=buffer;
        VkMemoryRequirements req{};vk.GetBufferMemoryRequirements(device,s.buffer,&req);
        if(req.size<bytes||req.size>max_allocation)return false;
        VkPhysicalDeviceMemoryProperties p{};vk.GetPhysicalDeviceMemoryProperties(g_device.physDev(),&p);
        constexpr auto required=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        std::optional<uint32_t> index;
        for(uint32_t i=0;i<p.memoryTypeCount&&i<32;++i){
            if((req.memoryTypeBits&(1u<<i))&&(p.memoryTypes[i].propertyFlags&required)==required){index=i;break;}
        }
        if(!index)return false;
        VkMemoryAllocateInfo mi{};mi.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;mi.allocationSize=req.size;mi.memoryTypeIndex=*index;
        VkDeviceMemory memory=VK_NULL_HANDLE;
        if(vk.AllocateMemory(device,&mi,nullptr,&memory)!=VK_SUCCESS||!memory)return false;
        s.memory=memory;
        if(vk.BindBufferMemory(device,s.buffer,s.memory,0)!=VK_SUCCESS)return false;
        void* mapped=nullptr;
        if(vk.MapMemory(device,s.memory,0,VK_WHOLE_SIZE,0,&mapped)!=VK_SUCCESS||!mapped)return false;
        s.mapped=mapped;return true;
    }
    bool allocate_semaphore(Storage& s){
        auto* raw=new(std::nothrow) VulkanTimelineSemaphore_t();if(!raw)return false;
        s.semaphore=std::shared_ptr<VulkanTimelineSemaphore_t>(raw);raw->pDevice=&g_device;
        VkSemaphoreTypeCreateInfo type{};type.sType=VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO;type.semaphoreType=VK_SEMAPHORE_TYPE_TIMELINE;
        VkSemaphoreCreateInfo ci{};ci.sType=VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO;ci.pNext=&type;
        VkSemaphore semaphore=VK_NULL_HANDLE;
        if(g_device.vk.CreateSemaphore(g_device.device(),&ci,nullptr,&semaphore)!=VK_SUCCESS||!semaphore)return false;
        raw->pVkSemaphore=semaphore;return true;
    }
    static bool import_acquire(Storage& s,int source_fd){
        // Permanent opaque FD import, only on the free, retired slot.
        int fd=dup(source_fd);if(fd<0)return false;
        VkImportSemaphoreFdInfoKHR info{};info.sType=VK_STRUCTURE_TYPE_IMPORT_SEMAPHORE_FD_INFO_KHR;
        info.semaphore=s.semaphore->pVkSemaphore;info.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT;info.fd=fd;
        if(g_device.vk.ImportSemaphoreFdKHR(g_device.device(),&info)!=VK_SUCCESS){close(fd);return false;}
        return true;
    }
    void consume(){
        while(!worker_.stopping()){
            auto ticket=states_.claim_latest();
            if(!ticket){std::unique_lock lock(wake_mutex_);(void)wake_.wait_for(lock,std::chrono::milliseconds(10),
                            [this]{return worker_.stopping()||states_.has_ready();});continue;}
            const auto* p=static_cast<const uint8_t*>(storage_[ticket->index].mapped);
            uint64_t checksum=14695981039346656037ull;
            for(VkDeviceSize i=0;i<bytes;++i)checksum=(checksum^p[i])*1099511628211ull;
            checksum_.store(checksum,std::memory_order_relaxed);count_.fetch_add(1,std::memory_order_release);
            if(!states_.worker_finished(*ticket)){
                worker_fault_.store(true,std::memory_order_release);return;
            }
        }
    }
    SnapshotSlots states_;std::array<Storage,2> storage_{};
    VkSampler sampler_=VK_NULL_HANDLE;VkDescriptorSetLayout set_layout_=VK_NULL_HANDLE;
    VkPipelineLayout pipeline_layout_=VK_NULL_HANDLE;VkPipeline pipeline_=VK_NULL_HANDLE;VkDescriptorPool pool_=VK_NULL_HANDLE;
    PFN_vkDestroyShaderModule destroy_shader_=nullptr;
    bool init_attempted_=false,disabled_=false,quarantined_=false;uint64_t last_recorded_=0,completed_=0;
    std::atomic_bool worker_fault_{false};
    std::atomic<uint64_t> checksum_{0},count_{0};std::mutex wake_mutex_;std::condition_variable wake_;CheckedWorker worker_;
};
inline StockDownscale*& stock_downscale_instance(){static StockDownscale* p=nullptr;return p;}
inline std::optional<SnapshotSlots::Ticket> downscale_record(CVulkanCmdBuffer& cmd,const FrameInfo_t::AllyFgBase& tag,
        const FrameInfo_t::Layer_t& layer,const uint32_t* code,size_t code_bytes,
        PFN_vkGetInstanceProcAddr loader,VkInstance instance){
    if(!StockDownscale::source_admitted(cmd,tag,layer))return {};
    static bool failed=false;if(failed)return {};
    auto*& p=stock_downscale_instance();
    if(!p){
        auto query=loader&&instance?reinterpret_cast<PFN_vkGetPhysicalDeviceExternalSemaphoreProperties>(
            loader(instance,"vkGetPhysicalDeviceExternalSemaphoreProperties")):nullptr;
        std::unique_ptr<StockDownscale> candidate(new(std::nothrow) StockDownscale());
        if(!candidate||!candidate->init(code,code_bytes,query)){failed=true;return {};}
        p=candidate.release();}
    return p->record(cmd,tag,layer);
}
inline void downscale_submitted(SnapshotSlots::Ticket t,uint64_t seq){if(auto* p=stock_downscale_instance())p->submitted(t,seq);}
inline void downscale_note_completed(uint64_t seq){if(auto* p=stock_downscale_instance())p->note_completed(seq);}
inline void capture_poll(uint32_t app,uint64_t window,const wlr_surface* surface){
    snapshot_poll(app,window,surface);if(auto* p=stock_downscale_instance())p->poll(app,window,surface);
}
inline void capture_shutdown(){snapshot_shutdown();auto*& p=stock_downscale_instance();if(p&&p->shutdown()){delete p;p=nullptr;}}
}
