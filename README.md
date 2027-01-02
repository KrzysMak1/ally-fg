<h1 align="center"><img src="assets/icon.png" width="48" align="absmiddle" alt=""> &nbsp;Ally FrameGen</h1>

<p align="center">
  <strong>More FPS. Same power budget.</strong><br>
  NPU-powered frame generation for AMD XDNA 2 handhelds.<br>
  Windows upstream · Native Linux / CachyOS port in development.
</p>

<p align="center">
  <a href="assets/menu-fh6.png"><img src="assets/ally-x.png" width="620" alt="ROG Xbox Ally X running Forza Horizon 6 with the Ally FrameGen overlay. View the menu up close."></a>
</p>

<p align="center">
  <a href="#linux--cachyos-port"><strong>Linux roadmap</strong></a> &nbsp;·&nbsp;
  <a href="#install"><strong>Windows install</strong></a> &nbsp;·&nbsp;
  <a href="#uninstall">Uninstall</a> &nbsp;·&nbsp;
  <a href="#controls">Controls</a> &nbsp;·&nbsp;
  <a href="#which-mode-should-i-use">Modes</a> &nbsp;·&nbsp;
  <a href="#performance-at-13-w">Benchmarks</a> &nbsp;·&nbsp;
  <a href="#common-questions">FAQ</a>
</p>

## Linux / CachyOS port

> **Development status: native Linux components and nine successful Gamescope compile profiles; real game frame generation remains HOLD.** There is no usable Linux frame-generation release yet. Actual XDNA inference, target-driver capture/import, private game authentication and ordered presentation are not qualified. The Windows instructions and performance figures below refer to the upstream Windows implementation, not to measured Linux performance.

