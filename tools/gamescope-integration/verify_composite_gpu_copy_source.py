"""Apply exact sampled-profile alternative; compile actual stock copy/barrier/cap fragments with neutral Vulkan mocks."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
MACRO="ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY"
PINS={"steamcompmgr.cpp":"b96be98a069895088504a9c62e60399a0bd507a9",
      "rendervulkan.hpp":"a7476f6b5edde6f73372d324a1d759004aad6549",
      "rendervulkan.cpp":"f501669e12b9186edd45914892bccb68ed75df70"}

def blob(data):return hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()

def macro_off(text):
    depth=0;keep=True;result=[]
    for line in text.splitlines(keepends=True):
        directive=line.strip()
        if depth==0:
            if directive==f"#ifdef {MACRO}":depth=1;keep=False
            else:result.append(line)
        elif directive.startswith(("#if ","#ifdef ","#ifndef ")):
            depth+=1
            if keep:result.append(line)
        elif directive=="#endif":
            depth-=1
            if depth and keep:result.append(line)
        elif directive=="#else" and depth==1:
            assert not keep;keep=True
        elif keep:result.append(line)
    assert depth==0
    return "".join(result)

def section(text,start,end):
    at=text.index(start);return text[at:text.index(end,at)]

def ordered(text,*needles):
    pos=0
    for n in needles:pos=text.index(n,pos)+len(n)

def macro_body(text,needle):
    at=text.index(needle);start=text.rindex(f"#ifdef {MACRO}",0,at)
    return text[start:text.index("#endif",at)+len("#endif")]

def run(base,stock):
    with tempfile.TemporaryDirectory(prefix="ally-composite-gpu-copy-") as temp:
        work=Path(temp);src=work/"src";src.mkdir()
        original={}
        for path,pin in PINS.items():
            raw=(base/"src"/path).read_bytes();assert blob(raw)==pin,path;original[path]=raw
            (src/path).write_bytes(raw)
        shutil.copytree(base/"src"/"AllyFG",src/"AllyFG")
        subprocess.run(["git","apply","--check",HERE/"gamescope-composite-gpu-copy.patch"],cwd=work,check=True)
        subprocess.run(["git","apply",HERE/"gamescope-composite-gpu-copy.patch"],cwd=work,check=True)
        for path,raw in original.items():assert macro_off((src/path).read_text()).encode()==raw,path
        for name in ("composite_gpu_copy_stamp.hpp","composite_private_gpu_copy.hpp"):
            assert (src/"AllyFG"/name).read_bytes()==(HERE/name).read_bytes(),name
        assert blob((stock/"src/Lilypad/Utils/Rc.h").read_bytes())=="e3d38858450163209ba5ff6a3f4c94f1e1438998"
        assert blob((stock/"src/rc.h").read_bytes())=="5f80bb132e0c2fc4f68e32378569a81ab96620de"
        rv=(src/"rendervulkan.cpp").read_text();rh=(src/"rendervulkan.hpp").read_text();steam=(src/"steamcompmgr.cpp").read_text()
        ordered(steam,"frameInfo->allyFgBase = { allyTarget","copyStamp=ally_composite_copy_current(",
                "pConnector->GetConnectorID()!=frameInfo.allyFgBase.copyStamp.connector_id", "pConnector->Present( &frameInfo, async )")
        ordered(steam,"vulkan_garbage_collect();","vulkan_composite_gpu_copy_poll(")
        ordered(rv,"resetCmdBuffers(currentSeqNo);","composite_gpu_copy_note_completed(currentSeqNo)")
        composite=section(rv,"std::optional<uint64_t> vulkan_composite(","void vulkan_wait(")
        ordinary=section(composite,"\telse\n\t{\n\t\tcmdBuffer->bindPipeline( g_device.pipeline(SHADER_TYPE_BLIT", "\n\tif ( pPipewireTexture != nullptr )")
        ordered(ordinary,"bind_all_layers(","bindTarget(compositeImage)","cmdBuffer->dispatch(","composite_gpu_copy_record(*cmdBuffer,compositeImage,tag.texture,stamp)")
        ordered(composite,"!allyfg::gamescope_integration::composite_gpu_copy_selected()", "allyCompositeCopy=composite_gpu_copy_record(",
                "cmdBuffer->copyImage(compositeImage, pPipewireTexture)","g_device.submit(std::move(cmdBuffer))","composite_gpu_copy_submitted(")
        assert composite.count("g_device.submit(std::move(cmdBuffer))")==1
        method=section(rv,"#ifdef "+MACRO+"\nbool CVulkanCmdBuffer::AllyPreparedCompositeSource", "void CVulkanCmdBuffer::copyBufferToImage(")
        ordered(method,"state->second.dirty","state->second.needsExport","return has_ref(src)&&has_ref(exact_base)","copyImage(src,dst)",
                "prepareSrcImage(src.get())", "prepareDestImage(dst.get())", "insertBarrier()", "CmdCopyImage(", "markDirty(dst.get())", "m_textureRefs.emplace_back(std::move(src))", "m_textureRefs.emplace_back(std::move(dst))")
        # Actual stock copy/state/barrier methods; neutral types replace driver resources.
        copy_methods=method+section(rv,"void CVulkanCmdBuffer::prepareSrcImage(","CVulkanDevice g_device;")
        state_decl=section(rh,"struct TextureState\n", "class CVulkanCmdBuffer\n")
        cap_flags=macro_body(rv,"m_allyPrivateCompositeCopyTarget = false;\n\tif ( allyPrivateAllocationCap")
        cap_mem=macro_body(rv,"allocInfo.allocationSize > allyPrivateAllocationCap")
        cap_failed=macro_body(rv,"if ( allyPrivateAllocationCap )\n\t\t\t{")
        mock=work/"mock";shutil.copytree(src/"AllyFG",mock/"AllyFG")
        # The class still uses the real pinned per-commit viewport geometry;
        # the previous diagnostic selector itself is not needed by this fixture.
        (mock/"AllyFG/stock_downscale.hpp").write_text('''#pragma once
#include "viewport_sample_bounds.hpp"
namespace allyfg::gamescope_integration {
inline uint32_t downscale_target_app_id(){return 42;}
inline bool viewport_sample_requested(){return true;}
}
''')
        fixture=(HERE/"composite_gpu_copy_fixture.inc").read_text()
        for marker,part in {"// TEXTURE_STATE":state_decl,"// COPY_METHODS":copy_methods,
                            "// CAP_FLAGS":cap_flags,"// CAP_MEMORY":cap_mem,"// CAP_FAILURE":cap_failed}.items():
            assert fixture.count(marker)==1,marker;fixture=fixture.replace(marker,part)
        # Actual class header includes rendervulkan.hpp; provide the neutral
        # source-shaped declarations once, and exact original Rc declarations.
        (mock/"rendervulkan.hpp").write_text("#pragma once\n")
        cpp=mock/"fixture.cpp";cpp.write_text(fixture)
        command=["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers","-pedantic",
                 "-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),"-I",str(stock/"src"),"-I",str(mock/"AllyFG"),f"-D{MACRO}",str(cpp),"-o",str(mock/"fixture")]
        subprocess.run(command,check=True);subprocess.run([mock/"fixture"],check=True,timeout=12)
        print("Exact macro-off sources, selected plain-blit placement, actual stock copy/barrier/cap fragments and bounded private owner lifecycle mock PASS.")

if __name__=="__main__":run(Path(sys.argv[1]),Path(sys.argv[2]))
