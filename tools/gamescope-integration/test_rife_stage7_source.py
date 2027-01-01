"""Exact Stage7 source/stock API-shaped regression; no real capture/model."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import test_raw_sdr_source as sdr
import test_composite_feedback_source as comp

HERE = Path(__file__).resolve().parent
PATCHES = comp.PATCHES + ("gamescope-stage7-rife-input.patch",)


@unittest.skipUnless(comp.AVAILABLE, "requires pristine pinned source and Vulkan headers")
class ExistingSdrAndDualPyrRegression(sdr.RawSdrTest):
    patch_list = PATCHES


@unittest.skipUnless(comp.AVAILABLE, "requires pristine pinned source and Vulkan headers")
class RifeStage7Test(unittest.TestCase):
    patch_list=PATCHES
    def adjust_mock(self,render,src):
        return render,src
    def extra_mock_modes(self):
        return ()

    def test_exact_shader_and_same_stock_sequence(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            sdr.prepare(root, self.patch_list)
            self.assertEqual((root/"src/AllyFG/rife_capture_profile.hpp").read_bytes(),
                             (HERE/"rife_capture_profile.hpp").read_bytes())
            self.assertEqual((root/"src/shaders/cs_allyfg_rife_input.comp").read_bytes(),
                             (HERE.parent/"rife-vulkan-input/rife_input.comp").read_bytes())
            self.assertEqual((root/"src/shaders/cs_allyfg_diagnostic_downscale.comp").read_bytes(),
                             (HERE/"diagnostic_downscale.comp").read_bytes())
            render=(root/"src/rendervulkan.cpp").read_text()
            self.assertLess(render.index("resetCmdBuffers(currentSeqNo)"),render.index("downscale_note_completed(currentSeqNo)"))
            i=render.index("allyDownscale = allyfg::gamescope_integration::rife_record(*cmdBuffer")
            self.assertLess(i,render.index("CompositeTimingBegin( cmdBuffer.get() )",i))
            seq=render.index("uint64_t sequence = g_device.submit(std::move(cmdBuffer));",i)
            self.assertLess(seq,render.index("downscale_submitted(*allyDownscale,sequence)",seq))
            self.assertIn("cs_allyfg_rife_input.h",render)
            self.assertIn("shaders/cs_allyfg_rife_input.comp",(root/"src/meson.build").read_text())
            header=(root/"src/AllyFG/stock_downscale.hpp").read_text()
            for forbidden in ("QueueSubmit(", "WaitForFences(", "WaitSemaphores(", "AllocateCommandBuffers(", "vkCmdBlitImage"):
                self.assertNotIn(forbidden,header)

    def test_actual_rife_profile_stock_lifetime(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);sdr.prepare(root,self.patch_list);mock=root/"mock";mock.mkdir()
            shutil.copytree(root/"src/AllyFG",mock/"AllyFG")
            extra="".join(f"        PFN_vk{n} {n};\n" for n in (
                "GetPhysicalDeviceProperties","GetPhysicalDeviceQueueFamilyProperties","CreateShaderModule",
                "CreateComputePipelines","DestroyPipeline","CreateDescriptorSetLayout","DestroyDescriptorSetLayout",
                "CreatePipelineLayout","DestroyPipelineLayout","CreateDescriptorPool","DestroyDescriptorPool",
                "AllocateDescriptorSets","UpdateDescriptorSets","CreateSampler","DestroySampler","DestroySemaphore",
                "CmdBindPipeline","CmdBindDescriptorSets","CmdDispatch"))
            render=sdr.RENDER.replace('#include "Timeline.h"','#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"\n#include "AllyFG/raw_sdr_admission.hpp"')
            render=render.replace("VkImage vkImage(); void* GetBackendFb();","""VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
            render=render.replace("        PFN_vkMapMemory MapMemory;",extra+"        PFN_vkMapMemory MapMemory;")
            render=render.replace("enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};","enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR=0,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};")
            render=render.replace("std::weak_ptr<gamescope::CReleaseTimelinePoint> release;","std::weak_ptr<gamescope::CReleaseTimelinePoint> release;\n        allyfg::gamescope_integration::RawSdrEvidence color{};")
            render=render.replace("int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;","int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;\n        std::shared_ptr<int> hdr_metadata_blob{};")
            # Exercise the identical stock API fixture with RIFE's exact
            # storage size, workgroup/sampler, and immutable mode selection.
            src=(HERE/"test_stock_downscale_mock.cpp").read_text()
            src=src.replace("StockDownscale","RifeStockDownscale").replace("ALLYFG_DOWNSCALE_APPID","ALLYFG_RIFE_INPUT_APPID").replace("downscale_target_app_id","rife_target_app_id")
            src=src.replace("surface,tex.get(),acq,rel};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB};",
                "surface,tex.get(),acq,rel,raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false)};FrameInfo_t::Layer_t layer{tex,1.0f,GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR};")
            src=src.replace("l.maxComputeWorkGroupCount[0]=48;l.maxComputeWorkGroupCount[1]=32","l.maxComputeWorkGroupCount[0]=24;l.maxComputeWorkGroupCount[1]=16")
            src=src.replace("l.maxComputeWorkGroupSize[1]=8","l.maxComputeWorkGroupSize[1]=16").replace("l.maxComputeWorkGroupInvocations=64","l.maxComputeWorkGroupInvocations=256")
            src=src.replace("VK_FILTER_LINEAR","VK_FILTER_NEAREST").replace("x==48&&y==32","x==24&&y==16").replace("m.end(),0x5a","m.end(),0")
            src=src.replace("counter=6;assert(!x.record(a,tag,layer));","""tag.color=raw_source_color(VK_COLOR_SPACE_HDR10_ST2084_EXT,false);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color(VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT,false);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color({},true);assert(!x.record(a,tag,layer));
    tag.color=raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false);layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;assert(!x.record(a,tag,layer));
    layer.colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;layer.hdr_metadata_blob=std::make_shared<int>(1);assert(!x.record(a,tag,layer));
    layer.hdr_metadata_blob.reset();assert(imports==0);
    counter=6;assert(!x.record(a,tag,layer));""")
            src=src.replace("if(mode==\"conflict\"){","""if(mode=="both-compute"){
            setenv("ALLYFG_DOWNSCALE_APPID","43",1);setenv("ALLYFG_RIFE_INPUT_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);
            assert(!capture_target_app_id()&&!downscale_target_app_id()&&!rife_target_app_id());
        }else if(mode=="conflict"){""")
            src=src.replace('unsetenv("ALLYFG_SNAPSHOT_APPID");unsetenv("ALLYFG_RIFE_INPUT_APPID");','unsetenv("ALLYFG_SNAPSHOT_APPID");unsetenv("ALLYFG_DOWNSCALE_APPID");unsetenv("ALLYFG_RIFE_INPUT_APPID");')
            src=src.replace('setenv("ALLYFG_RIFE_INPUT_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);unsetenv("ALLYFG_SNAPSHOT_APPID");','setenv("ALLYFG_RIFE_INPUT_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);unsetenv("ALLYFG_SNAPSHOT_APPID");unsetenv("ALLYFG_DOWNSCALE_APPID");')
            src=src.replace("constexpr uint32_t code[5]","static_assert(RifeStockDownscale::bytes==1179648);static_assert(StockDownscale::bytes==393216);\n    assert(rife_capture_word_valid(0)&&rife_capture_word_valid(0x80000000u)&&rife_capture_word_valid(0x3f800000u));\n    assert(!rife_capture_word_valid(0x7f800000u)&&!rife_capture_word_valid(0x7fc00000u)&&!rife_capture_word_valid(0xbf000000u)&&!rife_capture_word_valid(0x3f800001u));\n    constexpr uint32_t code[5]")
            # A bad actual coherent-slot tensor must fault the worker and
            # never be counted, published, reclaimed or approved for shutdown.
            src=src.replace("bool fail_pipeline=false", "bool bad_tensor=false,small_workgroup=false;\nbool fail_pipeline=false")
            src=src.replace("l.maxComputeWorkGroupInvocations=256", "l.maxComputeWorkGroupInvocations=small_workgroup?64:256")
            src=src.replace("m.end(),0);++dispatches","m.end(),0);if(bad_tensor){uint32_t nan=0x7fc00000u;std::memcpy(m.data(),&nan,4);}++dispatches")
            src=src.replace("{RifeStockDownscale x;assert(!x.init(code,sizeof(code),nullptr));}",
                "{RifeStockDownscale x;small_workgroup=true;assert(!x.init(code,sizeof(code),external_props));small_workgroup=false;}\n    {RifeStockDownscale x;assert(!x.init(code,sizeof(code),nullptr));}")
            src=src.replace("close(source_fd);assert(memory.empty());", """{RifeStockDownscale x;assert(x.init(code,sizeof(code),external_props));bad_tensor=true;
        auto t=x.record(a,tag,layer);assert(t);assert(x.submitted(*t,30));
        a.acquire.reset();a.release.reset();x.note_completed(30);x.poll(42,3,surface);
        for(int i=0;i<100&&!x.diagnostic_fault();++i)std::this_thread::sleep_for(2ms);
        assert(x.diagnostic_fault()&&x.diagnostic_count()==0);
        ++tag.commit_id;tex->allyFgSourceCommit=tag.commit_id;
        assert(!x.record(b,tag,layer));assert(!x.shutdown());}
    close(source_fd);assert(memory.empty());""")
            src=src.replace("int main(int argc,char** argv){", """VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL instance_proc(VkInstance,const char* name){
    return std::string_view{name}=="vkGetPhysicalDeviceExternalSemaphoreProperties"?
        reinterpret_cast<PFN_vkVoidFunction>(external_props):nullptr;
}
int main(int argc,char** argv){""")
            src=src.replace("close(source_fd);assert(memory.empty());", """bad_tensor=false;
    auto routed=rife_record(a,tag,layer,code,sizeof(code),instance_proc,handle<VkInstance>());
    assert(routed&&stock_rife_instance()&&!stock_downscale_instance());
    assert(downscale_submitted(*routed,40));
    a.acquire.reset();a.release.reset();downscale_note_completed(40);capture_poll(0,0,nullptr);
    capture_shutdown();assert(!stock_rife_instance()&&!stock_downscale_instance());
    close(source_fd);assert(memory.empty());""")
            render,src=self.adjust_mock(render,src)
            (mock/"rendervulkan.hpp").write_text(render);(mock/"Timeline.h").write_text(sdr.TIMELINE)
            main=mock/"rife.cpp";main.write_text(src)
            sdr.compile_run(mock,main,thread=True)
            binary=mock/"rife-test"
            for mode in ("conflict","native","raw-off","both-compute")+self.extra_mock_modes():
                subprocess.run([str(binary),mode],check=True,timeout=5)


if __name__=="__main__":unittest.main()
