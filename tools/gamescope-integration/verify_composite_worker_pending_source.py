"""Exact lease overlay and actual owner worker-pending lifecycle regression."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import verify_composite_gpu_copy_source as base
from verify_composite_gpu_copy_source import HERE,PINS,blob,section,macro_body

REDUCED="ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED"
LEASE="ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE"
PENDING="ALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING"
def run(sample,stock):
    with tempfile.TemporaryDirectory(prefix="ally-composite-reduced-source-") as temp:
        path=Path(temp);src=path/"src";src.mkdir()
        for name,pin in PINS.items():
            raw=(sample/"src"/name).read_bytes();assert blob(raw)==pin;(src/name).write_bytes(raw)
        shutil.copytree(sample/"src/AllyFG",src/"AllyFG")
        for patch in ("gamescope-composite-gpu-copy.patch","gamescope-composite-reduced.patch","gamescope-composite-gpu-pair-lease.patch","gamescope-composite-worker-pending.patch"):
            for extra in (["--check"],[]):
                subprocess.run(["git","apply",*extra,HERE/patch],cwd=path,check=True)
            if patch=="gamescope-composite-gpu-pair-lease.patch":
                pre={name:(src/name).read_bytes() for name in ("rendervulkan.cpp","AllyFG/composite_private_gpu_copy.hpp","AllyFG/composite_gpu_pair_lease.hpp")}
        for name,raw in pre.items():
            saved=base.MACRO;base.MACRO=PENDING
            try:assert base.macro_off((src/name).read_text()).encode()==raw,name
            finally:base.MACRO=saved
        for name in ("composite_reduced_compute.hpp","composite_reduced_pair.hpp"):
            assert (src/"AllyFG"/name).read_bytes()==(HERE/name).read_bytes()
        assert (src/"AllyFG/composite_private_gpu_copy.hpp").read_bytes()==(HERE/"composite_private_gpu_copy_lease.hpp").read_bytes()
        assert (src/"AllyFG/composite_gpu_pair_lease.hpp").read_bytes()==(HERE/"composite_gpu_pair_lease_worker_pending.hpp").read_bytes()
        # The actual stock owner is unchanged: both native slots remain
        # Leased while lease.idle() is false, and reclaim is the sole retire.
        assert (src/"AllyFG/composite_private_gpu_copy.hpp").read_bytes()==pre["AllyFG/composite_private_gpu_copy.hpp"]
        rv=(src/"rendervulkan.cpp").read_text();rh=(src/"rendervulkan.hpp").read_text()
        # Acquired-ready stamp shares CLOCK_MONOTONIC, not display PTS.
        commit=section((stock/"src/commit.cpp").read_text(),"void commit_t::Signal()","    // TODO")
        clock=section((sample/"src/steamcompmgr.cpp").read_text(),"uint64_t get_time_in_nanos()","void sleep_for_nanos(")
        assert "uint64_t now = get_time_in_nanos();" in commit and "present_time = now;" in commit
        assert "clock_gettime(CLOCK_MONOTONIC" in clock

        owner=(src/"AllyFG/composite_private_gpu_copy.hpp").read_text()
        compute=(src/"AllyFG/composite_reduced_compute.hpp").read_text()
        base.ordered(owner,"reduced_.init(code,bytes)","reduced_.can_record(i,*s.image)",
                     "cmd.AllyCopyPreparedComposite(composite,s.image,exact_base)","reduced_.record_after_copy(i,cmd,*s.image)")
        base.ordered(compute,"image.srgbView(),VK_IMAGE_LAYOUT_GENERAL","cmd.prepareSrcImage(&image);cmd.insertBarrier()",
                     "vk.CmdDispatch(cmd.rawBuffer()","VK_ACCESS_SHADER_WRITE_BIT","VK_ACCESS_HOST_READ_BIT")
        base.ordered(rv,".format = DRMFormatToVulkan(drmFormat, false)",".r = VK_COMPONENT_SWIZZLE_IDENTITY",
                     "nullptr, &m_srgbView")
        composite=section(rv,"std::optional<uint64_t> vulkan_composite(","void vulkan_wait(")
        base.ordered(composite,"cmdBuffer->dispatch(div_roundup(currentOutputWidth, pixelsPerGroup)",
                     "tag.texture,stamp,cs_allyfg_rife_input,sizeof(cs_allyfg_rife_input)",
                     "g_device.submit(std::move(cmdBuffer))","composite_gpu_copy_submitted")
        assert composite.count("g_device.submit(std::move(cmdBuffer))")==1
        assert "State::Leased" in owner and "lease_->stage(ai,bi,current,now" in owner
        assert "lease_->revoke();retire_pair_lease" in owner
        assert "AddDependency(" not in compute and "AddReleasePoint(" not in compute and "QueueSubmit" not in compute

        method=section(rv,"#ifdef "+base.MACRO+"\nbool CVulkanCmdBuffer::AllyPreparedCompositeSource","void CVulkanCmdBuffer::copyBufferToImage(")
        copy_methods=method+section(rv,"void CVulkanCmdBuffer::prepareSrcImage(","CVulkanDevice g_device;")
        state=section(rh,"struct TextureState\n","class CVulkanCmdBuffer\n")
        mock=path/"mock";shutil.copytree(src/"AllyFG",mock/"AllyFG")
        (mock/"AllyFG/stock_downscale.hpp").write_text('''#pragma once
#include "viewport_sample_bounds.hpp"
namespace allyfg::gamescope_integration {
inline uint32_t downscale_target_app_id(){return 42;}
inline bool viewport_sample_requested(){return true;}
}
''')
        # Actual GPU compute class tested separately on a real Vulkan driver.
        # This source-shaped test isolates owner revocation/slot/receipt transitions.
        (mock/"AllyFG/composite_reduced_compute.hpp").write_text('''#pragma once
#include "composite_reduced_pair.hpp"
#include <vector>
namespace allyfg::gamescope_integration {
inline bool fail_compute=false;
inline unsigned gpu_records=0;
inline std::array<std::vector<uint8_t>,2> gpu_data;
class CompositeReducedCompute{
public:
    bool init(const uint32_t*,size_t){if(fail_compute)return false;for(auto& x:gpu_data)x.resize(rife_capture_bytes);return true;}
    bool can_record(size_t i,const CVulkanTexture& t)const{return i<2&&t.AllyPrivateCompositeCopyTarget();}
    void record_after_copy(size_t i,CVulkanCmdBuffer&,CVulkanTexture&){++gpu_records;std::fill(gpu_data[i].begin(),gpu_data[i].end(),0);}
    std::span<const uint8_t> retired(size_t i)const{return gpu_data[i];}
};
}
''')
        # Test-only friend in a temporary actual owner header, never in the
        # shipped overlay. Neutral caller may inspect lease state/token only.
        actual_owner=mock/"AllyFG/composite_private_gpu_copy.hpp"
        code=actual_owner.read_text();needle="class CompositePrivateGpuCopy final {"
        assert code.count(needle)==1
        actual_owner.write_text(code.replace(needle,needle+"\n    friend struct CompositeLeaseTestPeer;"))
        fixture=(HERE/"composite_gpu_copy_fixture.inc").read_text()
        fixture=fixture[:fixture.index("int main(){")]+(HERE/"composite_worker_pending_owner_fixture.inc").read_text()
        for marker,part in {"// TEXTURE_STATE":state,"// COPY_METHODS":copy_methods,
            "// CAP_FLAGS":macro_body(rv,"m_allyPrivateCompositeCopyTarget = false;\n\tif ( allyPrivateAllocationCap"),
            "// CAP_MEMORY":macro_body(rv,"allocInfo.allocationSize > allyPrivateAllocationCap"),
            "// CAP_FAILURE":macro_body(rv,"if ( allyPrivateAllocationCap )\n\t\t\t{")}.items():
            assert fixture.count(marker)==1;fixture=fixture.replace(marker,part)
        (mock/"rendervulkan.hpp").write_text("#pragma once\n")
        cpp=mock/"fixture.cpp";cpp.write_text(fixture)
        assert blob((stock/"src/rc.h").read_bytes())=="5f80bb132e0c2fc4f68e32378569a81ab96620de"
        assert blob((stock/"src/Lilypad/Utils/Rc.h").read_bytes())=="e3d38858450163209ba5ff6a3f4c94f1e1438998"
        subprocess.run(["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror",
            "-Wno-missing-field-initializers","-pedantic","-I",os.getenv("ALLY_VULKAN_HEADERS","/usr/include"),
            "-I",str(stock/"src"),"-I",str(mock/"AllyFG"),"-D"+base.MACRO,"-D"+REDUCED,"-D"+LEASE,"-D"+PENDING,"-pthread",str(cpp),"-o",str(mock/"fixture")],check=True)
        subprocess.run([mock/"fixture"],timeout=12,check=True)
        print("PASS exact worker-pending overlay and prior bytes; actual native slots pinned after callback until terminal cleanup")
if __name__=="__main__":run(Path(sys.argv[1]),Path(sys.argv[2]))
