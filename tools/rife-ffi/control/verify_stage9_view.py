"""Compile the exact Stage9 view against the neutral bridge; no stock execution."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
integration = here.parent.parent / "gamescope-integration"
sys.path.insert(0, str(integration))
from test_stock_snapshot_api import RENDER, TIMELINE, HEADERS, HAS_COMPILER

if not HAS_COMPILER:
    raise SystemExit("Vulkan headers and GCC are required for exact API-shaped compile")
with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    ally = root / "AllyFG"
    ally.mkdir()
    for name in ("rife_full_diagnostic.hpp", "stock_rife_full_source.hpp", "rife_stage4_adapter.hpp",
                 "raw_image_capability.hpp", "raw_sdr_admission.hpp", "snapshot_slots.hpp",
                 "pair_gate.hpp", "rife_reduced_pair.hpp", "rife_capture_profile.hpp", "latest_worker.hpp"):
        shutil.copyfile(integration / name, ally / name)
    # Exact same Vulkan API-shaped declarations as Stage9's separately
    # tested native copy fixture; no real GPU or compositor symbols linked.
    render = RENDER.replace('#include "Timeline.h"',
        '#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"\n#include "AllyFG/raw_sdr_admission.hpp"')
    render = render.replace("VkImage vkImage(); void* GetBackendFb();", """VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
    render = render.replace("enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};", "enum GamescopeAppTextureColorspace { GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR=0, GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB, GAMESCOPE_APP_TEXTURE_COLORSPACE_SCRGB, GAMESCOPE_APP_TEXTURE_COLORSPACE_HDR10_PQ, GAMESCOPE_APP_TEXTURE_COLORSPACE_PASSTHRU };")
    render = render.replace("std::weak_ptr<gamescope::CReleaseTimelinePoint> release;",
        "std::weak_ptr<gamescope::CReleaseTimelinePoint> release;\n        allyfg::gamescope_integration::RawSdrEvidence color{};")
    render = render.replace("int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;",
        "GamescopeAppTextureColorspace colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;\n        std::shared_ptr<void> hdr_metadata_blob;")
    (root / "rendervulkan.hpp").write_text(render)
    (root / "Timeline.h").write_text(TIMELINE)
    # Preserve the mapper's real relative include paths while compiling the
    # same exact Stage9 declarations only once (one shared header identity).
    control = root / "tools/rife-ffi/control"
    control.mkdir(parents=True)
    (root / "tools/gamescope-integration").symlink_to(ally, target_is_directory=True)
    shutil.copytree(here.parent / "include", control.parent / "include")
    for name in ("neutral_control.hpp", "diagnostic_authority.hpp", "diagnostic_lifecycle.hpp"):
        shutil.copyfile(here / name, control / name)
    main = root / "exact.cpp"
    main.write_text("""
#define ALLYFG_EXPLICIT_NEUTRAL_CONTROL_TEST 1
#include "diagnostic_lifecycle.hpp"
#include "AllyFG/rife_full_diagnostic.hpp"
// Instantiate the actual offer template on the actual Stage9 view.
allyfg::rife_neutral_control::OfferStatus exact_stage9_offer(
    allyfg::rife_neutral_control::NeutralControlBridge& bridge,
    const allyfg::gamescope_integration::RifeFullDiagnosticView& view,
    const ally_rife_pair_v1& key) noexcept {
    return bridge.offer(view,key);
}
// Exact mapper/bridge shape; no runtime path or authority minted here.
allyfg::rife_neutral_control::OfferStatus exact_stage9_map_offer(
    allyfg::rife_neutral_control::DiagnosticAuthority& authority,
    allyfg::rife_neutral_control::NeutralControlBridge& bridge,
    const allyfg::gamescope_integration::RifeFullDiagnosticView& view,
    uint64_t diagnostic_expiry) noexcept {
    auto key=authority.map(view.reduced,diagnostic_expiry);
    return key?bridge.offer(view,*key):allyfg::rife_neutral_control::OfferStatus::Stale;
}
// Actual Stage9 worker callback-shaped lifecycle offer, no actual owner.
allyfg::rife_neutral_control::OfferStatus exact_stage9_lifecycle_offer(
    allyfg::rife_neutral_control::DiagnosticLifecycle& lifecycle,
    const allyfg::gamescope_integration::RifeFullDiagnosticView& view,
    uint64_t diagnostic_expiry) noexcept {
    return lifecycle.offer(view,diagnostic_expiry);
}
""")
    subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math",
                    "-Wall", "-Wextra", "-Werror", "-pedantic", "-I", HEADERS,
                    "-I", str(control), "-c", str(main), "-o", str(root / "exact.o")], check=True)
print("Exact Stage9 RifeFullDiagnosticView mapper/bridge/lifecycle compatibility: PASS (compile only)")
