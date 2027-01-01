# Gamescope integration route (Gaming Mode)

**Stock Gamescope does not provide a public generated-frame insertion API
for an independent, ordinary client.** The current Ally-FG AF01 capture,
NPU transport, native RIFE/DualPyr composition and AF02/presentation
probes are useful building blocks, but presenting an ordinary window
cannot replace the game's base plane while preserving input, Steam
overlays, actual display timings and VRR.

This directory contains a source-pinned diagnostic, a tested bounded
worker handoff and real-commit admission/selection contract, and an
**opt-in diagnostic Stage 0–6 patch stack for Gamescope**. It observes
selected real-base metadata, stages authorized real-source pixels under
explicit diagnostic gates, and correlates exact nested feedback identities.
The full no-VR Arch build passed; real capture/runtime remains HOLD. It
does not run a model, insert a synthetic frame, enable generated
presentation, change VRR, or modify an installed Gamescope session. See
[the current integration roadmap](INTEGRATION.md).

## Reviewed upstream source and license

ValveSoftware/gamescope exact upstream revision:
[`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0).
Core source is BSD-2-Clause, with additional third-party notices in the
[upstream LICENSE](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/LICENSE).
The Gamescope-specific protocol XML files have their own MIT-like
copyright/permission terms and explicit private-use notices. Retain all
upstream notices on any derivative source or binaries. This directory does
not bundle the compositor or protocol XML; the patch contains minimal
upstream context and its notice is included in UPSTREAM-NOTICE.txt.

`probe.py --source-tree` checks the hashes of 31 reviewed source files,
then parses the actual private PipeWire and swapchain XML contracts.
This verifies exact reviewed inputs, **not an entire repository, a package
build, or the user's installed version**. A newer/distro-patched revision
must be re-reviewed rather than accepted by class or name alone.

### Why the stock interfaces do not solve insertion

| Reviewed upstream seam | What it actually does |
| --- | --- |
| [gamescope-pipewire.xml](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/protocol/gamescope-pipewire.xml), v1; [wlserver.cpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/wlserver.cpp#L1399-L1420) | Private advertisement of a PipeWire output stream node. The only request is destroy; the only event is stream_node. It has no generated-frame ingress. Regular Wayland clients must not bind it. |
| [pipewire.cpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/pipewire.cpp#L700-L723), [pipewire_gamescope.hpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/pipewire_gamescope.hpp) | PW_DIRECTION_OUTPUT, Video/Source; optional negotiated SPA_FORMAT_VIDEO_gamescope_focus_appid (0x70001), not a portable per-surface selection contract. |
| [steamcompmgr.cpp:paint_pipewire](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L3084-L3330) | Nonzero AppID picks focus/override and rejects unrelated selected AppID; Steam and external overlays excluded. Game subsurfaces, override, underlays and decorations may remain. AppID is not per-surface identity. Screenshot-style color management; allowVRR=false for this capture FrameInfo; duplicate commits skipped; screenshot GPU sequence waited before buffer push. |
| [pipewire.cpp:copy_buffer](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/pipewire.cpp#L188-L216) | Buffer header sets pts=-1; seq is a capture counter. Not an original game present timestamp or frame-lifetime proof. |
| [gamescope-swapchain.xml](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/protocol/gamescope-swapchain.xml), private factory v2 | Client's own surface/swapchain route, presentation timing and X11 window-content override for Gamescope WSI. Not a generic safe way to inject second frames into another client. Do not bind or override another application's window. |
| [gamescope-control.xml](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/protocol/gamescope-control.xml), [gamescope-reshade.xml](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/protocol/gamescope-reshade.xml) | Private display control/VRR capability flags, screenshots and effect settings; neither provides a two-real-frame/NPU worker/extra-presentation contract. Do not use the private execute interface. |

The reviewed source calls paint_pipewire from its vblank loop, not an
independent per-game acquire event. Capturing a monitor containing a
presented Ally-FG window risks feedback. The existing diagnostic launcher
correctly rejects capture combined with presentation. A nested test
window is only a display smoke; launching the game and output window as
peers is not a solution to focus/input or recursion.

## Offline inventory probe

If the user chooses to collect read-only registry listings in the
specific intended session, the normal installed `wayland-info` and
`pw-dump` utilities can save text and JSON separately. They do not prove
that a particular Gamescope node is permission-authorized for capture.
The listings can contain unrelated app/device metadata; keep them local.
The probe accepts these saved files only; it performs no live Wayland or
PipeWire connection, no private protocol bind, no capture, and no display
or DRM changes.

```sh
python3 tools/gamescope-integration/probe.py --source-tree /path/to/reviewed/gamescope
python3 tools/gamescope-integration/probe.py --wayland-info /path/to/globals.txt \
    --pw-dump /path/to/pipewire.json
```

An optional `--node-id` accepts an explicit operator-supplied ID from
trusted compositor-side observations and only corroborates that it is
a Video/Source in this snapshot. Neither names nor the ID are
authentication. The candidate listing never auto-selects a name match.
Registry advertisement also does not prove actual VRR, DMA-BUF
interoperability, owner authorization or an installed patch. The probe
always reports full_integration_ready=false.

## Stage-0 opt-in patch, not a live implementation

`gamescope-stage0-observer.patch` applies to the exact reviewed source.
It adds an explicit `ALLYFG_OBSERVE_APPID` environment gate, checks
the actual selected acquired/done ordinary SDR BGRA8 main-surface base
commit in `handle_done_commit`, and hands only numeric metadata
(AppID, window sequence, commit ID, dimensions and monotonic latch time)
to a background latest-only worker. It excludes Steam, external/Steam
overlays, non-current focus, fades, paused base, abandoned and override
content; the strict main-surface restriction will exclude some normal
Proton WSI cases until their identities are properly handled. Only
geometry up to 1920×1080 is considered. It makes no pipeline/state
changes when disabled. It creates a worker lazily on the first
explicitly selected observation, which is not a realtime benchmark.

Check application in an isolated source tree:

```sh
git -C /path/to/reviewed/gamescope apply --check \
    "$PWD/tools/gamescope-integration/gamescope-stage0-observer.patch"
```

The patch contains the exact tested headers; applying it is a separate
development step, not an automatic package replacement. The intended
future test is a separately built **nested** Gamescope from the
reviewed source, launched by the owner with a test application's AppID
in ALLYFG_OBSERVE_APPID. Observe only metadata on stderr; no installed
Gaming Mode compositor modifications, private protocol calls or
running game capture are necessary for the stage-0 source check.

The patch was checked against the exact upstream source. The headers
were independently compiled and tested with C++20 and the pinned Meson -fno-exceptions / -ffast-math flags. Worker start uses checked pthread_create, with a failure-injection test; the compositor-wide exception behavior is unchanged. **A live compositor run has not been performed.** The
source-only fixtures are separate from the full compile gate below.
See [INTEGRATION.md](INTEGRATION.md) for the next exact source seams,
GPU lifetime and actual VRR/presentation requirements.

## Stage-1 experimental stock-command snapshot

See [STOCK-SNAPSHOT.md](STOCK-SNAPSHOT.md). The incremental source patch
records a bounded diagnostic GPU readback in the existing ordinary real
base composition command, not a second client-buffer read/submission.
It is separately default-off. Source checks cover the pinned source,
the actual Vulkan declarations and API-shaped mocked objects. A full
stock stage 0+1 no-VR compile passed; real readback, NPU inference and
presentation remain unqualified.

## Stage-2 experimental nested feedback identity

See [WAYLAND-IDENTITY.md](WAYLAND-IDENTITY.md). This incremental patch
correlates a narrow ordinary nested Wayland direct-base presentation
with the exact stock feedback proxy and raw host clock ID. It tracks
stock proxy ownership through plane teardown and uses a separate default-off
metadata gate. It does not insert generated frames or change scheduling.
Source/strict fixture and private socketpair tests are distinct from the
successful full Stage 0–2 combined no-VR build and from a real nested
session; neither runtime nor physical NPU is qualified.

## Stage-3 explicit raw-import capability evidence

See [RAW-SAMPLE-CAPABILITY.md](RAW-SAMPLE-CAPABILITY.md). This separate
default-off diagnostic records only exact raw-view and explicit DRM
modifier capability evidence for eligible successfully imported images.
It checks the actual driver query and matching format/modifier feature
entry, rejects implicit/fallback tiling, and does not change standard
import success or failure. It records no pixels and executes no shader,
worker or presentation. The full Stage 0–3 no-VR compile passed; real-driver source lifetime
qualification remains distinct from those build and source fixture results.

## Stage-4 same-stock-command GPU downscale diagnostic

See [STOCK-DOWNSCALE.md](STOCK-DOWNSCALE.md). This separate default-off,
selected-AppID diagnostic requires Stage 3's exact format evidence, and
uses the original four-tap compute resize in the existing stock command
with private fixed buffers and descriptor slots. It does not replace
presentation or hand pixels to a model. Its strict source/API mock is
separate from the [passed combined full Stage 0–6 compile](COMPILE-CI.md)
and still-unqualified real nested driver/import/ownership validation.

## Standalone generated output ownership policy

[GENERATED-OUTPUT-RETIREMENT.md](GENERATED-OUTPUT-RETIREMENT.md) describes
an independent two-resource private-owner retirement helper. Exact GPU
retirement and actual host buffer release are separate prerequisites;
uncertain ownership is quarantined. Actual pinned reference-count and
private socketpair Wayland release fixtures exercise the contract. The
helper is not part of any compositor patch and does not allocate actual
GPU outputs, schedule frames, enable a backend or execute an NPU model.

## Actual compositor compile gate

[Compile-only CI](COMPILE-CI.md) uses a separate public hosted Arch
container workflow for the genuine pinned no-VR Gamescope source build.
It is not a substitute for the nested explicit-sync fixture or hardware
qualification; the workflow definition alone does not establish a pass.

## Repeat local tests

```sh
# Tests of synthetic saved inventory; add source env to check actual pinned source.
GAMESCOPE_SOURCE_DIR=/path/to/reviewed/gamescope \
    ALLY_VULKAN_HEADERS=/usr/include \
    python3 -m unittest discover -s tools/gamescope-integration -v

for name in pair_gate latest_worker observer snapshot_slots; do
    g++ -std=c++20 -fno-exceptions -ffast-math -pthread -Wall -Wextra -Werror -pedantic \
        "tools/gamescope-integration/test_${name}.cpp" -o "/tmp/allyfg-${name}-test"
    "/tmp/allyfg-${name}-test"
done
```

The C++ tests use no model, device, capture or compositor. A skipped
source/patch test is not a pinned-source qualification.
