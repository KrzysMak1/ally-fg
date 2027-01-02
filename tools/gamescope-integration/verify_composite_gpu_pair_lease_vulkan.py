"""Actual private textures and immutable reduced pair lease, CPU Vulkan only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from verify_composite_gpu_copy_source import HERE,PINS,blob,section

def run(sample,stock):
    for name in ("rendervulkan.cpp","rendervulkan.hpp"):
        assert blob((sample/"src"/name).read_bytes())==PINS[name]
    assert blob((stock/"src/rc.h").read_bytes())=="5f80bb132e0c2fc4f68e32378569a81ab96620de"
    assert blob((stock/"src/Lilypad/Utils/Rc.h").read_bytes())=="e3d38858450163209ba5ff6a3f4c94f1e1438998"
    source=(sample/"src/rendervulkan.cpp").read_text();header=(sample/"src/rendervulkan.hpp").read_text()
    methods=section(source,"void CVulkanCmdBuffer::copyImage(","void CVulkanCmdBuffer::clearImage(")
    methods+=section(source,"void CVulkanCmdBuffer::prepareSrcImage(","CVulkanDevice g_device;")
    fixture=(HERE/"composite_reduced_vulkan_fixture.inc").read_text()
    fixture=fixture.replace('#include "composite_reduced_compute.hpp"', '#include "composite_reduced_compute.hpp"\n#include "composite_gpu_pair_lease.hpp"\n#include <memory>\n#include <thread>\n#include <latch>')
    needle="        for(unsigned i=0;i<4;++i){"
    assert fixture.count(needle)==1
    fixture=fixture.replace(needle,"        auto lease=std::make_unique<allyfg::gamescope_integration::CompositeGpuPairLease>();\n"+needle)
    needle="            ++pairs;total+=bytes;"
    assert fixture.count(needle)==1
    fixture=fixture.replace(needle,(HERE/"composite_gpu_pair_lease_vulkan_fixture.inc").read_text()+needle)
    for marker,part in (("// TEXTURE_STATE",section(header,"struct TextureState\n","class CVulkanCmdBuffer\n")),("// COPY_METHODS",methods)):
        assert fixture.count(marker)==1;fixture=fixture.replace(marker,part)
    shader=HERE.parent/"rife-vulkan-input/rife_input.comp"
    assert (sample/"src/shaders/cs_allyfg_rife_input.comp").read_bytes()==shader.read_bytes()
    with tempfile.TemporaryDirectory(prefix="ally-composite-reduced-") as temp:
        path=Path(temp);cpp=path/"fixture.cpp";exe=path/"fixture";spv=path/"input.spv";cpp.write_text(fixture)
        subprocess.run(["glslangValidator","-V","--target-env","vulkan1.1",shader,"-o",spv],check=True)
        subprocess.run(["spirv-val","--target-env","vulkan1.1",spv],check=True)
        subprocess.run(["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror",
                        "-Wno-missing-field-initializers","-pedantic","-pthread","-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),
                        "-I",str(stock/"src"),"-I",str(HERE),str(cpp),
                        os.getenv("ALLY_VULKAN_LOADER","-lvulkan"),"-o",str(exe)],check=True)
        manifest=os.environ.get("VK_DRIVER_FILES")
        assert manifest and Path(manifest).is_file() and os.environ.get("VK_ICD_FILENAMES")==manifest
        assert os.environ.get("VK_INSTANCE_LAYERS")=="VK_LAYER_KHRONOS_validation"
        assert os.environ.get("VK_LAYER_ENABLES")=="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT"
        result=subprocess.run([exe,spv],check=True,capture_output=True,text=True,timeout=20)
        print(result.stdout,end="");print(result.stderr,end="",file=sys.stderr)
        assert not any(n in result.stdout+result.stderr for n in ("Validation Error","SYNC-HAZARD","VUID-"))
        assert "12 tensors, 33708176 native bytes" in result.stdout
        assert result.stdout.count("Actual private GPU pair lease retired") == 6
        print("PASS actual private textures + immutable reduced lease, acceptance and cancellation; no app buffer/foreign image, no model")
if __name__=="__main__":run(Path(sys.argv[1]),Path(sys.argv[2]))
