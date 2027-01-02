"""Exact worker-pending preimage and actual private A/B/out stock command refs, CPU Vulkan."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import verify_composite_gpu_copy_source as base
from verify_composite_gpu_copy_source import HERE,blob,section

MACRO="ALLYFG_EXPERIMENTAL_PRIVATE_RIFE_COMPOSITION"
def run(worker,stock):
    with tempfile.TemporaryDirectory(prefix="ally-private-rife-composition-") as tmp:
        path=Path(tmp);src=path/"src";src.mkdir()
        images=json.loads((HERE/"compile-profile-images.json").read_text())["composite-worker-pending"]
        originals={}
        for name in ("rendervulkan.cpp","rendervulkan.hpp"):
            raw=(worker/"src"/name).read_bytes()
            assert hashlib.sha256(raw).hexdigest()==images["src/"+name]
            (src/name).write_bytes(raw);originals[name]=raw
        for extra in (["--check"],[]):
            subprocess.run(["git","apply",*extra,HERE/"gamescope-private-rife-composition-ownership.patch"],cwd=path,check=True)
        for name,raw in originals.items():
            previous=base.MACRO;base.MACRO=MACRO
            try:assert base.macro_off((src/name).read_text()).encode()==raw,name
            finally:base.MACRO=previous
        rv=(src/"rendervulkan.cpp").read_text();rh=(src/"rendervulkan.hpp").read_text()
        assert blob((stock/"src/rc.h").read_bytes())=="5f80bb132e0c2fc4f68e32378569a81ab96620de"
        assert blob((stock/"src/Lilypad/Utils/Rc.h").read_bytes())=="e3d38858450163209ba5ff6a3f4c94f1e1438998"
        methods=section(rv,"#ifdef "+MACRO+"\n// Inactive source prerequisite.","void CVulkanCmdBuffer::clearImage(")
        methods+=section(rv,"void CVulkanCmdBuffer::prepareSrcImage(","CVulkanDevice g_device;")
        # Actual source allocation gate explicitly separates the two markers,
        # same bounded cap before actual memory allocation and no export/map.
        base.ordered(rv,"if(allyPrivateRenderTarget&&!allyPrivateAllocationCap)return false",
            "flags.bStorage != allyPrivateRenderTarget","allocInfo.allocationSize > allyPrivateAllocationCap",
            "m_allyPrivateCompositeRenderTarget = allyPrivateAllocationCap != 0&&allyPrivateRenderTarget")
        assert ".shaderStorageImageWriteWithoutFormat = VK_TRUE" in rv
        cap=(HERE/"private_rife_composition_cap_fixture.inc").read_text()
        start=rv.index("#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY\n#ifdef "+MACRO+"\nbool CVulkanTexture::BInit(")
        init=rv[start:rv.index("bool CVulkanTexture::BInitFromSwapchain",start)]
        flags=section(init,"#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY\n\tm_allyPrivateCompositeCopyTarget = false;","\tm_AllyRawSampleCapability.reset();")
        memory=section(init,"#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY\n\t// Cap the actual required memory","\tm_size = allocInfo.allocationSize;")
        mark=section(init,"#ifdef ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY\n#ifdef "+MACRO+"\n\tm_allyPrivateCompositeCopyTarget = allyPrivateAllocationCap","\tm_bInitialized = true;")
        for marker,part in (("// CAP_FLAGS",flags),("// CAP_MEMORY",memory),("// CAP_MARK",mark)):
            assert cap.count(marker)==1;cap=cap.replace(marker,part)
        capcpp=path/"cap.cpp";capexe=path/"cap";capcpp.write_text(cap)
        subprocess.run(["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror","-pedantic",
                        "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY","-D"+MACRO,"-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),
                        "-I",str(HERE),str(capcpp),"-o",str(capexe)],check=True)
        subprocess.run([capexe],check=True,timeout=10)
        print("PASS exact private copy/storage cap and exclusive marker fragments")

        fixture=(HERE/"composite_reduced_vulkan_fixture.inc").read_text()
        fixture=fixture[:fixture.index("    unsigned pairs=0;")]+(HERE/"private_rife_composition_fixture.inc").read_text()
        fixtures={
            '#include "composite_reduced_compute.hpp"':'#include <algorithm>',
            'uint32_t w_,h_;bool output_;':'uint32_t w_,h_;bool output_,render_;VkFormat fmt_;',
            'CVulkanTexture(uint32_t w,uint32_t h,bool output):w_(w),h_(h),output_(output){':'CVulkanTexture(uint32_t w,uint32_t h,bool output,VkFormat fmt=VK_FORMAT_B8G8R8A8_UNORM,bool render=false):w_(w),h_(h),output_(output),render_(render),fmt_(fmt){',
            'VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT;':'VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT;if(render_)ci.usage|=VK_IMAGE_USAGE_STORAGE_BIT;',
            'VkFormat format()const{return VK_FORMAT_B8G8R8A8_UNORM;}':'VkFormat format()const{return fmt_;}',
            'bool AllyPrivateCompositeCopyTarget()const{return !output_;}':'bool AllyPrivateCompositeCopyTarget()const{return !output_&&!render_&&fmt_==VK_FORMAT_B8G8R8A8_UNORM;}\n    bool AllyPrivateCompositeRenderTarget()const{return render_;}void* GetBackendFb(){return nullptr;}void* mappedData(){return nullptr;}uint32_t contentWidth(){return w_;}uint32_t contentHeight(){return h_;}',
            'uint32_t m_queueFamily;std::unordered_map':'VkQueue m_queue=g_device.q;CVulkanTexture* m_target=nullptr;std::array<CVulkanTexture*,4> m_boundTextures{};\n    uint32_t m_queueFamily;std::unordered_map',
            '    void copyImage(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>);':'    bool AllyPreparePrivateRifeComposition(const gamescope::Rc<CVulkanTexture>&,const gamescope::Rc<CVulkanTexture>&,const gamescope::Rc<CVulkanTexture>&) noexcept;\n    bool AllyMarkPrivateRifeCompositionWritten(CVulkanTexture*) noexcept;\n    void copyImage(gamescope::Rc<CVulkanTexture>,gamescope::Rc<CVulkanTexture>);',
            '    OK(vkCreateDevice(physical,&dci,nullptr,&g_device.dev));':'    VkPhysicalDeviceFeatures supported{};vkGetPhysicalDeviceFeatures(physical,&supported);assert(supported.shaderStorageImageWriteWithoutFormat);\n    VkPhysicalDeviceFeatures enabled{};enabled.shaderStorageImageWriteWithoutFormat=VK_TRUE;dci.pEnabledFeatures=&enabled;\n    OK(vkCreateDevice(physical,&dci,nullptr,&g_device.dev));',
            "// TEXTURE_STATE":section(rh,"struct TextureState\n","class CVulkanCmdBuffer\n"),
            "// COPY_METHODS":methods,
        }
        for old,new in fixtures.items():
            assert fixture.count(old)==1,old;fixture=fixture.replace(old,new)
        cpp=path/"fixture.cpp";exe=path/"fixture";spv=path/"compose.spv";cpp.write_text(fixture)
        shader=HERE.parent/"rife-renderer/rife_compose.comp"
        subprocess.run(["glslangValidator","-V","--target-env","vulkan1.1",shader,"-o",spv],check=True)
        subprocess.run(["spirv-val","--target-env","vulkan1.1",spv],check=True)
        subprocess.run(["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror",
                        "-Wno-missing-field-initializers","-pedantic","-D"+MACRO,"-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),
                        "-I",str(stock/"src"),"-I",str(HERE),str(cpp),
                        os.getenv("ALLY_VULKAN_LOADER","-lvulkan"),"-o",str(exe)],check=True)
        manifest=os.environ.get("VK_DRIVER_FILES")
        assert manifest and Path(manifest).is_file() and os.environ.get("VK_ICD_FILENAMES")==manifest
        assert os.environ.get("VK_INSTANCE_LAYERS")=="VK_LAYER_KHRONOS_validation"
        assert os.environ.get("VK_LAYER_ENABLES")=="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT"
        result=subprocess.run([exe,spv],check=True,capture_output=True,text=True,timeout=20)
        print(result.stdout,end="");print(result.stderr,end="",file=sys.stderr)
        assert not any(n in result.stdout+result.stderr for n in ("Validation Error","SYNC-HAZARD","VUID-"))
        assert "3 private RIFE synthetic field cases / 24 pixels" in result.stdout
        print("PASS exact prior macro-off bytes and actual private ownership/visibility with neutral RIFE shader")
if __name__=="__main__":run(Path(sys.argv[1]),Path(sys.argv[2]))
