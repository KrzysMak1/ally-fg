"""Exact backend/Timeline/commit fragment lifecycle test. No DRM access, GPU, source reader or present."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
MACRO="ALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION"
# Exact existing independent Stage9 + exact-commit-origin profile.
CHANGED={
    "backend.h":"ac3529ebb38cb6ba0a887b84b3c00ac2b1623000",
    "backend.cpp":"c7d0b4dc72e34e5605c41d1c7f2b1bd2a38ffc69",
    "steamcompmgr.cpp":"b0bf76e54570f1fc9a620d41a460ab03559dc4d7",
    "AllyFG/exact_commit_origin.hpp":"b5fde0be7cba61ecd201d7b6f8178c70e9503fc4",
    "AllyFG/early_source_owner.hpp":"85362a1613f12c6faf186b612897585fad2a7048",
}
CONTEXT={
    "commit.h":"db7db2bcc55e53e77c37059ddaf375100fbdce29",
    "commit.cpp":"c0e7de8ac5e57846ccfef778234b07cbff4521cb",
    "rendervulkan.hpp":"042cbcbc9be0cf1808305733f687a31080e285b0",
    "rendervulkan.cpp":"8020fd1f01297dec39d89c2ab7dc0f5a50abfc3c",
    "wlserver.cpp":"8bc0b6ca28c1e9aed079f05486b0790e094cbb21",
    "wlserver.hpp":"d8c07a3ed5fb2ca3e754ebe05ea8f26d8ab50981",
    "Backends/DRMBackend.cpp":"e88a4aa08c5afdbe4495a5623ac9956235df4796",
    "Backends/WaylandBackend.cpp":"02d475f2989cec0c47164aa0c6a3edf8c5ec27ad",
}
UPSTREAM={
    "Timeline.h":"371e7dfd88fd665ed574b6ba47b2331640a53d91",
    "Timeline.cpp":"be39ca4663bb6647b86aa3d6165c67b709d320c0",
    "BufferMemo.h":"a7ae39b1d75a509c4bee59897de64b03b6dc6ccf",
    "rc.h":"5f80bb132e0c2fc4f68e32378569a81ab96620de",
    "Lilypad/Utils/Rc.h":"e3d38858450163209ba5ff6a3f4c94f1e1438998",
    "Lilypad/Utils/NonCopyable.h":"c1cdc336a5198f300f3ca23847e97c26f7ec786b",
    "Lilypad/Core/Types.h":"550840b118260ce27ad80f8f5e45bb93010fb822",
    "Utils/NonCopyable.h":"8895efed5170702f8c0fd319c24f29e691d7b0f4",
    "WaylandServer/LinuxDrmSyncobj.h":"1a9b9ccde8e2a6fb7ad9ed51b57729622fcd1116",
    "Backends/OpenVRBackend.cpp":"496ada982a9181ac5d4e4bde4381444fb7d94ca1",
}

def pinned(root,path,digest):
    raw=(root/path).read_bytes()
    assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()==digest,path
    return raw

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
    for needle in needles:pos=text.index(needle,pos)+len(needle)

def run(base,upstream):
    with tempfile.TemporaryDirectory(prefix="ally-release-binding-") as temp:
        work=Path(temp);src=work/"src";src.mkdir()
        original={path:pinned(base,path,pin) for path,pin in CHANGED.items()}
        context={path:pinned(base,path,pin).decode() for path,pin in CONTEXT.items()}
        stock={path:pinned(upstream,path,pin).decode() for path,pin in UPSTREAM.items()}
        shutil.copytree(base/"AllyFG",src/"AllyFG")
        for path,raw in original.items(): (src/path).write_bytes(raw)
        subprocess.run(["git","apply","--check",HERE/"gamescope-release-binding-observation.patch"],cwd=work,check=True)
        subprocess.run(["git","apply",HERE/"gamescope-release-binding-observation.patch"],cwd=work,check=True)
        for path,raw in original.items():assert macro_off((src/path).read_text()).encode()==raw,path
        assert (src/"AllyFG/release_binding_observation.hpp").read_bytes()==(HERE/"release_binding_observation.hpp").read_bytes()
        steam=(src/"steamcompmgr.cpp").read_text();backend_h=(src/"backend.h").read_text();backend_cpp=(src/"backend.cpp").read_text()
        # Actual source ownership facts. The duplicate branch invalidates prior
        # texture provenance before returning; raw client lock belongs to commit.
        update=section(steam,"void update_wayland_res(","void check_new_xwayland_res(")
        ordered(update,"texture->allyFgSourceCommit=0","if (existing_commit->buf == buf)","got the same buffer committed twice",
            "return;","newCommit = import_commit(","newCommit->pAcquirePoint = reslistentry.pAcquirePoint",
            "bMerged ? nullptr : newCommit->vulkanTex->GetBackendFb()","AllySetReleasePointObserved( reslistentry.pReleasePoint )",
            "newCommit->allyFgReleasePoint = reslistentry.pReleasePoint","newCommit->vulkanTex->allyFgSourceCommit = newCommit->commitID",
            "newCommit->allyOrigin.bind( *newCommit.get(), reslistentry, pBackendFb, binding )")
        imp=section(steam,"import_commit (","static int32_t\nwindow_last_done_commit_index")
        ordered(imp,"commit->buf = buf","s_BufferMemos.LookupVulkanTexture( buf )","commit->vulkanTex = pTexture","return commit;")
        ordered(context["wlserver.cpp"],"ExtractAcquireTimelinePoint()","ExtractReleaseTimelinePoint()", "wlr_buffer_lock( tex->buf )")
        ordered(stock["WaylandServer/LinuxDrmSyncobj.h"],"if ( !m_pReleaseTimeline )","m_pLastReleasePoint.lock()",
                "std::make_shared<CReleaseTimelinePoint>","m_pLastReleasePoint = pReleasePoint")
        assert "PrivateRc<CVulkanTexture> m_pVulkanTexture" in stock["BufferMemo.h"]
        ordered(context["rendervulkan.cpp"],"void CVulkanCmdBuffer::AddReleasePoint(","m_releasePoints.emplace_back(","void CVulkanCmdBuffer::reset()","m_textureRefs.clear()","m_releasePoints.clear()")
        ordered(context["rendervulkan.cpp"],"vk.QueueSubmit( cmdBuffer->queue()", "void CVulkanDevice::garbageCollect( void )",
                "GetSemaphoreCounterValue(device(), m_scratchTimelineSemaphore", "resetCmdBuffers(currentSeqNo)")
        ordered(context["rendervulkan.cpp"],"void CVulkanCmdBuffer::prepareSrcImage(", "needsImport = image->externalImage()",
                "needsExport = image->externalImage()", "bool isExport = flush && state.needsExport",
                "state.needsImport ? externalQueue", "dstQueueFamilyIndex = isExport ? externalQueue")
        for backend_text in (context["Backends/DRMBackend.cpp"],context["Backends/WaylandBackend.cpp"],stock["Backends/OpenVRBackend.cpp"]):
            assert "public CBaseBackendFb" in backend_text
            # No backend-specific replacement of these observed mutations.
            assert "SetReleasePoint(" not in backend_text and "SetBuffer(" not in backend_text
        ordered(backend_cpp,"PrivateRc<CBaseBackendFb> pThis = this", "Mutation mutation(m_allyReleaseEpoch)",
                "RcObjectOverridable::Release()", "m_pReleasePoint = nullptr")
        ordered(stock["Timeline.cpp"],"CTimelinePoint<Type>::~CTimelinePoint()","ShouldSignalOnDestruction()","drmSyncobjTimelineSignal(")
        # Actual pinned headers and extracted method bodies. Device calls,
        # Wayland callbacks and raw buffer counts are neutral stand-ins only.
        backend_decl=section(backend_h,"    class IBackendFb :", "    class IBackend\n")
        backend_methods=section(backend_cpp,"    CBaseBackendFb::CBaseBackendFb()", "    /////////////////////////\n    // CBaseBackendConnector")
        timeline_methods=section(stock["Timeline.cpp"],"    template <TimelinePointType Type>\n    CTimelinePoint<Type>::CTimelinePoint(","    template <TimelinePointType Type>\n    bool CTimelinePoint<Type>::Wait(")
        texture_methods=section(context["rendervulkan.cpp"],"uint32_t CVulkanTexture::AddRef()", "bool CVulkanTexture::IsInUse()")
        commit_dtor=section(context["commit.cpp"],"commit_t::~commit_t()", "GamescopeAppTextureColorspace commit_t::colorspace()")
        handoff=section(steam,"\tif ( gamescope::IBackendFb *pBackendFb = bMerged ? nullptr : newCommit->vulkanTex->GetBackendFb() )", "\n\tif ( eventFd != gamescope::CAcquireTimelinePoint::k_InvalidEvent )")
        header=context["rendervulkan.hpp"]
        base_tag=section(header,"struct AllyFgBase {","} allyFgBase;")+"} allyFgBase;"
        origin_member=section(context["commit.h"],"allyfg::gamescope_integration::ExactCommitOrigin<",";\n")+";"
        cpp=(HERE/"release_binding_fixture.inc").read_text()
        for marker,part in {"// BACKEND_DECL":backend_decl,"// BACKEND_METHODS":backend_methods,"// TIMELINE_METHODS":timeline_methods,
            "// TEXTURE_METHODS":texture_methods,"// COMMIT_DTOR":commit_dtor,"// STOCK_HANDOFF":handoff,
            "// BASE_TAG":base_tag,"// ORIGIN_MEMBER":origin_member}.items():
            assert cpp.count(marker)==1,marker;cpp=cpp.replace(marker,part)
        (work/"test.cpp").write_text(cpp)
        for enabled in (False,True):
            cmd=["g++","-std=c++23","-ffast-math","-fno-exceptions","-Wall","-Wextra","-Werror","-pedantic","-pthread",
                 "-DALLYFG_EXACT_COMMIT_ORIGIN","-I",str(src/"AllyFG"),"-I",str(upstream)]
            if enabled:cmd.append(f"-D{MACRO}")
            binary=work/("on" if enabled else "off")
            subprocess.run(cmd+[str(work/"test.cpp"),"-o",str(binary)],check=True)
            subprocess.run([binary],check=True,timeout=12)
        print("Pinned exact source audit, macro-off byte identity and actual lifetime fragments neutral tests PASS; no release lease.")

if __name__=="__main__":
    base=Path(sys.argv[1])/"src"
    run(base,Path(sys.argv[2])/"src" if len(sys.argv)==3 else base)
