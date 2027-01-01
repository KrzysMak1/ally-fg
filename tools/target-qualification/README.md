# ROG Xbox Ally X / CachyOS target checklist (inactive)

No physical device has been qualified by this repository yet. Do **not**
install Decky, replace Gamescope, enable a Vulkan layer, start a game, use
live capture, download vendor packages or run inference as a side effect
of this checklist. The target is the **ROG Xbox Ally X, Ryzen AI Z2
Extreme, XDNA 2**, not the earlier Z1 Extreme Ally X. A PCI ID or CPU
feature alone cannot identify the device or attest an NPU run.

## 1. Read-only local prerequisites

From the exact clean trusted checkout, as the normal gaming user:

```bash
result=0
python3 -B tools/target-qualification/checklist.py || result=$?
test "$result" -eq 3
```

The runner reuses the [existing XDNA runtime preflight](../xdna-cachyos-runtime/README.md).
It does not load vendor libraries, open accelerator nodes, call xrt-smi,
probe a desktop socket or inspect game processes. It only reports narrow
PASS or HOLD: actual Linux x86-64 / CachyOS OS ID, host prerequisite
snapshot (kernel >=6.10, Python 3.12 and accessible XDNA/XRT candidates),
and one accessible AMD 1022:17f0 amdxdna character device matching sysfs
major/minor. This PCI ID identifies a family, not the exact handheld.
All actual model, compositor, presentation and hardware execution gates
remain HOLD, so **exit 3 is intentional even if all snapshot gates pass**.
Exit 2 means invalid invocation. The matrix contains only fixed labels,
not raw OS, device paths, process IDs, logs or credentials. No physical
test has been run by the matrix.

