# DualPyr Linux 2X diagnostic launcher

Run from the repository root as a normal user in a trusted, configured
[AMD Linux environment](../npu-preflight/DEVICE_SMOKE.md). Use matching
XRT, amdxdna device access, and AMD Python with strict VitisAI assignment
support. Keep the trusted checkout, contexts and shader directory unchanged
during execution. The environment and local native code are trusted.
No model or runtime is fetched by the launcher.

Build the controller and produce a fresh validated shader directory using
the [shader toolchain](../vulkan-shaders/README.md). Replace the paths in
the Bash example with absolute paths for your machine.

```bash
cargo build --locked --release --manifest-path tools/dualpyr-native-pipeline/Cargo.toml
python3 tools/vulkan-shaders/compile_shaders.py --output /trusted/new-spv
run=(/usr/bin/python3 -B tools/ally-linux-launcher/launch.py
     --python /trusted/amd-venv/bin/python --models /trusted/linux-contexts
     --shaders /trusted/new-spv --run-trusted-linux-contexts --trust-shaders
     --count 3)
"${run[@]}"
```

The default uses synthetic input with the real NPU-required controller.
Count is 1–120 real frames. The launcher first checks device and library
inventory, source and module digests against the compiler manifest, and
strict session admission for all three original contexts. Digests detect
changes but cannot authenticate a manifest. The validator releases its
sessions. The native worker independently reopens and checks contexts.
There is no worker-ready handshake. Passing admission does not establish
hardware execution. Native libraries may write caches.

* Add `--window` for the fixed-size fixture only. First build the
  [AF02 receiver](../linux-present/RECEIVER.md) with
  `make -C tools/linux-present -f receiver.mk .build/receive`.
  Its 15-second deadline starts when controller output becomes readable.
* Add `--portal` only when ready to authorize a safe monitor using the
  [capture dependencies](../linux-capture/README.md) in system Python.
  Use a fixed resolution up to 1920×1080. Capture has a 30-second sample
  and write deadline. Slow worker startup can exhaust it. Portal runs
  emit metadata only. Combining capture with the window is refused because
  a monitor may recursively capture the presented frames.

Anonymous pipes carry pixels. There is no pixel file output. Discard partial
results on any nonzero exit. The launcher checks every stage and limits
the pipeline to 360 seconds after the two admission gates (60 and 180
seconds). The [controller](../dualpyr-native-pipeline/README.md) may skip
midpoints. This diagnostic does not establish CachyOS compatibility,
Gamescope integration, VRR or gaming performance.

Run `python3 -B -m unittest discover -s tools/ally-linux-launcher -v`
for isolated process tests using test-only child programs.
