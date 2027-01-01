"""Actual Stage9 same-command full-copy/reduced pair diagnostic, no GPU/device."""
from pathlib import Path
import tempfile
import unittest
import test_raw_sdr_source as sdr
import test_rife_stage8_source as stage8

HERE=Path(__file__).resolve().parent
PATCHES=stage8.PATCHES+("gamescope-stage9-rife-full-source.patch",)

@unittest.skipUnless(stage8.stage7.comp.AVAILABLE,"requires pinned source and actual Vulkan headers")
class RifeStage9Source(stage8.RifeStage8Source):
    patch_list=PATCHES

    def adjust_mock(self,render,src):
        render,src=super().adjust_mock(render,src)
        # Stock enum and capability fixture from Stage8. Stage9 requires
        # exact transfer src modifier feature/usage in addition to raw sample.
        src=src.replace("if(argc==2&&std::string_view(argv[1])!=\"pair-mode\")",
                        "if(argc==2&&std::string_view(argv[1])!=\"pair-mode\"&&std::string_view(argv[1])!=\"full-mode\"&&std::string_view(argv[1])!=\"full-off\"&&std::string_view(argv[1])!=\"full-alloc-fail\")")
        src=src.replace('if(argc==2)setenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC","1",1);else unsetenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC");',
                        '''if(argc==2&&std::string_view(argv[1])!="full-off")setenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC","1",1);else unsetenv("ALLYFG_RIFE_PAIR_DIAGNOSTIC");
    if(argc==2&&(std::string_view(argv[1])=="full-mode"||std::string_view(argv[1])=="full-off"||std::string_view(argv[1])=="full-alloc-fail"))setenv("ALLYFG_RIFE_FULL_SOURCE_DIAGNOSTIC","1",1);else unsetenv("ALLYFG_RIFE_FULL_SOURCE_DIAGNOSTIC");''')
        src=src.replace('std::unordered_map<VkBuffer,VkDeviceMemory> buffer_memory;',
                        '''std::unordered_map<VkBuffer,VkDeviceMemory> buffer_memory;
std::unordered_map<VkBuffer,VkDeviceSize> buffer_sizes;
std::array<uint8_t,64> app_pixels{};
unsigned full_copies=0,full_barriers=0;bool fail_full_alloc=false;''')
        src=src.replace('assert(p->size==RifeStockDownscale::bytes&&p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);*o=handle<VkBuffer>();',
                        '''assert((p->size==RifeStockDownscale::bytes&&p->usage==VK_BUFFER_USAGE_STORAGE_BUFFER_BIT)||
        (p->size==RifeFullSourceCopy::max_bytes&&p->usage==VK_BUFFER_USAGE_TRANSFER_DST_BIT));*o=handle<VkBuffer>();buffer_sizes[*o]=p->size;''')
        src=src.replace('buffer_memory.erase(b);','buffer_memory.erase(b);buffer_sizes.erase(b);')
        src=src.replace('req(VkDevice,VkBuffer,VkMemoryRequirements* o){*o={RifeStockDownscale::bytes,16,1};}',
                        'req(VkDevice,VkBuffer b,VkMemoryRequirements* o){*o={buffer_sizes.at(b),16,1};}')
        src=src.replace('assert(p->allocationSize==RifeStockDownscale::bytes);','assert(p->allocationSize==RifeStockDownscale::bytes||p->allocationSize==RifeFullSourceCopy::max_bytes);if(fail_full_alloc&&p->allocationSize==RifeFullSourceCopy::max_bytes)return VK_ERROR_OUT_OF_DEVICE_MEMORY;')
        src=src.replace('VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL get_proc','''VKAPI_ATTR void VKAPI_CALL full_copy(VkCommandBuffer c,VkImage img,VkImageLayout l,VkBuffer b,uint32_t n,const VkBufferImageCopy* p){
    assert(c==raw&&img==image&&l==VK_IMAGE_LAYOUT_GENERAL&&n==1&&p->imageExtent.width==4&&p->imageExtent.height==4&&p->imageExtent.depth==1&&p->imageSubresource.aspectMask==VK_IMAGE_ASPECT_COLOR_BIT&&p->imageSubresource.layerCount==1&&p->bufferRowLength==0&&p->bufferImageHeight==0);
    assert(buffer_sizes.at(b)==RifeFullSourceCopy::max_bytes);
    std::copy(app_pixels.begin(),app_pixels.end(),memory.at(buffer_memory.at(b)).begin());++full_copies;
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL get_proc''')
        src=src.replace('if(std::string_view{name}=="vkDestroyShaderModule")return reinterpret_cast<PFN_vkVoidFunction>(destroy_shader);',
                        'if(std::string_view{name}=="vkCmdCopyImageToBuffer")return reinterpret_cast<PFN_vkVoidFunction>(full_copy);if(std::string_view{name}=="vkDestroyShaderModule")return reinterpret_cast<PFN_vkVoidFunction>(destroy_shader);')
        src=src.replace('assert(c==raw&&src==VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT&&n==1&&b->size==RifeStockDownscale::bytes&&b->srcAccessMask==VK_ACCESS_SHADER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);++host_barriers;',
                        '''if(src==VK_PIPELINE_STAGE_TRANSFER_BIT){assert(c==raw&&dst==VK_PIPELINE_STAGE_HOST_BIT&&n==1&&b->size==64&&b->srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);++full_barriers;}
    else{assert(c==raw&&src==VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT&&dst==VK_PIPELINE_STAGE_HOST_BIT&&n==1&&b->size==RifeStockDownscale::bytes&&b->srcAccessMask==VK_ACCESS_SHADER_WRITE_BIT&&b->dstAccessMask==VK_ACCESS_HOST_READ_BIT);++host_barriers;}''')
        # The extra mode runs only this dedicated lifecycle after the shared
        # negative init checks; default Stage7 and Stage8 tests remain intact.
        marker='    CVulkanCmdBuffer a,b,c;'
        self.assertIn(marker,src)
        src=src.replace(marker,marker+'''
    if(argc==2&&(std::string_view(argv[1])=="full-mode"||std::string_view(argv[1])=="full-off"||std::string_view(argv[1])=="full-alloc-fail")){
        const bool enabled=std::string_view(argv[1])=="full-mode";
        fail_full_alloc=std::string_view(argv[1])=="full-alloc-fail";
        assert(rife_full_source_diagnostic_enabled()==(enabled||fail_full_alloc));
        RifeStockDownscale x;assert(x.init(code,sizeof(code),external_props));
        assert(memory.size()==(enabled?4u:2u));
        int fake_connector=0;RifeObservedKey key{42,3,7,surface,&fake_connector,1,4,4,1920,1080,120000,0,1};
        auto stamp=[&](uint8_t value){
            ++tag.commit_id;tex->allyFgSourceCommit=tag.commit_id;
            const auto now=rife_diagnostic_now();assert(now>0);
            tag.rife=rife_capture_epoch_tracker().observe(key,tag.commit_id,now-1,now);
            assert(tag.rife);app_pixels.fill(value);
        };
        tex->proof=RawSampleCapability{{image,view,VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_SAMPLED_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,{},7,1},VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT|VK_FORMAT_FEATURE_TRANSFER_SRC_BIT};
        stamp(0x21);auto ta=x.record(a,tag,layer);assert(ta&&x.submitted(*ta,51));assert(full_copies==(enabled?1u:0u));
        a.acquire.reset();a.release.reset();x.note_completed(51);x.poll(42,3,surface);app_pixels.fill(0xff);
        for(int i=0;i<100&&x.diagnostic_count()<1;++i)std::this_thread::sleep_for(2ms);
        for(int i=0;i<100&&enabled&&!x.diagnostic_full_seed_count();++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_full_seed_count()==(enabled?1u:0u));assert(x.diagnostic_full_pair_count()==0);
        stamp(0x42);auto tb=x.record(b,tag,layer);assert(tb&&x.submitted(*tb,52));
        b.acquire.reset();b.release.reset();x.note_completed(52);x.poll(42,3,surface);app_pixels.fill(0xff);
        for(int i=0;i<100&&x.diagnostic_count()<2;++i)std::this_thread::sleep_for(2ms);
        for(int i=0;i<100&&enabled&&!x.diagnostic_full_pair_count();++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_full_pair_count()==(enabled?1u:0u));
        stamp(0x63);std::optional<SnapshotSlots::Ticket> tc;
        for(int i=0;i<100&&!tc;++i){x.poll(42,3,surface);tc=x.record(c,tag,layer);if(!tc)std::this_thread::sleep_for(2ms);}
        assert(tc&&x.submitted(*tc,53));
        const bool transition=rife_capture_epoch_tracker().begin_focus_transition();assert(transition&&!rife_capture_epoch_tracker().current());
        c.acquire.reset();c.release.reset();x.note_completed(53);x.poll(42,3,surface);
        for(int i=0;i<100&&x.diagnostic_count()<3;++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_count()==3&&x.diagnostic_full_pair_count()==(enabled?1u:0u));
        rife_capture_epoch_tracker().end_focus_transition(transition);
        assert(!rife_capture_epoch_tracker().current());
        assert(full_copies==(enabled?3u:0u)&&full_barriers==full_copies);
        if(enabled){
            // Missing actual transfer capability: Stage7 can still record,
            // but no full pair or stale anchor may be reused across it.
            tex->proof->features&=~VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
            stamp(0x84);std::optional<SnapshotSlots::Ticket> td;
            for(int i=0;i<100&&!td;++i){x.poll(42,3,surface);td=x.record(a,tag,layer);if(!td)std::this_thread::sleep_for(2ms);}
            assert(td&&x.submitted(*td,54));a.acquire.reset();a.release.reset();x.note_completed(54);x.poll(42,3,surface);
            for(int i=0;i<100&&x.diagnostic_count()<4;++i)std::this_thread::sleep_for(2ms);
            assert(x.diagnostic_count()==4&&full_copies==3&&x.diagnostic_full_pair_count()==1);
            tex->proof->features|=VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
            stamp(0x95);std::optional<SnapshotSlots::Ticket> te;
            for(int i=0;i<100&&!te;++i){x.poll(42,3,surface);te=x.record(b,tag,layer);if(!te)std::this_thread::sleep_for(2ms);}
            assert(te&&x.submitted(*te,55));b.acquire.reset();b.release.reset();x.note_completed(55);x.poll(42,3,surface);
            for(int i=0;i<100&&x.diagnostic_full_seed_count()<2;++i)std::this_thread::sleep_for(2ms);
            assert(x.diagnostic_full_seed_count()==2&&x.diagnostic_full_pair_count()==1);
            stamp(0xa6);std::optional<SnapshotSlots::Ticket> tf;
            for(int i=0;i<100&&!tf;++i){x.poll(42,3,surface);tf=x.record(c,tag,layer);if(!tf)std::this_thread::sleep_for(2ms);}
            assert(tf&&x.submitted(*tf,56));c.acquire.reset();c.release.reset();x.note_completed(56);x.poll(42,3,surface);
            for(int i=0;i<100&&x.diagnostic_full_pair_count()<2;++i)std::this_thread::sleep_for(2ms);
            assert(x.diagnostic_full_pair_count()==2&&full_copies==5&&full_barriers==5);
            // Unknown recording cannot free the full or reduced buffers.
            stamp(0xb7);std::optional<SnapshotSlots::Ticket> tg;
            for(int i=0;i<100&&!tg;++i){x.poll(42,3,surface);tg=x.record(a,tag,layer);if(!tg)std::this_thread::sleep_for(2ms);}
            assert(tg&&full_copies==6&&full_barriers==6);assert(!x.shutdown()&&memory.size()==4);
            // Only the simulated exact stock submit/reset can retire it;
            // actual unknown owner would keep the whole instance quarantined.
            assert(x.submitted(*tg,57));a.acquire.reset();a.release.reset();x.note_completed(57);x.poll(0,0,nullptr);
        }
        assert(x.shutdown());close(source_fd);return 0;
    }
''')
        return render,src

    def extra_mock_modes(self):
        return super().extra_mock_modes()+("full-mode","full-off","full-alloc-fail")

    def test_exact_full_copy_hook(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,PATCHES)
            for name in ("stock_rife_full_source.hpp","rife_stage4_adapter.hpp","rife_full_diagnostic.hpp"):
                self.assertEqual((root/"src/AllyFG"/name).read_bytes(),(HERE/name).read_bytes())
            header=(root/"src/AllyFG/stock_downscale.hpp").read_text()
            self.assertLess(header.index("cmd.AddReleasePoint"),header.index("cmd.insertBarrier()"))
            self.assertLess(header.index("cmd.insertBarrier()"),header.index("full_copy_->record_prepared"))
            self.assertLess(header.index("states_.submitted(ticket)"),header.index("full_copy_->submitted"))
            self.assertLess(header.index("full_copy_->seal"),header.index("states_.completed(*s.ticket,publish)"))
            self.assertLess(header.index("full_pairs_->accept"),header.index("states_.worker_finished(*ticket)"))
            self.assertLess(header.index("worker_.join()"),header.index("full_copy_->shutdown_after_worker_join"))
            for forbidden in ("QueueSubmit(","WaitForFences(","WaitSemaphores(","AllocateCommandBuffers(","ally_rife_neutral_submit"):
                self.assertNotIn(forbidden,header)
            # Current scope only checksum diagnostic, not model or FFI.
            self.assertIn("for(auto input:{pair.a_native,pair.b_native,pair.reduced.a_fp32,pair.reduced.b_fp32})",header)

if __name__=="__main__":unittest.main()