For additional local detail, run existing read-only tools yourself:
```bash
python3 -B tools/xdna-cachyos-runtime/runtime.py
python3 -B tools/npu-preflight/preflight.py
```
A nonzero result lists missing prerequisites; even exit 0 does not prove
the actual SDK/provider or model. Confirm the physical model independently,
firmware NPU enablement, actual AMD driver binding, correct node ownership
and permissions as the ordinary user. Do not chmod arbitrary device nodes
or use sudo to turn a permission failure into a pass. AMD's
[Ryzen AI Linux 1.9 instructions](https://ryzenai.docs.amd.com/en/latest/linux.html)
document Ubuntu 24.04 / CPython3.12 / kernel 6.10+, XRT 2.26.89 (202620)
and XDNA plugin 2.26.260102.59. Arch/CachyOS native packages roll
independently; neither vendor Ubuntu packages nor generic ORT are
qualified substitutes for the exact trusted local stack.

## 2. Retained package components and inactive QAM

Follow [local component build/inventory](../developer-package/README.md)
and [Gamescope bundle stager](../gamescope-integration/DEVELOPER-BUNDLE.md)
only on an already prepared environment. Keep the separately named
`gamescope-allyfg` plus helper/WSI files in the exact isolated bundle;
profile 0–7/8/9 only, with exact upstream and Ally-FG source revisions
and patch/log/ELF digests. The actual Stage9 Arch 718/718 compile result
does not authenticate an arbitrary local binary or qualify runtime.

If the locked CLI and Decky build plus existing local Gamescope bundle
are already retained, add their exact inventory to the matrix:

```bash
result=0
python3 -B tools/target-qualification/checklist.py \
  --commit "$(git rev-parse HEAD)" \
  --build-log /absolute/private/build.log \
  --gamescope-bundle /absolute/private/gamescope-bundle || result=$?
test "$result" -eq 3
```

The optional three arguments are all-or-none; the same trusted inventory
verifies bytes and clean source, plugin metadata and permissions, pinned
versions, manifest and actual ELF. The output is one scope-only PASS or
HOLD. It does not stage, rebuild or execute binaries, resolve actual
loader selection or trust an arbitrary provided JSON summary. Re-run
the detailed inventory for exact fingerprints. A changing checkout or
bundle must be revalidated.

Later **explicit** target QAM qualification must check real non-root
Decky Loader API compatibility in Gaming Mode, exact plugin build,
loader-owned settings directory (private 0700 / regular files 0600),
read/modify preference revision and actual time namespace freshness.
See [frontend](../steam-decky-plugin/FRONTEND.md) and
[backend](../steam-decky-plugin/README.md). Historical owner reports must
never show actual FG active; master disable/re-enable requires a fresh
owner snapshot, and wrong AppID/launch/revision or old report is hidden.
No actual Decky installation or UI session is part of this checklist.

## 3. Trusted native SDK and mandatory XDNA-only model

Later, separately authorized **developer qualification only**, never
automatically invoked by this runner:

- Independently obtain trusted release-specific SDK/XRT files and their
  provenance; verify local hashes with `runtime.py --manifest` and
  [ELF audit](../xdna-cachyos-runtime/README.md#5-read-only-native-dependency-diagnosis).
  No `--create-venv` or installer here. The exact local Python/native
  provider must already exist. Build the actual [API25 probe](../npu-model-port/ORT-RUN-PROFILE-PROBE.md)
  and native host, with explicit artifact pins and actual local BDF, then:
  ```bash
  python3 -B tools/xdna-cachyos-runtime/native_env.py \
    --probe-trusted-local-sdk --manifest /trusted/native-sdk-manifest.json
  ```
  This opt-in executes trusted vendor native/Python code; it is not
  read-only in the strong sandbox sense and does not create a model
  session. Reject generic ORT, ABI/version/device/permission mismatch
  and ambiguous accelerator selection. No CPU/GPU model fallback.
- Original DualPyr (three embedded Windows VitisAI EPContexts) is
  not qualified for Linux. Only a genuinely trusted compatible Linux
  context export could use [DualPyr qualification](../npu-preflight/QUALIFY.md);
  do not download, redistribute, reconstruct or run unverified caches.
  Its executable opt-in is:
  ```bash
  python3 -B tools/npu-preflight/qualify_device.py \
    --models /trusted/linux-contexts --bdf YOUR_BDF --run-trusted-linux-contexts
  ```
- Portable candidate Practical-RIFE 4.22 lite requires the actual
  [pinned exporter/model provenance](../npu-model-port/README.md) and
  exactly the graph SHA-256
  `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`.
  Inspect actual AMD BF16 compilation/partition report: fresh all=NPU
  positive nodes, no CPU/VITIS_EP_CPU, exact tensor ABI, CPU fallback
  disabled and every run VitisAI-only at the available provider boundary.
  Never substitute a technical CPU reference test.
- On actual target, use the installed trusted `xrt-smi examine --help`
  to determine the advertised report selector, exact device BDF/context
  before choosing `--abi format` or `--abi json`. The
  [RIFE hardware qualifier](../xdna-hardware-evidence/QUALIFY-RIFE.md)
  runs synthetic pairs only in the same live warmed session, requires
  exact PID/start identity/context/BDF and positive balanced XDNA
  submitted/completed deltas, no reset/errors, unchanged compiler
  report and strict per-run profile:
  ```bash
  /trusted/venv/bin/python tools/xdna-hardware-evidence/qualify_rife.py \
    --model /trusted/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
    --output /private/new-rife-summary.json
  ```
  Replace placeholders only with independently verified local values;
  selector must match actual tool help. Counter evidence is not proof
  that an opaque provider never internally uses CPU. The standalone
  [native private streaming diagnostic](../npu-model-port/PRIVATE-NATIVE-STREAM-DIAGNOSTIC.md)
  further checks its same live native session, exact SDK/tool/BDF pins,
  fresh compiler report, per-run VitisAI profile and private RS/RA/SA
  chain; it discards all fields and never offers a renderer result.
  No valid physical XDNA or BF16-vs-FP32 image comparison is recorded.
  If any gate is missing, stop; do not substitute CPU/GPU inference.

## 4. Per-game launch plan (do not execute or edit Steam now)

The actual selected source must be bound to the independent owner and
[launch lease](../steam-launch-owner/README.md) plus
[selection boundary](../steam-launch-owner/SELECTION-BOUNDARY.md). A
future **per-game** Steam launch-options value, for one explicitly
selected exact numeric AppID only, has the documented shape:

```text
/usr/bin/python3 /absolute/trusted/ally-fg/tools/steam-launch-owner/launch_owner.py --socket /run/user/ACTUAL_UID/allyfg-private-v1/lease.sock --appid EXACT_NUMERIC_APPID -- %command%
```

Do not enter this into Steam until the compositor-owned endpoint and
source binding actually exist and have been independently tested.
The parent directory is user-owned 0700, endpoint new 0600; actual
SO_PEERPIDFD / direct child pidfd and exact start identity, owner
session/epoch and current preference revision are mandatory. Never use
a global Steam option, environment-derived AppID, UI focus alone or
window title. Proton direct-child/descendant lifetime and Steam stop
behavior remain unqualified. On invalid/missing lease, never capture
desktop, overlays or another title; preserve ordinary game behavior.

## 5. Real host Wayland, DRM/Vulkan and reservation

No stock activation. A future isolated test owner must establish:

- **Actual direct host peer** (not a forwarded socket), consistent peer
  mount/user/PID namespace and device namespace. The
  [socket-specific peer snapshot](../gamescope-integration/WAYLAND-PEER-NAMESPACE.md)
  and [v4 feedback collector](../gamescope-integration/DMABUF-FEEDBACK-V4.md)
  require an independently provided actual connected trusted FD; no
  arbitrary default desktop probing. The host must expose exact
  linux-dmabuf v4 feedback with main-device/tranche target-device and
  supported format/modifier for the selected GPU. Inspect the actual
  required Wayland globals (including wp_viewporter, presentation-time,
  relevant explicit-sync mechanism) and versions; connection/global
  advertisement alone does not prove source or scheduling compatibility.
  Pinned outer Gamescope lacks the viewporter implementation. The
  [metadata](../gamescope-integration/VIEWPORT-COMMIT-METADATA.md),
  [geometry](../gamescope-integration/VIEWPORT-GEOMETRY.md) and
  [GPU coordinate](../gamescope-integration/VIEWPORT-GPU-COORDINATES.md)
  seams are inactive; no global or crop/input behavior is activated.
- **Real Vulkan and DRM**: prove exact physical device/matching DRM node,
  enabled required features and formatless storage write capability if
  selected, exact pixel format/view and actual modifier external import
  and export. Use the existing
  [allocation gate](../gamescope-integration/DEDICATED-OUTPUT-ALLOCATOR.md)
  and [asynchronous DMA-BUF import](../gamescope-integration/ASYNC-DMABUF-IMPORT.md).
  The neutral API/software Vulkan fixtures do not prove physical device
  eligibility. Test actual buffer layout/stride/plane, import acceptance,
  correct source image lease and GPU completion, host release or DRM
  retirement before reuse; no stock output ring reuse or generated
  recapture.
- **Causality/ordering**: Stage9 sees B after its stock handoff attempt.
  The [early combined capture](../gamescope-integration/EARLY-RIFE-COMBINED.md)
  seam is conditional on an actual independent pre-handoff lease and
  reservation, with exact acquire and client release lifetime, native
  BGRA and aligned-corner reduced FP32. That real owner does not yet
  exist. Before offering M there must be a bounded atomic M-before-B
  reservation or cancellation **before** handoff, no late M after B,
  real B progress unaffected on miss. See
  [ordering HOLD](../gamescope-integration/GENERATED-PRESENTATION-HOLD.md).
  Neither generic Wayland FIFO/commit timing nor DRM atomic single
  state proves two temporal presents. Missing capability means leave
  generation disabled, no repeated stock Present calls or fake feedback.

## 6. Real acceptance after those gates (future)

Record fixed game/settings/TDP/display mode, native real-frame rate
separately from generated-presented rate, 1% lows, frametime percentiles,
input-to-display latency, GPU/NPU/CPU power, VRR and artifacts (HUD,
occlusion, fast camera, resize/focus/teardown). Verify no generated
recapture, no late/repeated output, disable restores normal real-only
presentation, and no persistence outside explicit preference. Repeat
same conditions in baseline and candidate. Thermal/power tradeoffs and
actual quality matter more than an average FPS count.

A PASS on any snapshot is never a PASS for another gate. Until actual
device and runtime qualify, the correct final status is HOLD; no
production-ready flag or launch instruction is emitted.

```bash
python3 -B -m unittest discover -s tools/target-qualification -v
```

Tests use synthetic host and component observations only. The runner's
actual cloud execution returned exit 3 / all HOLD without vendor code,
game, desktop socket or physical hardware access.
