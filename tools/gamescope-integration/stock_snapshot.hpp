#pragma once
// Capture inside the stock composite command, not a second client-buffer read.
#include "../rendervulkan.hpp"
#include "observer.hpp"
#include "snapshot_slots.hpp"
#include <array>
#include <chrono>
#include <cstdio>
#include <new>
#include <unistd.h>

namespace allyfg::gamescope_integration {

inline std::uint32_t snapshot_target_app_id() {
    static const std::uint32_t target=parse_observe_app_id(std::getenv("ALLYFG_SNAPSHOT_APPID"));
    return target;
}

// Owner is the compositor, worker sees only owned mapped staging.
// No client buffer, command buffer, queue, or fence is retained here.
class StockSnapshot {
public:
    static constexpr VkDeviceSize max_bytes=1920ull*1080ull*4ull;
    static constexpr VkDeviceSize max_allocation=16ull*1024ull*1024ull;
    bool init(CheckedWorker::Create create=&pthread_create) {
        copy_image_to_buffer_=reinterpret_cast<PFN_vkCmdCopyImageToBuffer>(
            g_device.vk.GetDeviceProcAddr(g_device.device(),"vkCmdCopyImageToBuffer"));
        if (!copy_image_to_buffer_) return false;
        for (auto& s:storage_) if (!allocate(s)) return false;
        return worker_.start([](void* self){static_cast<StockSnapshot*>(self)->consume();},this,create);
    }

