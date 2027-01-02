"""Actual CPU Vulkan execution of pinned stock command-copy primitives, not external images."""
import os
import resource
from pathlib import Path
import subprocess
import sys
import tempfile
from verify_composite_gpu_copy_source import HERE, PINS, blob, section

def run(sample, stock):
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    for name in ("rendervulkan.cpp", "rendervulkan.hpp"):
        assert blob((sample/"src"/name).read_bytes()) == PINS[name], name
    assert blob((stock/"src/rc.h").read_bytes()) == "5f80bb132e0c2fc4f68e32378569a81ab96620de"
    assert blob((stock/"src/Lilypad/Utils/Rc.h").read_bytes()) == "e3d38858450163209ba5ff6a3f4c94f1e1438998"
    source=(sample/"src/rendervulkan.cpp").read_text()
    header=(sample/"src/rendervulkan.hpp").read_text()
    methods=section(source,"void CVulkanCmdBuffer::copyImage(","void CVulkanCmdBuffer::clearImage(")
    methods+=section(source,"void CVulkanCmdBuffer::prepareSrcImage(","CVulkanDevice g_device;")
    state=section(header,"struct TextureState\n","class CVulkanCmdBuffer\n")
    fixture=(HERE/"composite_gpu_copy_vulkan_fixture.inc").read_text()
    for marker,part in (("// TEXTURE_STATE",state),("// COPY_METHODS",methods)):
        assert fixture.count(marker)==1
        fixture=fixture.replace(marker,part)
    with tempfile.TemporaryDirectory(prefix="ally-copy-vulkan-") as temp:
        path=Path(temp);cpp=path/"fixture.cpp";exe=path/"fixture";cpp.write_text(fixture)
        command=["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror",
                        "-Wno-missing-field-initializers","-pedantic","-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),
                        "-I",str(stock/"src"),"-I",str(HERE),str(cpp),
                        os.getenv("ALLY_VULKAN_LOADER","-lvulkan"),"-o",str(exe)]
        subprocess.run(command,check=True)
        # Caller must explicitly pin the trusted lavapipe ICD, not an arbitrary or default GPU.
        manifest=os.environ.get("VK_DRIVER_FILES")
        assert manifest and Path(manifest).is_file() and os.environ.get("VK_ICD_FILENAMES")==manifest
        assert os.environ.get("VK_INSTANCE_LAYERS")=="VK_LAYER_KHRONOS_validation"
        assert os.environ.get("VK_LAYER_ENABLES")=="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT"
        result=subprocess.run([exe],check=True,capture_output=True,text=True,timeout=20)
        print(result.stdout,end="");print(result.stderr,end="",file=sys.stderr)
        combined=result.stdout+result.stderr
        assert "Validation Error" not in combined and "SYNC-HAZARD" not in combined and "VUID-" not in combined
        assert "12 exact BGRA8 readbacks, 33708176 bytes; command refs retained through fence/reset" in result.stdout
        print("PASS CPU Vulkan exact stock copy/state/barrier primitive, no external image, compositor runtime or NPU")
        # Deliberately omit only the image-copy barrier in the extracted
        # fixture; do not modify any stock source. Confirm the validation
        # signal is observable rather than interpreting silent output as proof.
        target="prepareDestImage(dst.get());\n\tinsertBarrier();\n\n\tm_device->vk.CmdCopyImage("
        assert fixture.count(target)==1
        cpp.write_text(fixture.replace(target,target.replace("\tinsertBarrier();\n",""))
                       .replace(",std::pair{257u,129u},std::pair{1920u,1080u}",""))
        subprocess.run(command,check=True)
        negative=subprocess.run([exe],capture_output=True,text=True,timeout=20,cwd=path)
        nlog=negative.stdout+negative.stderr
        assert "SYNC-HAZARD-READ-AFTER-WRITE" in nlog, nlog
        diagnostics=[line for line in nlog.splitlines() if "SYNC-HAZARD-READ-AFTER-WRITE" in line]
        assert diagnostics
        print("PASS deliberately missing copy barrier detected by actual Vulkan validation:",diagnostics[0][:240])

if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
