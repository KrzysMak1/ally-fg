"""Run against a disposable copy of Stage9 + viewport metadata sources."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from test_stock_snapshot_api import RENDER, TIMELINE, HEADERS

HERE = Path(__file__).resolve().parent


def mock_api(mock):
    extra_functions="".join(f"        PFN_vk{n} {n};\n" for n in (
        "GetPhysicalDeviceProperties","GetPhysicalDeviceQueueFamilyProperties","CreateShaderModule",
        "CreateComputePipelines","DestroyPipeline","CreateDescriptorSetLayout","DestroyDescriptorSetLayout",
        "CreatePipelineLayout","DestroyPipelineLayout","CreateDescriptorPool","DestroyDescriptorPool",
        "AllocateDescriptorSets","UpdateDescriptorSets","CreateSampler","DestroySampler","DestroySemaphore",
        "CmdBindPipeline","CmdBindDescriptorSets","CmdDispatch","CmdPushConstants"))
    render=RENDER.replace('#include "Timeline.h"','#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"\n#include "AllyFG/raw_sdr_admission.hpp"')
    render=render.replace("VkImage vkImage(); void* GetBackendFb();","""VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
    render=render.replace("        PFN_vkMapMemory MapMemory;",extra_functions+"        PFN_vkMapMemory MapMemory;")
    render=render.replace("enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};","enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR=0,GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};")
    render=render.replace("std::weak_ptr<gamescope::CReleaseTimelinePoint> release;","std::weak_ptr<gamescope::CReleaseTimelinePoint> release;\n        allyfg::gamescope_integration::RawSdrEvidence color{};")
    render=render.replace("int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;","int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;\n        std::shared_ptr<int> hdr_metadata_blob{};")
    render=render.replace('struct FrameInfo_t', '''#include "AllyFG/rife_reduced_pair.hpp"
#include "AllyFG/viewport_sample_bounds.hpp"
enum {ALPHA_BLENDING_MODE_PREMULTIPLIED=0};
struct FrameInfo_t''').replace('} allyFgBase;', '''
        allyfg::gamescope_integration::RifeFrameIdentity rife{};
        allyfg::gamescope_integration::ViewportCommitMetadata viewport{};
    } allyFgBase;''').replace('float opacity=1;', '''float opacity=1;
        bool hasAlpha() const {return alpha;}
''').replace('hdr_metadata_blob{};', '''hdr_metadata_blob{};
        bool alpha=true;
        int eAlphaBlendingMode=0;''')
    (mock/'rendervulkan.hpp').write_text(render)
    (mock/'Timeline.h').write_text(TIMELINE)


def run(base):
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        shutil.copytree(base/'src',root/'src')
        subprocess.run(['git','apply',HERE/'gamescope-viewport-sample.patch'],cwd=root,check=True)
        src=root/'src'
        for h in ('viewport_commit_metadata','viewport_geometry','viewport_gpu_coordinates','viewport_sample_bounds'):
            assert (src/'AllyFG'/f'{h}.hpp').read_bytes()==(HERE/f'{h}.hpp').read_bytes()
        assert 'lastCommit->AllyRawSourceColor(), {}, lastCommit->allyFgViewport' in (src/'steamcompmgr.cpp').read_text()
        shader=src/'shaders/cs_allyfg_viewport_sample.comp'
        subprocess.run(['glslangValidator','-V',shader,'-o',root/'sample.spv'],check=True)
        subprocess.run(['spirv-val',root/'sample.spv'],check=True)
        mock=root/'mock'
        shutil.copytree(src/'AllyFG',mock/'AllyFG')
        mock_api(mock)
        s=(HERE/'test_stock_downscale_mock.cpp').read_text()
        s=s.replace('surface,tex.get(),acq,rel};','surface,tex.get(),acq,rel,raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false)};')
        s=s.replace('GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB','GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR')
        s=s.replace('l.maxStorageBufferRange=', 'l.maxPushConstantsSize=128;l.maxStorageBufferRange=')
        s=s.replace('assert(p->setLayoutCount==1);','''assert(p->setLayoutCount==1);
        assert(p->pushConstantRangeCount==unsigned(viewport_sample_requested()));
        if(viewport_sample_requested()){assert(p->pPushConstantRanges->size==96);}''')
        s=s.replace('vk.CmdDispatch=dispatch;', '''vk.CmdDispatch=dispatch;
        vk.CmdPushConstants=[](VkCommandBuffer c,VkPipelineLayout,VkShaderStageFlags stage,uint32_t offset,uint32_t size,const void* data){
            assert(c==raw&&stage==VK_SHADER_STAGE_COMPUTE_BIT&&offset==0&&size==96);
            const auto& g=*static_cast<const ViewportSampleBounds*>(data);
            assert(g.taps[0]==(dispatches==0?1:0)&&g.taps[2]==(dispatches==0?3:2));
            assert(g.coordinates.destination[2]==384&&g.coordinates.destination[3]==256);
            assert(g.coordinates.origin_xaxis[3]==-0.5f);
            ++pushes;
        };''').replace('unsigned allocations=0','unsigned pushes=0,allocations=0')
        s=s.replace('counter=6;assert', '''struct State {
            int seq=3,width=2,height=2,buffer_width=4,buffer_height=4,scale=1,transform=1;
            struct {bool has_src=true,has_dst=false;ViewportBox src{1,1,2,2};int dst_width=0,dst_height=0;}viewport;
        } state;
        if(viewport_sample_requested()){
            assert(!x.record(a,tag,layer));
            tag.viewport=snapshot_viewport(state,4,4,[]{return ViewportBox{1,1,2,2};});
            layer.alpha=false;assert(!x.record(a,tag,layer));layer.alpha=true;
            layer.eAlphaBlendingMode=1;assert(!x.record(a,tag,layer));layer.eAlphaBlendingMode=0;
            assert(imports==0&&pushes==0);
        }
        counter=6;assert''')
        s=s.replace('auto t2=x.record', '''state.viewport.src.y=0;
        tag.viewport=snapshot_viewport(state,4,4,[]{return ViewportBox{0,1,2,2};});
        auto t2=x.record''')
        s=s.replace('assert(memory.empty()&&buffer_memory.empty()&&sem_destroys', '''assert(pushes==(viewport_sample_requested()?3u:0u));
        assert(memory.empty()&&buffer_memory.empty()&&sem_destroys''')
        cpp=mock/'test.cpp'
        cpp.write_text(s)
        subprocess.run(['g++','-std=c++23','-ffast-math','-fno-exceptions','-pthread','-Wall','-Wextra','-Werror','-I',HEADERS,cpp,'-o',mock/'test'],check=True)
        for value in ('0','1'):
            subprocess.run([mock/'test'],check=True,timeout=10,env=dict(os.environ,ALLYFG_VIEWPORT_METADATA='1',ALLYFG_VIEWPORT_SAMPLE=value))


if __name__=='__main__':
    run(Path(sys.argv[1]))
