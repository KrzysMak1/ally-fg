"""Exact Stage9 + metadata + sample source audit, not a stock mutation/build."""
import hashlib
from pathlib import Path
import sys

ROOT=Path(sys.argv[1])
PINS={
    "steamcompmgr.cpp":"b96be98a069895088504a9c62e60399a0bd507a9",
    "wlserver.cpp":"28854c7ce5ec65ac2a3c96cc0d723a7d1376c5f8",
    "wlserver.hpp":"31a1e92956f599d230bc727a95c5d33211107e5f",
    "commit.cpp":"50129468e11c7400bde129b0594fb0f4af6d3c40",
    "commit.h":"f9020169a906f9bc6a205fabbff9e2ec56837d1b",
    "rendervulkan.cpp":"f501669e12b9186edd45914892bccb68ed75df70",
    "AllyFG/stock_downscale.hpp":"023b39c06d3757ddadbeae75ab677243e36ac3a4",
}
source={}
for path,pin in PINS.items():
    raw=(ROOT/"src"/path).read_bytes()
    actual=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if actual!=pin:raise ValueError(f"{path}: unexpected source")
    source[path]=raw.decode()

def ordered(text,*needles):
    pos=0
    for needle in needles:
        at=text.index(needle,pos)
        pos=at+len(needle)

wl=source["wlserver.cpp"]
prepare=wl[wl.index("ResListEntry_t PrepareCommit("):wl.index("void xwayland_surface_commit(")]
ordered(prepare,"ExtractAcquireTimelinePoint()","ExtractReleaseTimelinePoint()",
        "std::move( pAcquirePoint )","std::move( pReleasePoint )",
        "snapshot_viewport( surf->current, buf->width, buf->height","wlr_surface_get_buffer_source_box")
ordered(wl[wl.index("void xwayland_surface_commit("):],
        "wlr_buffer_lock( tex->buf )","PrepareCommit( wlr_surface, buf )")

steam=source["steamcompmgr.cpp"]
update=steam[steam.index("void update_wayland_res("):steam.index("void check_new_xwayland_res(")]
ordered(update,
        "texture->allyFgSourceCommit=0",
        "for ( const auto& existing_commit : w->commit_queue )",
        "if (existing_commit->buf == buf)",
        "if ( already_exists && !reslistentry.feedback && reslistentry.presentation_feedbacks.empty() && !reslistentry.present_timing.serial )",
        "wlserver_emit( [buf] { wlr_buffer_unlock( buf ); } );",
        "w->receivedDoneCommit = true;",
        "return;",
        "gamescope::Rc<commit_t> newCommit = import_commit(",
        "reslistentry.allyFgViewport",
        "newCommit->pAcquirePoint = reslistentry.pAcquirePoint",
        "pBackendFb->SetReleasePoint( reslistentry.pReleasePoint )",
        "newCommit->allyFgReleasePoint = reslistentry.pReleasePoint",
        "newCommit->vulkanTex->allyFgSourceCommit = newCommit->commitID",
        "newCommit->SetFence(",
        "w->commit_queue.push_back( std::move(newCommit) )")
imp=steam[steam.index("import_commit ("):steam.index("static int32_t\nwindow_last_done_commit_index")]
ordered(imp,"new commit_t( viewport )","commit->buf = buf;",
        "s_BufferMemos.LookupVulkanTexture( buf )","commit->vulkanTex = pTexture;",
        "return commit;","s_BufferMemos.MemoizeBuffer")
ordered(steam,"pFocus->HeldCommits[ HELD_COMMIT_BASE ] = (*selected);","hasRepaint = true;",
        "w->commit_queue.erase( w->commit_queue.begin(), selected );")
ordered(steam[steam.index("frameInfo->allyFgBase = { allyTarget"):],
        "lastCommit->commitID","lastCommit->vulkanTex.get()","lastCommit->pAcquirePoint",
        "lastCommit->allyFgReleasePoint","lastCommit->allyFgViewport")
ordered(source["commit.cpp"],"commitID = ++maxCommmitID","commit_t::~commit_t()",
        "CloseFenceInternal();","vulkanTex = nullptr;",
        "wlserver_present_timing_discard","wlserver_presentation_feedback_discard","wlr_buffer_unlock")
assert "const allyfg::gamescope_integration::ViewportCommitMetadata allyFgViewport;" in source["commit.h"]
assert "ViewportCommitMetadata allyFgViewport{};" in source["wlserver.hpp"]
assert "src->allyFgSourceCommit==tag.commit_id" in source["AllyFG/stock_downscale.hpp"]
print("Exact sampled-profile duplicate discard/import/feedback/lease/held-commit source audit PASS; no stock change.")