    std::optional<SnapshotSlots::Ticket> record(CVulkanCmdBuffer& cmd,
            const FrameInfo_t::AllyFgBase& tag,const FrameInfo_t::Layer_t& layer) {
        if (disabled_||!tag.app_id||!tag.window_seq||!tag.commit_id||!tag.surface||
            !layer.tex||tag.texture!=layer.tex.get()||tag.app_id!=snapshot_target_app_id()||
            tag.commit_id<=last_recorded_commit_) return {};
        auto acquire=tag.acquire.lock();
        auto release=tag.release.lock();
        if (!acquire||!release||!acquire->GetTimeline()||!acquire->GetTimeline()->IsValid()||
            !release->GetTimeline()||!release->GetTimeline()->IsValid()) return {};
        auto* src=layer.tex.get();
        const auto w=src->width(),h=src->height();
        if (w<2||h<2||w>1920||h>1080||src->depth()!=1||
            src->contentWidth()!=w||src->contentHeight()!=h||
            src->format()!=VK_FORMAT_B8G8R8A8_UNORM||!src->transferSrc()||
            src->outputImage()||!src->externalImage()||src->isYcbcr()||
            !src->GetBackendFb()||src->allyFgSourceCommit!=tag.commit_id||layer.colorspace!=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB||
            layer.opacity!=1.0f||cmd.queue()!=g_device.queue()||cmd.queueFamily()!=g_device.queueFamily()||
            (src->queueFamily!=VK_QUEUE_FAMILY_IGNORED&&src->queueFamily!=cmd.queueFamily())) return {};
        const auto ticket=states_.reserve();
        if (!ticket) return {};
        auto& s=storage_[ticket->index];
        auto semaphore=import_acquire(acquire->GetTimeline());
        if (!semaphore) { (void)states_.abort_record(*ticket);disabled_=true;return {}; }
        uint64_t counter=0;
        VkResult res=g_device.vk.GetSemaphoreCounterValue(g_device.device(),semaphore->pVkSemaphore,&counter);
        if (res!=VK_SUCCESS||counter<acquire->GetPoint()) {
            (void)states_.abort_record(*ticket);
            if (res!=VK_SUCCESS) disabled_=true;
            return {};
        }
        // The ordinary composite command is already going to sample this
        // exact layer. Retain the exact release object in THAT command only.
        // Transfer also waits: pinned stock dependency stages otherwise
        // cover compute/color, not transfer.
        cmd.AddDependency(std::move(semaphore),acquire->GetPoint());
        cmd.AddReleasePoint(std::move(release));
        cmd.allyFgTransferWait=true;
        cmd.prepareSrcImage(src);
        cmd.insertBarrier();
        VkBufferImageCopy copy{};
        copy.imageSubresource.aspectMask=VK_IMAGE_ASPECT_COLOR_BIT;
        copy.imageSubresource.layerCount=1;
        copy.imageExtent={w,h,1};
        copy_image_to_buffer_(cmd.rawBuffer(),src->vkImage(),VK_IMAGE_LAYOUT_GENERAL,s.buffer,1,&copy);
        VkBufferMemoryBarrier barrier{};
        barrier.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
        barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        barrier.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.buffer=s.buffer;barrier.size=VkDeviceSize(w)*h*4u;
        g_device.vk.CmdPipelineBarrier(cmd.rawBuffer(),VK_PIPELINE_STAGE_TRANSFER_BIT,
            VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&barrier,0,nullptr);
        // Normal composition binds and retains this source, and the stock
        // end()/reset() handles export and release. No independent submit.
        s.ticket=*ticket;s.bytes=barrier.size;s.tag_app=tag.app_id;s.window_seq=tag.window_seq;
        s.surface=tag.surface;s.sequence=0;last_recorded_commit_=tag.commit_id;
        return ticket;
    }
    void submitted(SnapshotSlots::Ticket ticket,uint64_t sequence) {
        auto& s=storage_[ticket.index];
        if (!sequence||s.ticket!=ticket||!states_.submitted(ticket)) {
            disabled_=true;return;
        }
        s.sequence=sequence;
    }
    // Called after actual stock completion query & reset; no Vulkan wait.
    void note_completed(uint64_t sequence) { completed_sequence_=sequence; }
    void poll(uint32_t app,uint64_t window,const wlr_surface* surface) {
        for (size_t i=0;i<storage_.size();++i) {
            auto& s=storage_[i];
            if (states_.state(i)==SnapshotSlots::State::WorkerDone) (void)states_.reclaim(i);
            if (states_.state(i)!=SnapshotSlots::State::GpuPending||!s.ticket||
                !s.sequence||s.sequence>completed_sequence_) continue;
            const bool publish=!disabled_&&app&&surface&&app==s.tag_app&&
                               window==s.window_seq&&surface==s.surface;
            if (states_.completed(*s.ticket,publish)&&publish) wake_.notify_one();
        }
    }
    uint64_t diagnostic_count() const { return completed_readbacks_.load(std::memory_order_acquire); }
    bool shutdown() {
        disabled_=true;worker_.request_stop();wake_.notify_all();worker_.join();
        std::fprintf(stderr,"AllyFG stock snapshot (diagnostic readback only): completed=%llu\n",
                     static_cast<unsigned long long>(diagnostic_count()));
        for (size_t i=0;i<storage_.size();++i) {
            const auto st=states_.state(i);
            if (st==SnapshotSlots::State::Recording||
                (st==SnapshotSlots::State::GpuPending&&storage_[i].sequence>completed_sequence_))
                return false; // no extra GPU wait; keep pending staging until process exit.
        }
        return true;
    }
    ~StockSnapshot() {
        for(auto& s:storage_) {
            if(s.mapped) g_device.vk.UnmapMemory(g_device.device(),s.memory);
            if(s.buffer) g_device.vk.DestroyBuffer(g_device.device(),s.buffer,nullptr);
            if(s.memory) g_device.vk.FreeMemory(g_device.device(),s.memory,nullptr);
        }
    }
private:
    struct Storage {
        VkBuffer buffer=VK_NULL_HANDLE;
        VkDeviceMemory memory=VK_NULL_HANDLE;
        void* mapped=nullptr;
        VkDeviceSize bytes=0;
        uint32_t tag_app=0;
        uint64_t window_seq=0,sequence=0;
        const wlr_surface* surface=nullptr;
        std::optional<SnapshotSlots::Ticket> ticket;
    };
    static std::shared_ptr<VulkanTimelineSemaphore_t> import_acquire(
            const std::shared_ptr<gamescope::CTimeline>& timeline) {
        // Same opaque timeline import contract as pinned CVulkanDevice::
        // ImportTimelineSemaphore, with explicit dup/error cleanup. Do not
        // mutate the source timeline's cache or leave a failed-import FD open.
        auto* raw_semaphore=new(std::nothrow) VulkanTimelineSemaphore_t();
        if (!raw_semaphore) return {};
        std::shared_ptr<VulkanTimelineSemaphore_t> semaphore(raw_semaphore);
        semaphore->pDevice=&g_device;
        VkSemaphoreTypeCreateInfo type{};
        type.sType=VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO;
        type.semaphoreType=VK_SEMAPHORE_TYPE_TIMELINE;
        VkSemaphoreCreateInfo ci{};
        ci.sType=VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO;ci.pNext=&type;
        VkSemaphore handle=VK_NULL_HANDLE;
        if (g_device.vk.CreateSemaphore(g_device.device(),&ci,nullptr,&handle)!=VK_SUCCESS) return {};
        semaphore->pVkSemaphore=handle;
        int fd=dup(timeline->GetSyncobjFd());
        if (fd<0) return {};
        VkImportSemaphoreFdInfoKHR import{};
        import.sType=VK_STRUCTURE_TYPE_IMPORT_SEMAPHORE_FD_INFO_KHR;
        import.semaphore=handle;
        import.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_FD_BIT;
        import.fd=fd;
        if (g_device.vk.ImportSemaphoreFdKHR(g_device.device(),&import)!=VK_SUCCESS) {
            close(fd);return {};
        }
        return semaphore; // Vulkan owns fd on successful import.
    }