This fork targets native frame generation on [CachyOS Handheld Edition](https://wiki.cachyos.org/installation/installation_handheld/) for the **ROG Xbox Ally X** (Ryzen AI Z2 Extreme, rated up to 50 NPU TOPS). The earlier ROG Ally / Ally X with Ryzen Z1 Extreme is a different platform and is not an NPU target for this port.

The goal is to preserve the original design: run motion estimation on the AMD XDNA 2 NPU, generate intermediate frames on the GPU, and keep the game and its files untouched. **Actual NPU inference is a release requirement.** CPU reference implementations and software Vulkan are developer verification tools only; there is no production CPU/GPU motion-estimation fallback. A native Linux implementation is planned rather than assuming Wine or Proton can provide the Windows ML NPU execution provider.

### Roadmap

| Product milestone | Current evidence and remaining work |
|---|---|
| 1. Platform foundation | Native Linux Rust CLI, timing and bounded stream tests; Windows build preserved. Diagnostic tools, not a Linux GUI or installer. |
| 2. NPU feasibility | Strict VitisAI admission; portable RIFE artifact verified by metadata, original DualPyr Linux model unresolved; same-session compiler/options/counter and optional reference diagnostics. Actual attributable XDNA execution on CachyOS is still required. |
| 3. Capture and GPU processing | Native Vulkan software-driver parity and nine independent pinned Gamescope compile profiles. Direct RIFE FP32 preprocessing verified on software Vulkan; real game capture and target-device DMA-BUF interoperability remain open. |
| 4. First 2X pipeline | Integrated neutral cross-language seven-pipe transport, two-group ownership and bounded serial diagnostics tested; production capture, real XDNA, output lifetime and actual A → midpoint → B display ordering remain unqualified. |
| 5. Handheld integration | A Decky Quick Access panel and per-AppID preferences exist; strict neutral ownership/AXO1 tests pass, but private stock Xwayland authentication, real Steam integration, VRR and cadence remain HOLD. |
| 6. Packaging and validation | A private developer bundle exists. Qualify real handheld quality, latency, frame times and power, then deliver a simple CachyOS installer/uninstaller; no installable Linux release today. |

These are product milestones, distinct from the numbered diagnostic patches in the Gamescope integration below.

### Linux developer preview

The repository now includes a native Linux CLI and early validation tools. These are development components, **not an installable frame-generation application**.

| Component | Current verified scope |
|---|---|
| Rust foundation | Native CLI, bounded AF01 stream consumer, integer 2X/3X/4X timing predictions, shared upstream motion/scene-cut/idle scoring, and CPU-reference input analysis; synthetic fixtures tested. |
| AMD XDNA | [Read-only inventory](tools/npu-preflight/USAGE.md) for PCI, driver, access, runtime files and optional local model fingerprints; [Local ONNX context inspector](tools/npu-preflight/inspect_context.py); no verified inference. |
| Vulkan | [Offline shader build](tools/vulkan-shaders/README.md): all five upstream HLSL entry points compile and validate as Vulkan 1.1 SPIR-V. [Headless smoke](tools/vulkan-smoke/README.md) executes copy, downscale, interpolation and extrapolation with controlled synthetic flow and logits on software Vulkan; 4,030,464 reference pixels match exactly across 11 cases. A reusable [native Rust Vulkan copy pass](tools/vulkan-native/README.md) also matches 1,179,648 pixels across repeated software submissions. Physical GPU still untested. |
| Capture | [Portal/PipeWire probe and bounded AF01 RGBA stream](tools/linux-capture/README.md), tested with synthetic frames and mocked consent/cleanup; real Wayland/Gamescope capture is not verified. |
| Presentation | [Native XDG-shell and presentation-feedback probe](tools/linux-present/README.md), tested against a synthetic protocol peer; no real compositor or Gamescope integration verified. |

With Rust and Python 3 installed, from the repository root:

```sh
cargo test --locked
cargo run --locked -- status
cargo run --locked -- pace 3 100 160
python3 tools/npu-preflight/preflight.py
python3 tools/linux-capture/probe.py fixture
python3 tools/linux-capture/frame_stream.py fixture --count 3 | cargo run --locked -- inspect-stream --count 3 --multiplier 3
```

The NPU inventory exits nonzero when evidence is missing. Fixture mode does not request desktop access. See the linked component guides for additional dependencies, shader compilation, and optional explicitly authorized live capture.

### Native 2X diagnostic controller

The first [native DualPyr controller](tools/dualpyr-native-pipeline/README.md) connects authorized AF01 RGBA frames, Vulkan downscale, a strictly admitted local VitisAI worker and native GPU interpolation. The optional [AF02 Wayland receiver](tools/linux-present/RECEIVER.md) displays fixed-size frames in an ordinary diagnostic window. A [launcher](tools/ally-linux-launcher/README.md) checks XDNA access, runtime/model inventory, shader digests and strict VitisAI session admission **before starting capture**. Fixture mode is the default; explicit portal capture is metadata-only to avoid recursive screen capture.

The integrated controller has passed actual software-Vulkan tests with a **test-only mock model worker**. A real production invocation correctly refuses inference when VitisAI is absent. This is diagnostic plumbing, not verified real NPU frame generation or an installable Gamescope feature. No frame generation is enabled as a CPU/GPU inference substitute.

### Gamescope compositor diagnostics (Stages 0–9)

The [pinned Gamescope integration](tools/gamescope-integration/INTEGRATION.md) targets the real selected game base rather than a screenshot of the output. The numbered patches are **diagnostics, not frame generation**:

| Stage | Implemented diagnostic scope |
|---|---|
| 0–1 | Exact selected real-base commit observation and bounded, same-stock-command capture staging. |
| 2–3 | Exact nested Wayland feedback proxy/clock identity and actual imported image format/modifier evidence; reject ambiguous ownership. |
| 4 | Optional same-stock-command four-tap GPU downscale for the original DualPyr input contract. No model handoff in the patch. |
| 5–6 | Correct raw SDR admission using source color metadata; correlate the exact accepted capture/stock submission and composite image with the actual nested feedback object. No generated presentation. |
| 7 | Optional same-stock-command aligned-corner RIFE FP32 RGB input diagnostic, distinct from DualPyr, with private bounded slots and no model handoff or generated presentation. |
| 8 | Optional owned reduced-pair diagnostic with exact observed identity, focus-transition revocation, completion/reset and stale-pair refusal. |
| 9 | Optional same-command full native BGRA copy plus matching reduced FP32 A/B owned banks before WorkerDone. Private checksum only; no model/FFI handoff or frame presentation. |

The combined pinned Stage 0–9 no-VR Gamescope source **passed the actual Arch build and link (718/718 steps)** at `3b3fc1e174478beb06abf558cc15f7acf3e5ef3e` in [CI run 53208312578, job 164771067928](https://github.com/KrzysMak1/ally-fg/actions/runs/53208312578/job/164771067928). ELF and generated shader-header fingerprints are recorded in [compile evidence](tools/gamescope-integration/COMPILE-CI.md). Independent Stage 9 pinned-source checks passed 47/47; actual software Vulkan RIFE shader tests passed 6/6 for the identical embedded shader. These are separate from physical compositor and protocol runtime evidence. A compiled executable does not prove a running compositor, DMA-BUF import, physical AMD execution or presentation order.

The latest full Arch matrix at [`678a94a`](https://github.com/KrzysMak1/ally-fg/commit/678a94a7259ae23834221d09abc13121ed8bf4f5) passed **all nine independent compile jobs**: [standard Stage9](https://github.com/KrzysMak1/ally-fg/actions/runs/53229414984) and [eight experimental profiles](https://github.com/KrzysMak1/ally-fg/actions/runs/53229415123) (DRM passive, early-source-owner, viewport metadata, viewport sample, exact commit origin, viewport logical overlay, backend release observation and composite GPU copy). The new [composite GPU-copy job](https://github.com/KrzysMak1/ally-fg/actions/runs/53229415123/job/164838685498) linked 719/719 steps, verified 35 exact source images, the layout macro on all 40 Gamescope C++ commands and actual Ninja dependencies across 16 consumers. The [compile evidence](tools/gamescope-integration/COMPILE-CI.md) documents the earlier profiles; these separate experimental overlays are not a single combined production build. No actual Gamescope execution, live source lease, target GPU import, XDNA inference or generated display order follows from these compile results. The separate [real software Vulkan copy fixture](tools/gamescope-integration/COMPOSITE-GPU-COPY-HOLD.md) matched 12 synthetic BGRA8 readbacks (33,708,176 bytes) exactly and detected a deliberate synchronization hazard on llvmpipe; strict hosted repetition is pending. This tests the extracted copy primitives, not the running compositor.

Independent inactive foundations include [viewport commit metadata](tools/gamescope-integration/VIEWPORT-COMMIT-METADATA.md) (immutable per-commit state only; no viewporter global, crop, transform or input rendering), a [conditional early private native BGRA copy](tools/gamescope-integration/EARLY-PRIVATE-COPY.md) (requires a separate actual source-image lease and backend reservation; neither exists in the stock owner yet), a [two-resource retirement policy](tools/gamescope-integration/GENERATED-OUTPUT-RETIREMENT.md), [linux-dmabuf v4 feedback collection](tools/gamescope-integration/DMABUF-FEEDBACK-V4.md), [socket-specific namespace preconditions](tools/gamescope-integration/WAYLAND-PEER-NAMESPACE.md), [checked dedicated Vulkan allocator](tools/gamescope-integration/DEDICATED-OUTPUT-ALLOCATOR.md) and [asynchronous import lifecycle](tools/gamescope-integration/ASYNC-DMABUF-IMPORT.md). They have controlled source/API/socket fixtures only. The [allocation-to-import coordinator](tools/gamescope-integration/DEDICATED-IMPORT-COORDINATOR.md) also passed the neutral actual socket/mock allocator lifecycle, including timeout, disconnect and quarantine. Physical import and stock integration remain unqualified. Neither the allocator nor the compositor's stock output ring is permission to produce or display generated frames.

The [backend ordering audit](tools/gamescope-integration/GENERATED-PRESENTATION-HOLD.md) remains a hard gate: neither the pinned nested Wayland path nor its DRM path demonstrates a bounded atomic midpoint-before-real-B offer or cancellation before handoff. The [private FIFO/commit-timing wire fixture](tools/gamescope-integration/ORDERED-WAYLAND-WIRE.md) exercised separate commits and terminal presented/discarded outcomes, not atomic acceptance or a display deadline. Presentation feedback is not buffer release, and a real frame must not be relabeled as generated. The ordinary real-only game path stays unchanged.

### NPU backend development

Two NPU-only paths are being developed. The original DualPyr model remains the primary target; the alternative is not automatically selected.

- **DualPyr:** [strict VitisAI admission and device smoke](tools/npu-preflight/DEVICE_SMOKE.md) and [host pipeline](tools/npu-preflight/dualpyr_pipeline.py) for the three original contexts. Context ABI, history, feature warping and texture packing have been tested with synthetic/mocked inputs. The Linux probe refuses to run without VitisAI and accessible XDNA. The original Windows contexts have not yet been qualified on a Linux device.
- **Practical-RIFE 4.22 lite:** [portable exporter and NPU gate](tools/npu-model-port/README.md) using the official trained MIT model. An actual FP32 ONNX graph (opset 17, 305 operators) has been exported and checked against the upstream network; maximum reconstructed RGB error was 0.000299 in the offline reference tests. Its midpoint flow/mask contract is distinct from DualPyr. The [metadata-only verifier](tools/npu-model-port/MODEL-ARTIFACT.md), published at [`11ad6c7`](https://github.com/KrzysMak1/ally-fg/commit/11ad6c7cfe00fe4b3aa816a7ca2ce24fd75d0023), checks the exact 24,249,907-byte graph digest and fixed FP32 ABI before parsing without loading external initializers or executing inference. This is a separate MIT-licensed model candidate, not an original DualPyr export or parity claim. AMD BF16 compilation and attributable XDNA execution are still required; no models are redistributed.

The [native Rust Vulkan compositor](tools/vulkan-native/README.md) accepts external motion/logit data and executes the original shader passes at native source extents up to 1920 × 1080. The [RIFE compositor](tools/rife-renderer/README.md) implements its distinct aligned-corner flow/mask contract. The [AFGP NPU worker](tools/npu-preflight/WORKER.md) and [Rust IPC client](tools/afgp-client/README.md) connect the original model pipeline with a local, bounded, fail-closed protocol. Controlled software Vulkan tests matched 4,423,680 pixels exactly across 12 draw/readback cases. This validates rendering, **not motion inference**.

### Verified RIFE result transport (diagnostic-only)

The [private RS01/RA01 receiver](tools/rs01-receiver/README.md), [SC01/SA01 Rust controller](tools/rs01-controller/README.md) and [Python supervisor protocol](tools/npu-model-port/SUPERVISOR-CONTROL.md) connect independently retained A/B pairs to bounded, typed motion fields. Data is staged privately; an independently matching atomic receipt, current pair/deadline and report/profile/field hashes are required before one-shot diagnostic consumption. Terminal chain and exact EOF are checked. Status alone is not receipt, hardware or process-exit authority.

Actual cross-language neutral process tests exercise the real Python supervisor, Rust receiver/controller and a neutral native wire peer. The [outer-owned seven-pipe topology](tools/rs01-controller/OWNED-NEUTRAL.md) passed 14/14 controller and 8/8 group-owner tests, including exit status, cancellation, crash and descendant cleanup; the receiver passed 14/14. These fixtures use known neutral fields, not trained inference, physical XDNA or a running compositor. The separate [neutral C/C++ ownership bridge](tools/rife-ffi/README.md), published at `6eec948`, passed 7/7 actual neutral tests (including C++ ABI ownership and cleanup); ordinary release builds export no neutral symbols. It copies exact full-resolution BGRA and reduced FP32 pairs, never fabricates originals from the Stage 7 reduced-only slot, and consumes only verified receipt/status evidence. Production vendor launch, same-session hardware evidence and compositor integration remain open.

The standalone [Stage 10/12 neutral control lifecycle](tools/rife-ffi/control/README.md) connects these ownership diagnostics to the exact Stage 9 full-pair shape. Stage 12 supports an explicit finite count of 1–32 serial pairs in one session (one outstanding mailbox pair, no next-pair queue); each exact private result is validated and discarded. The default path cancels on stale source or authority loss; an explicit neutral v2 path can discard a superseded pair only after exact bounded acknowledgment, with no stale fields exposed. This is not a continuous game-cadence implementation, a stock integration patch or an NPU run.

The [neutral transport benchmark](tools/rife-neutral-bench/README.md) measured the actual warm CPU-only transport on the cloud reference host: all 32/32 samples passed (16 one-shot sessions per path). Stage 10 completed/consumed median 64.337 ms / p95 86.625 ms (ready: 63.743 / 86.048 ms); Stage 12 completed-count median 62.765 ms / p95 84.553 ms. These are different diagnostic observation points with synthetic fields, not trained inference, gameplay, scanout or end-to-end frame-generation timings. A separate narrow validation-copy microbenchmark checks removing an unused serialization while preserving bounds and actual request validation; neither result establishes a Linux FPS or overall latency improvement.

RIFE requires **aligned-corner bilinear** RGB reduction to normalized FLOAT32 at 384 × 256 and its own aligned-corner flow/mask rendering contract. The DualPyr Stage-4 four-tap BGRA8 resize is intentionally different and must not be fed into RIFE as equivalent. The RIFE fragment graphics path requires a color-attachment-capable image; the dedicated allocator's storage/transfer-source/sampled candidate is not that contract. A separate [explicit formatless RIFE allocation gate](tools/gamescope-integration/DEDICATED-OUTPUT-ALLOCATOR.md#explicit-formatless-rife-variant-inactive), published at `604ffc7`, checks actual enabled Vulkan capability and exact modifier storage-write-without-format features; the mock tests passed 17 cases, but the variant remains inactive and physical allocation/import is unqualified. The [direct RIFE Vulkan preprocessing shader](tools/rife-vulkan-input/README.md) now passes 6/6 real software GPU tests, with 2,620,800 coordinate checks and maximum element error 2.38419e-7 vs the real Python reference. The [reduced-slot diagnostic adapter](tools/gamescope-integration/RIFE-STAGE4-INPUT.md) tests exact normalized data from the same reduced pixels only; it is not native align-corners parity. Stage 7 now builds the actual aligned-corner compute path. Stage 8 adds immutable private reduced-pair ownership, and [Stage 9](tools/gamescope-integration/RIFE-STAGE9-FULL-DIAGNOSTIC.md) adds matching full-resolution A/B copies in the same stock command; this paired-data checksum diagnostic neither hands off tensors to a model nor authorizes presentation. The [caller-owned RIFE storage compositor](tools/vulkan-native/EXTERNAL-RIFE.md) also passed the real software Vulkan regression suite (11/11), including two dedicated-target recordings at 641 × 361 with maximum channel error 1. Its exact write-without-format feature and actual device/queue/image ownership are mandatory. Live source-owned GPU resize, synchronization, physical import and real backend ordering remain separate gates.

### Physical XDNA qualification (required)

Two explicit device-side qualification commands are provided:

- [Original DualPyr XDNA qualifier](tools/npu-preflight/QUALIFY.md) warms the three trusted Linux contexts, runs the actual original host pipeline, checks VitisAI graph assignment and brackets the workload with process-specific XRT command counters.
- [Portable RIFE XDNA qualifier](tools/xdna-hardware-evidence/QUALIFY-RIFE.md) is designed to admit the pinned exported model with the AMD BF16 compiler report and strict per-run VitisAI evidence; the same session stays alive across counter snapshots. The [private native diagnostic](tools/npu-model-port/PRIVATE-NATIVE-STREAM-DIAGNOSTIC.md) supports explicit VAIML levels 1–3 and optional same-session offline RIFREF01 numeric comparison ([`091fc55`](https://github.com/KrzysMak1/ally-fg/commit/091fc55c454ffc4df61e134cd8d660c05c352605)); neutral tests require exact input/receipt/profile/counter correlation and both clean exits before comparison. Neither effective BF16 options, reference provenance nor real hardware output quality has been proven.

The [hardware counter collector](tools/xdna-hardware-evidence/README.md) correlates a PCI device, process, context and workload interval. Counter activity and provider labels alone are not complete hardware attestation or proof of zero provider-internal CPU work. No physical XDNA run has been verified yet. Keep generated frames disabled in the gaming path unless the actual hardware evidence and quality/latency checks are qualified.

### NPU and model compatibility

The [CachyOS XDNA runtime guide and preflight](tools/xdna-cachyos-runtime/README.md) checks host driver/device identity, permissions and XRT, and optionally prepares a user-local environment from trusted vendor wheels without fetching packages. The separate [native SDK environment gate](tools/xdna-cachyos-runtime/NATIVE-ENV.md), published at `974d0f9`, checks explicit trusted artifact hashes, bounded environment, exact API25/profile/provider and matching Python/native ORT versions, with local accelerator identity. Generic ORT refuses before model read; this is not a verified installation on the Ally or proof of loaded dependency equivalence or actual NPU use.

AMD provides a [Linux Ryzen AI runtime](https://ryzenai.docs.amd.com/en/latest/linux.html) and an [XDNA driver/XRT stack](https://github.com/amd/xdna-driver). AMD's documented runtime installation targets Ubuntu 24.04; support for the exact CachyOS handheld environment, driver, runtime and model combination still needs verification.

The original release supplies precompiled ONNX Runtime EPContext model files for its Windows execution provider. These are **not guaranteed to run on Linux**: [EPContext compatibility](https://onnxruntime.ai/docs/execution-providers/EP-Context-Design.html) depends on the provider and its runtime. Inspection of the published runtime-v2 archive (verified against its published SHA-256) confirmed that each of the three v0.5.0 models is a single embedded VitisAIExecutionProvider EPContext in an ONNX graph (IR 13, default opset 17). No portable original export was present in the tagged source tree. We need to validate compatible artifacts, or obtain the original portable model/export and recompile them for Linux. No model data is redistributed by this fork. If the original caches are incompatible, an alternative model must demonstrably execute on AMD XDNA (for example a portable, properly licensed trained model); CPU or GPU inference is not a substitute. A visible NPU device, loaded runtime library or successful CPU inference alone is not proof that the models execute on the NPU.

The application source remains MIT-licensed. The v0.5.0 pretrained weights are separately licensed under CC BY-NC 4.0 with attribution; see [third-party notices](THIRD_PARTY_NOTICES.md).

### Steam Gaming Mode / per-game controls (in development)

The [Steam Quick Access Decky plugin](tools/steam-decky-plugin/README.md) provides a right-side panel and stores separate AppID preferences (master enable, per-game enable, selected model and the current 2× candidate). Its built bundle and backend pass neutral startup tests; actual installation and Steam UI interaction remain untested. It does not declare a game active or enable capture from a Steam UI selection. The live compositor must independently bind the verified current launch, AppID, window, surface, focus and epoch and must keep ordinary Steam/desktop/other game frames untouched. The [owner-bound preference revision/watch](tools/steam-decky-plugin/README.md), [explicit per-game process-launch lease](tools/steam-launch-owner/README.md), [joined selection boundary](tools/steam-launch-owner/SELECTION-BOUNDARY.md) and [inactive exact game-source selection policy](tools/gamescope-integration/STEAM-GAME-SELECTION.md) are separate local source/neutral diagnostics. They preserve master/per-game invalidation and require independent exact launch/source authority; UI focus alone is not capture admission. The optional QAM historical owner report is bound to the exact preference revision, AppID, private owner launch and boot/time namespace with the monotonic offset checked; it expires in five seconds and is omitted for unknown or mismatched clock domains. The UI cannot independently verify a current launch, so the report is explicitly historical (not live FG status), with active runtime, physical XDNA verification and generated presentation all false. RIFE is identified as a portable candidate; DualPyr has no qualified Linux model. Physical NPU, actual Steam/Quick Access integration, current compositor connection and causal display scheduler remain HOLD; no Decky or Gamescope installation is performed.

The [strict AXO1 observation channel](tools/steam-launch-owner/xserver-private/ACCEPTED-OBSERVATION.md), [always-refuse Xserver provider](tools/steam-launch-owner/xserver-private/OBSERVATION-PROVIDER.md) and [sealed bootstrap](tools/steam-launch-owner/xserver-private/OBSERVATION-BOOTSTRAP.md) passed their [actual hosted neutral/pathname fixtures](https://github.com/KrzysMak1/ally-fg/actions/runs/53229415009/job/164838684346), including eight C sender cases, two native C-to-Python tests, 12 provider tests and five neutral bootstrap cases plus the actual pathname case, without skips. These prerequisites do not admit an X client or prove exclusive game/source ownership.

The [stock headless Xwayland qualification](tools/steam-launch-owner/xserver-private/HEADLESS-RUNTIME.md) genuinely built and started Xwayland 26.1.0 and private Weston in [run 53229145801/job 164837805061](https://github.com/KrzysMak1/ally-fg/actions/runs/53229145801/job/164837805061) at [`626aa47`](https://github.com/KrzysMak1/ally-fg/commit/626aa47cc4a19df79c3d461e168a405ac3047e56). Exact readiness and listener inventory succeeded, but all correct, wrong and missing synthetic-cookie Setup exchanges returned HOLD; the job failed. The subsequent [dispatch diagnostic](https://github.com/KrzysMak1/ally-fg/commit/c312128dbc7ca9237b28b87f4f3830b634a264e8) inspects bounded response phase and exact epoll identity without weakening authentication. In the [subsequent real run](https://github.com/KrzysMak1/ally-fg/actions/runs/53229840131/job/164840076093), the listener had pending connections but no matching epoll-read registration or connected server streams; all three timed out at the response header. Successful private game authentication remains unproven.

The [isolated developer bundle stager](tools/gamescope-integration/DEVELOPER-BUNDLE.md) accepts explicit retained Stage 0–7, 0–8 or exact 0–9 builds, revalidates source/patch/log/ELF and dependency candidates, and stages a separately named binary, matching artifacts and inactive WSI JSON in a new private directory. No install or system replacement; the actual CI binary was not staged or launched. The intended final Linux delivery is a simple installer/uninstaller and Gaming Mode Quick Access controls, after NPU, title isolation and presentation qualify.

### How Linux performance will be evaluated

- Report captured (real) and presented (including generated) frame rates separately.
- Compare native FPS, 1% lows, frame-time distributions, input-to-display latency and power at the same game settings and TDP.
- Check VRR, skipped/duplicate frames, fast camera turns, HUD/crosshair integrity and capture feedback.
- Verify that disabling frame generation returns normal game presentation without persistent changes.

Relevant interfaces: [Gamescope](https://github.com/ValveSoftware/gamescope), [Vulkan](https://www.khronos.org/vulkan/), [XDG ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html).

---

## Windows: upstream documentation

The remainder of this README preserves the original application documentation from [sdil87/ally-fg](https://github.com/sdil87/ally-fg). Linux installation and usage instructions will be added only after the corresponding implementation is tested.

- **More GPU headroom for your game.** The NPU handles AI motion estimation to keep GPU overhead low.
- **No DLL swaps or injection.** Ally FrameGen runs as a separate overlay and leaves your game files untouched.
- **Designed for responsive controls.** A short render queue helps limit the delay between input and what you see.

## What you need

- **Windows 11** and an **AMD XDNA 2 NPU**. Tested on the ROG Xbox Ally X with the Ryzen AI Z2 Extreme.
- The AMD NPU driver and the Windows ML AMD NPU Execution Provider.
- A game in **Borderless Windowed** or **Windowed** mode.

## Install

Ally FrameGen is portable. No installer is needed.

1. Download the Windows x64 package from [Releases](https://github.com/sdil87/ally-fg/releases). If the app and runtime ZIP are listed separately, download both from the same release.
2. Extract the ZIP into its own folder, such as `Documents\Ally FrameGen`. Make sure `ally_fg.exe` is next to `onnxruntime.dll` and the `.onnx` files.
3. Open your game. Double-click `ally_fg.exe`, then switch back to the game.

**Frame generation is already on.** Look for the FPS counter in the top-left corner.

In a game, try a slow camera turn. At **40 captured FPS**, the default **2X** mode aims for **80 FPS** on screen. Press **Alt + Page Up** to turn frame generation off, then again to compare.

## Uninstall

1. If you enabled **BOOT**, turn it off in the app menu. You can also right-click the tray icon and uncheck **Start at Windows Boot**.
2. Right-click the tray icon and choose **Quit Ally FrameGen**, or press **Ctrl + Alt + Q**.
3. To keep your settings, copy `ally_fg.cfg` and `ally_fg_profiles.ini` somewhere else.
4. Delete the folder you created during installation.

## Controls

![Hold View and press Menu to open settings. Hold View and click the right stick to toggle frame generation. Keyboard shortcuts are Alt + Page Down and Alt + Page Up.](assets/controller-shortcuts.svg)

**View** is the button with two overlapping rectangles, sometimes called **Select** or **Back**. **Menu** has three horizontal lines. Hold View and tap Menu to open settings.

| D-pad ↑ ↓ | D-pad ← → or A | B |
|:---:|:---:|:---:|
| Select a row | Change the setting | Close the menu |

<details>
<summary><strong>All shortcuts and tray controls</strong></summary>

| Action | Controller | Keyboard |
|---|---|---|
| Turn frame generation on or off | View + press the right stick | Alt + Page Up |
| Open or close the menu | View + Menu | Alt + Page Down |
| Switch to 2X or 3X | View + D-pad Down or Up | Ctrl + Alt + 2 or 3 |
| Compare both views side by side | Choose **SPLIT** in the menu | Ctrl + Alt + C |
| Quit the app | — | Ctrl + Alt + Q |

Right-click the icon in the Windows system tray to check the installed version, toggle frame generation, open the menu, open GitHub Releases to check for updates, or quit.

</details>

**ROG Ally tip** — In Armoury Crate SE, map the rear buttons **M1** and **M2** to **Alt + Page Up** and **Alt + Page Down**. That gives you one button for frame generation and one for the menu.

## FPS and frame times

<p align="center">
  <img src="assets/fps-fh6.png" width="588" alt="Example overlay showing 40 captured FPS, 80 output FPS and a green frame-time graph with a yellow bump and a red spike.">
</p>

| In this example | What it means |
|---|---|
| **40** in white | The app captures 40 frames per second. |
| **80** in green | The app outputs 80 frames per second, including generated frames. |
| **Graph** | Each bar shows the time between output frames. A taller bar means a longer wait. Green is near or below the target, yellow is slower, and red marks a spike. |

You can hide the counter and graph separately with **FPS** and **GRAPH** in the menu.

## Which mode should I use?

Start with **MODE** set to **2X**. For games, aim for at least **30 captured FPS**. Extra frames can make camera movement look smoother, but the game still processes input at its own pace.

| Mode | What it does |
|---|---|
| **2X · 3X · 4X** | Targets a multiple of the captured frame rate, up to 120 FPS. |
| **A60 · A72 · A90 · A120** | Targets a specific output rate. For example, A90 aims for 90 FPS as the game’s frame rate changes. |

The app remembers your mode, FPS counter and graph preferences for each game.

## Try it on YouTube

Ally FrameGen also works with YouTube in your browser. Try a video with a slow camera pan, like a drone shot over a city. Let the player controls fade away, then press **Alt + Page Up** to compare how smoothly the buildings move across the screen. No browser extension needed.

Start with **2X**. If the white counter reads **30**, the app aims for **60 FPS** on screen. Playback speed stays the same.

The white counter tracks screen updates, so it can differ from the video's own frame rate. A moving cursor or an animated page can change the reading.

## Performance at 13 W

*Upstream Windows measurements; not Linux results.*

On the **ROG Xbox Ally X** in 13 W Silent mode, Ally FrameGen 2X raised the displayed frame rate in *Death Stranding Director’s Cut* from **42.1 to 74.9 FPS at 1080p** and from **51.3 to 89.4 FPS at 900p**.

Across both resolutions, the game’s own frame rate dropped by an estimated **11–13%** with Ally FrameGen, **23–25%** with OptiScaler and **about 31%** with Lossless Scaling. We estimated the game’s frame rate by dividing the 2X output by two.

<p align="center">
  <a href="assets/visuals/01_benchmark_13w.png#gh-light-mode-only"><img src="assets/visuals/01_benchmark_13w.png" width="840" alt="2X output at 1080p and 900p, respectively. Ally FrameGen reached 74.9 and 89.4 FPS, OptiScaler reached 63.3 and 79.5 FPS, and Lossless Scaling reached 58.2 and 71.2 FPS."></a>
  <a href="assets/visuals/01_benchmark_13w-dark.png#gh-dark-mode-only"><img src="assets/visuals/01_benchmark_13w-dark.png" width="840" alt="2X output at 1080p and 900p, respectively. Ally FrameGen reached 74.9 and 89.4 FPS, OptiScaler reached 63.3 and 79.5 FPS, and Lossless Scaling reached 58.2 and 71.2 FPS."></a>
</p>

<sub>Ally FrameGen v0.4.3-rc.1 · FSR 3.1 Quality · 120 Hz VRR · 15-second PresentMon runs with the same camera rotation and save.</sub>

## How it works

When the GPU handles both the game and frame generation, it has less time to render each game frame. That matters most when you’re playing at low power.

Ally FrameGen uses the **AMD XDNA 2 NPU** to track how objects move between frames while the GPU keeps rendering the game. The GPU then uses that motion data to draw extra frames. It also checks for fine details that stay in place, like a crosshair, to help keep them steady.

<p align="center">
  <a href="assets/visuals/02_npu_offload_flow.png#gh-light-mode-only"><img src="assets/visuals/02_npu_offload_flow.png" width="840" alt="The GPU captures game frames and sends them to the NPU for motion estimation. The GPU uses that motion data to draw intermediate frames."></a>
  <a href="assets/visuals/02_npu_offload_flow-dark.png#gh-dark-mode-only"><img src="assets/visuals/02_npu_offload_flow-dark.png" width="840" alt="The GPU captures game frames and sends them to the NPU for motion estimation. The GPU uses that motion data to draw intermediate frames."></a>
</p>

## Common questions

**The FPS counter is high, but the controls feel slow. What helps?**

Check the first number on the counter. If it’s below 30, try lowering the game’s graphics settings or render resolution. Fast turns can also show visual artifacts when the game’s frame rate is low.

**I opened the app, but there’s no window.**

The app runs in the system tray. Look under the hidden icons near the Windows clock. If you see the icon but no overlay, check that the game is in windowed or borderless mode and that **FG** and **FPS** are on in the menu.

**The app reports an NPU startup error.**

Check that the runtime ZIP is extracted and the files below are in the same folder. If they’re present, check your AMD NPU driver and the Windows ML provider (`Microsoft.WinML.AMD.NPU.EP.Framework`).

```text
ally_fg.exe
onnxruntime.dll
v4_enc_ctx.onnx
v4_coarse_ctx.onnx
v4_ref4_ctx.onnx
```

**Can I use it in multiplayer games?**

Ally FrameGen captures the screen and draws an overlay without injecting code into the game. Check your game’s rules for third-party overlays before using it online.

**How do I start Ally FrameGen with Windows?**

Enable **BOOT** in the menu. The app starts in the tray with frame generation off.

**How do I update without losing my settings?**

Quit the app and replace the app and runtime files together. Keep `ally_fg.cfg` and `ally_fg_profiles.ini` in the same folder.

<details>
<summary><strong>Build from source</strong></summary>

On Windows, run the following command from the project folder with Rust and the MSVC build tools installed.

```powershell
cargo build --release --locked
```

Copy `target\release\ally_fg.exe` into the extracted runtime folder. The runtime files are distributed separately from the source code.

To start in the tray with frame generation off, run this from the runtime folder.

```powershell
.\ally_fg.exe --start-hidden
```

</details>

## License

[MIT](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

<sub>Preview images from <a href="https://rog.asus.com/us/gaming-handhelds/rog-ally/rog-xbox-ally-x-2025/gallery/">ASUS</a> and <a href="https://store.steampowered.com/app/2483190/Forza_Horizon_6/">Forza Horizon 6</a>. Overlay values are illustrative.</sub>
