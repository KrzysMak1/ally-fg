"""Apply exact alternative overlay to disposable sampled-profile files and run source-fragment/stock-command mocks.
No full Gamescope build, stock session, device, model, or presentation execution.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from verify_viewport_sample_handoff import mock_api, HEADERS

HERE=Path(__file__).resolve().parent
MACRO="ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT"
PINS={"steamcompmgr.cpp":"b96be98a069895088504a9c62e60399a0bd507a9",
      "rendervulkan.cpp":"f501669e12b9186edd45914892bccb68ed75df70",
      "rendervulkan.hpp":"a7476f6b5edde6f73372d324a1d759004aad6549",
      "AllyFG/stock_downscale.hpp":"023b39c06d3757ddadbeae75ab677243e36ac3a4"}

def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()

def macro_off(text):
    state=None;result=[]
    for line in text.splitlines(keepends=True):
        if line.strip()==f"#ifdef {MACRO}":
            assert state is None;state=False
        elif state is not None and line.strip()=="#else":
            assert state is False;state=True
        elif state is not None and line.strip()=="#endif":
            state=None
        elif state is not False:
            result.append(line)
    assert state is None
    return "".join(result)

def checked_replace(text,old,new):
    assert text.count(old)==1,old
    return text.replace(old,new)

def run(base):
    with tempfile.TemporaryDirectory(prefix="ally-logical-overlay-") as temp:
        work=Path(temp);src=work/"src";src.mkdir()
        original={}
        for path,pin in PINS.items():
            raw=(base/"src"/path).read_bytes();assert blob(raw)==pin,path;original[path]=raw
            (src/path).parent.mkdir(parents=True,exist_ok=True);(src/path).write_bytes(raw)
        subprocess.run(["git","apply","--check",HERE/"gamescope-viewport-logical-placement.patch"],cwd=work,check=True)
        subprocess.run(["git","apply",HERE/"gamescope-viewport-logical-placement.patch"],cwd=work,check=True)
        for path,raw in original.items():
            assert macro_off((src/path).read_text()).encode()==raw,path
        for name in ("viewport_logical_placement.hpp","viewport_logical_tile.hpp"):
            assert (src/"AllyFG"/name).read_bytes()==(HERE/name).read_bytes()
        # No shader, backend, source import, commit, display or build changes.
        expected=set(PINS)|{"AllyFG/viewport_logical_placement.hpp","AllyFG/viewport_logical_tile.hpp"}
        assert {str(p.relative_to(src)) for p in src.rglob("*") if p.is_file()}==expected
        # Compile exact added paint block and exact enclosing stock downscale
        # branch against source-shaped stand-ins and the *actual patched* capture
        # class, with command/FD/semaphore/slot lifecycle mocked by existing test.
        steam=(src/"steamcompmgr.cpp").read_text();render=(src/"rendervulkan.cpp").read_text()
        header=(src/"rendervulkan.hpp").read_text()
        assert "vec2_t offset = { 0.0f, 0.0f };" in header and "vec2_t scale = { 1.0f, 1.0f };" in header
        start=steam.index(f"#ifdef {MACRO}",steam.index("frameInfo->allyFgBase = { allyTarget"))
        paint=steam[start:steam.index("#endif",start)+len("#endif")]
        start=render.index("if ( frameInfo->allyFgBase.app_id && frameInfo->layers.count() == 1")
        stop=render.index("\n\t\telse if ( allyfg::gamescope_integration::rife_target_app_id() )",start)
        branch=render[start:stop]+"\n}\n"
        mock=work/"mock";shutil.copytree(base/"src"/"AllyFG",mock/"AllyFG")
        for path in expected:
            if path.startswith("AllyFG/"):shutil.copy2(src/path,mock/path)
        mock_api(mock)
        hp=mock/"rendervulkan.hpp";h=hp.read_text()
        h=checked_replace(h,'#include "AllyFG/viewport_sample_bounds.hpp"',
            '#include "AllyFG/viewport_sample_bounds.hpp"\n#include "AllyFG/viewport_logical_tile.hpp"\n'
            'struct vec2_t {float x,y;};\nenum class GamescopeUpscaleScaler {AUTO,INTEGER,FIT,FILL,STRETCH};\n'
            'enum class GamescopeUpscaleFilter {LINEAR,NEAREST};\nenum {EOTF_Gamma22,EOTF_PQ};')
        h=checked_replace(h,'ViewportCommitMetadata viewport{};', 'ViewportCommitMetadata viewport{};\n'
            f'#ifdef {MACRO}\n        allyfg::gamescope_integration::ViewportLogicalPaint logicalPaint{{}};\n'
            '        allyfg::gamescope_integration::ViewportBasePlacement logicalComposite{};\n#endif')
        # The exact stock offsetPixelCenter method (not a reimplemented formula).
        center_start=header.index('vec2_t offsetPixelCenter() const');center_end=header.index('\n\t\t}',center_start)+len('\n\t\t}')
        h=checked_replace(h,'int eAlphaBlendingMode=0;', 'int eAlphaBlendingMode=0;\n'
            '        std::shared_ptr<int> ctm{},acquirePoint{};\n'
            '        bool applyColorMgmt=false;\n        int zpos=0;\n        vec2_t scale{1,1},offset{0,0};\n'
            '        GamescopeUpscaleFilter filter=GamescopeUpscaleFilter::LINEAR;\n'+header[center_start:center_end])
        h=checked_replace(h,'\n};\nstruct CVulkanDevice {', '''
    struct {Layer_t layer{};unsigned n=1; unsigned count()const{return n;}
        Layer_t& get(unsigned index){assert(index==0);return layer;}} layers;
    bool applyOutputColorMgmt=false,bRepeatFrame=false,bFadingOut=false,blurLayer0=false;
    bool useFSRLayer0=false,useNISLayer0=false,useSGSRLayer0=false;
    int outputEncodingEOTF=EOTF_Gamma22;
    GamescopeUpscaleScaler eUpscaleScaler=GamescopeUpscaleScaler::FIT;
};
struct CVulkanDevice {
    VkInstance instance(){return reinterpret_cast<VkInstance>(uintptr_t(1));}''')
        hp.write_text('#include <cassert>\n'+h)
        # Use the existing exact mock functions, but our own small main and
        # source fragment wrappers. The patched record() remains unmodified.
        s=(HERE/"test_stock_downscale_mock.cpp").read_text();prefix=s[:s.index('int main(int argc,char** argv)')]
        setup=s[s.index('    setenv("ALLYFG_DOWNSCALE_APPID","42",1);setenv("ALLYFG_RAW_IMAGE_CAPABILITY","1",1);unsetenv("ALLYFG_SNAPSHOT_APPID");'):s.index('    constexpr uint32_t code[5]')]
        prefix=checked_replace(prefix,'l.maxStorageBufferRange=','l.maxPushConstantsSize=128;l.maxStorageBufferRange=')
        prefix=checked_replace(prefix,'unsigned allocations=0','unsigned pushes=0,allocations=0')
        prefix=checked_replace(prefix,'assert(p->setLayoutCount==1);','assert(p->setLayoutCount==1&&p->pushConstantRangeCount==unsigned(viewport_sample_requested()));')
        setup=checked_replace(setup,'vk.CmdDispatch=dispatch;', '''vk.CmdDispatch=dispatch;
        vk.CmdPushConstants=[](VkCommandBuffer c,VkPipelineLayout,VkShaderStageFlags stage,uint32_t offset,uint32_t size,const void* bytes){
            assert(c==raw&&stage==VK_SHADER_STAGE_COMPUTE_BIT&&offset==0&&size==96);
            auto& g=*static_cast<const ViewportSampleBounds*>(bytes);
            assert(g.coordinates.destination[2]==384);
#if defined(ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT)
            assert(g.coordinates.destination[1]==64&&g.coordinates.destination[3]==128);
            assert((g.coordinates.clip==std::array<int32_t,4>{0,64,384,192}));
#else
            assert(g.coordinates.destination[1]==0&&g.coordinates.destination[3]==256);
#endif
            ++pushes;
        };''')
        wrappers='''
namespace PaintWindowFlag {constexpr unsigned BasePlane=1,DrawBorders=8;}
struct Window{};
struct Commit{ViewportCommitMetadata allyFgViewport{};uint64_t commitID=7;};
uint32_t currentOutputWidth=4,currentOutputHeight=4,g_nOutputWidth=4,g_nOutputHeight=4,g_uOutputRotation=0,g_uCompositeDebug=0;
int g_nNestedWidth=4,g_nNestedHeight=4;
float globalScaleRatio=1,zoomScaleRatio=1;
bool g_bOutputHDREnabled=false,g_bColorSliderInUse=false;
std::string g_reshade_effect;
constexpr uint32_t g_zposBase=0;
constexpr uint32_t cs_allyfg_viewport_sample[5]={0x07230203},cs_allyfg_diagnostic_downscale[5]={0x07230203};
static PFN_vkVoidFunction VKAPI_CALL query_instance(VkInstance,const char* name){
    return std::string_view{name}=="vkGetPhysicalDeviceExternalSemaphoreProperties"?reinterpret_cast<PFN_vkVoidFunction>(external_props):nullptr;}
const auto g_pfn_vkGetInstanceProcAddr=&query_instance;
void observe(FrameInfo_t* frameInfo,Commit* lastCommit,Window* w,Window* scaleW,Window* fit,unsigned flags){
    auto* layer=&frameInfo->layers.layer;uint32_t allyTarget=42;float flOpacityScale=1;
    (void)lastCommit;(void)w;(void)scaleW;(void)fit;(void)flags;(void)layer;(void)allyTarget;(void)flOpacityScale;
'''+paint+'''
}
std::optional<SnapshotSlots::Ticket> draw(FrameInfo_t* frameInfo,CVulkanCmdBuffer* cmdBuffer,
    const gamescope::Rc<CVulkanTexture>& compositeImage,bool partial=false){
    bool increment=true,bPreemptiveUpscale=false,pPipewireTexture=false,pOutputOverride=false;
    uint32_t uOutputRotation=g_uOutputRotation;(void)increment;(void)uOutputRotation;(void)compositeImage;
    std::optional<SnapshotSlots::Ticket> allyDownscale;
'''+branch+'''
    return allyDownscale;
}
'''
        main='''int main(){\n'''+setup+'''
    auto tex=std::make_shared<CVulkanTexture>();auto target=std::make_shared<CVulkanTexture>();auto acq=std::make_shared<gamescope::CAcquireTimelinePoint>();auto rel=std::make_shared<gamescope::CReleaseTimelinePoint>();
    auto* surface=reinterpret_cast<wlr_surface*>(0x1000);
    tex->allyFgSourceCommit=7;
    tex->proof=RawSampleCapability{{image,view,VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,VK_IMAGE_USAGE_SAMPLED_BIT,{},7,1},VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT};
    FrameInfo_t frame{};frame.allyFgBase={42,3,7,surface,tex.get(),acq,rel,raw_source_color(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,false)};
    frame.layers.layer.tex=tex;
    struct State{int seq=3,width=2,height=1,buffer_width=4,buffer_height=4,scale=1,transform=1;
        struct{bool has_src=true,has_dst=true;ViewportBox src{1,1,2,2};int dst_width=2,dst_height=1;}viewport;} state;
    frame.allyFgBase.viewport=snapshot_viewport(state,4,4,[]{return ViewportBox{1,1,2,2};});assert(frame.allyFgBase.viewport.valid());
    Commit commit{frame.allyFgBase.viewport,7};Window window;
    CVulkanCmdBuffer cmd;
#ifdef ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT
    if(viewport_sample_requested()){
        assert(!draw(&frame,&cmd,target));
        if(!viewport_metadata_enabled()){
            observe(&frame,&commit,&window,&window,nullptr,9);
            assert(!draw(&frame,&cmd,target)&&allocations==0&&imports==0&&dispatches==0);
            close(source_fd);return 0;
        }
        observe(&frame,&commit,&window,&window,&window,9);assert(!draw(&frame,&cmd,target)); // fit override missing proof
        observe(&frame,&commit,&window,&window,nullptr,9);assert(frame.allyFgBase.logicalPaint.commit_id==7);
        assert(frame.allyFgBase.logicalPaint.observed.route==ViewportBasePlacement::Route::unsupported);
        frame.layers.n=2;assert(!draw(&frame,&cmd,target));frame.layers.n=1;
        frame.layers.layer.zpos=1;assert(!draw(&frame,&cmd,target));frame.layers.layer.zpos=0;
        assert(!draw(&frame,&cmd,tex));
        assert(!draw(&frame,&cmd,target,true));
        frame.layers.layer.offset.x=1;assert(!draw(&frame,&cmd,target));frame.layers.layer.offset.x=0;
        g_bOutputHDREnabled=true;assert(!draw(&frame,&cmd,target));g_bOutputHDREnabled=false;
        g_uOutputRotation=1;assert(!draw(&frame,&cmd,target));g_uOutputRotation=0;
        g_bColorSliderInUse=true;assert(!draw(&frame,&cmd,target));g_bColorSliderInUse=false;
        frame.useFSRLayer0=true;assert(!draw(&frame,&cmd,target));frame.useFSRLayer0=false;
        frame.bRepeatFrame=true;assert(!draw(&frame,&cmd,target));frame.bRepeatFrame=false;
        frame.applyOutputColorMgmt=true;assert(!draw(&frame,&cmd,target));frame.applyOutputColorMgmt=false;
        frame.layers.layer.opacity=.5f;assert(!draw(&frame,&cmd,target));frame.layers.layer.opacity=1;
        frame.layers.layer.alpha=false;assert(!draw(&frame,&cmd,target));frame.layers.layer.alpha=true;
        zoomScaleRatio=2;assert(!draw(&frame,&cmd,target));zoomScaleRatio=1;
        currentOutputWidth=g_nOutputWidth=8;assert(!draw(&frame,&cmd,target));currentOutputWidth=g_nOutputWidth=4;
        frame.allyFgBase.logicalPaint.commit_id=8;assert(!draw(&frame,&cmd,target));frame.allyFgBase.logicalPaint.commit_id=7;
        assert(allocations==0&&imports==0&&dispatches==0&&pushes==0);
    }
#else
    observe(&frame,&commit,&window,&window,nullptr,9);
#endif
    auto t=draw(&frame,&cmd,target);assert(t&&allocations==2&&imports==1&&dispatches==1&&pushes==unsigned(viewport_sample_requested()));
#ifdef ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT
    assert(frame.allyFgBase.logicalComposite.route==ViewportBasePlacement::Route::unsupported); // local final tag only
#endif
    assert(downscale_submitted(*t,11));cmd.acquire.reset();cmd.release.reset();downscale_note_completed(11);
    capture_poll(42,3,surface);
    for(int i=0;i<100&&stock_downscale_instance()->diagnostic_count()==0;++i)std::this_thread::sleep_for(2ms);
    assert(stock_downscale_instance()->diagnostic_count()==1);
    capture_shutdown();assert(!stock_downscale_instance()&&memory.empty()&&buffer_memory.empty());
    close(source_fd);
}
'''
        cpp=mock/"test.cpp";cpp.write_text(prefix+wrappers+main)
        for enabled in (False,True):
            command=["g++","-std=c++23","-ffast-math","-fno-exceptions","-pthread","-Wall","-Wextra","-Werror","-pedantic","-I",HEADERS]
            if enabled:command.append(f"-D{MACRO}")
            binary=mock/("on" if enabled else "off")
            subprocess.run(command+[cpp,"-o",binary],check=True)
            env={k:v for k,v in os.environ.items() if not k.startswith("ALLYFG_")}
            for selected in ("0","1"):
                subprocess.run([binary],check=True,timeout=12,env=dict(env,ALLYFG_VIEWPORT_METADATA="1",ALLYFG_VIEWPORT_SAMPLE=selected))
            if enabled:
                subprocess.run([binary],check=True,timeout=12,env=dict(env,ALLYFG_VIEWPORT_METADATA="0",ALLYFG_VIEWPORT_SAMPLE="1"))
        print("Exact macro-off four sources identical; actual patched paint/full-route/stock command fragments mock PASS in four mode combinations + metadata-off refusal.")

if __name__=="__main__":
    run(Path(sys.argv[1]))