    bool allocate(Storage& s) {
        const auto device=g_device.device();
        VkBufferCreateInfo bi{};
        bi.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        bi.size=max_bytes;bi.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        VkBuffer buffer=VK_NULL_HANDLE;
        if (g_device.vk.CreateBuffer(device,&bi,nullptr,&buffer)!=VK_SUCCESS) return false;
        s.buffer=buffer;
        VkMemoryRequirements req{};
        g_device.vk.GetBufferMemoryRequirements(device,s.buffer,&req);
        if (req.size<max_bytes||req.size>max_allocation) return false;
        VkPhysicalDeviceMemoryProperties props{};
        g_device.vk.GetPhysicalDeviceMemoryProperties(g_device.physDev(),&props);
        const auto required=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        std::optional<std::uint32_t> index;
        for (std::uint32_t i=0;i<props.memoryTypeCount;++i) {
            if ((req.memoryTypeBits&(1u<<i))&&
                (props.memoryTypes[i].propertyFlags&required)==required) {
                index=i;break;
            }
        }
        if (!index) return false;
        VkMemoryAllocateInfo ai{};
        ai.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        ai.allocationSize=req.size;ai.memoryTypeIndex=*index;
        VkDeviceMemory memory=VK_NULL_HANDLE;
        if (g_device.vk.AllocateMemory(device,&ai,nullptr,&memory)!=VK_SUCCESS) return false;
        s.memory=memory;
        if (g_device.vk.BindBufferMemory(device,s.buffer,s.memory,0)!=VK_SUCCESS) return false;
        void* mapped=nullptr;
        if (g_device.vk.MapMemory(device,s.memory,0,VK_WHOLE_SIZE,0,&mapped)!=VK_SUCCESS||!mapped)
            return false;
        s.mapped=mapped;
        return true;
    }
    void consume() {
        while (!worker_.stopping()) {
            auto ticket=states_.claim_latest();
            if (!ticket) {
                // No spin or blocking producer mutex. Timed wake protects
                // against a notification racing with the consumer's wait.
                std::unique_lock lock(wake_mutex_);
                (void)wake_.wait_for(lock,std::chrono::milliseconds(10),
                                     [this]{return worker_.stopping()||states_.has_ready();});
                continue;
            }
            const auto& s=storage_[ticket->index];
            // Stage-1 diagnostic only: touch every completed byte on the
            // background worker to exercise mapped readback and ownership.
            // No pixel storage/output, no hash logging, no model execution.
            std::uint64_t checksum=14695981039346656037ull;
            const auto* data=static_cast<const std::uint8_t*>(s.mapped);
            for (VkDeviceSize i=0;i<s.bytes;++i) checksum=(checksum^data[i])*1099511628211ull;
            checksum_sink_.store(checksum,std::memory_order_relaxed);
            completed_readbacks_.fetch_add(1,std::memory_order_release);
            (void)states_.worker_finished(*ticket);
        }
    }

    SnapshotSlots states_;
    std::array<Storage,SnapshotSlots::count> storage_{};
    bool disabled_=false;
    uint64_t completed_sequence_=0,last_recorded_commit_=0;
    PFN_vkCmdCopyImageToBuffer copy_image_to_buffer_=nullptr;
    std::atomic<uint64_t> checksum_sink_{0},completed_readbacks_{0};
    std::mutex wake_mutex_;
    std::condition_variable wake_;
    CheckedWorker worker_;
};

inline StockSnapshot*& stock_snapshot_instance() {
    static StockSnapshot* instance=nullptr;
    return instance;
}
inline std::optional<SnapshotSlots::Ticket> snapshot_record(CVulkanCmdBuffer& cmd,
        const FrameInfo_t::AllyFgBase& tag,const FrameInfo_t::Layer_t& layer) {
    if (!tag.app_id||tag.app_id!=snapshot_target_app_id()) return {};
    static bool failed=false;
    if (failed) return {};
    auto& instance=stock_snapshot_instance();
    if (!instance) {
        std::unique_ptr<StockSnapshot> candidate(new(std::nothrow) StockSnapshot());
        if (!candidate||!candidate->init()) { failed=true;return {}; }
        instance=candidate.release();
    }
    return instance->record(cmd,tag,layer);
}
inline void snapshot_submitted(SnapshotSlots::Ticket ticket,uint64_t sequence) {
    if (auto* p=stock_snapshot_instance()) p->submitted(ticket,sequence);
}
inline void snapshot_note_completed(uint64_t sequence) {
    if (auto* p=stock_snapshot_instance()) p->note_completed(sequence);
}
inline void snapshot_poll(uint32_t app,uint64_t window,const wlr_surface* surface) {
    if (auto* p=stock_snapshot_instance()) p->poll(app,window,surface);
}
inline void snapshot_shutdown() {
    auto*& p=stock_snapshot_instance();
    if (p&&p->shutdown()) { delete p;p=nullptr; }
}
} // namespace allyfg::gamescope_integration
