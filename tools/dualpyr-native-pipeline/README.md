# Original DualPyr native Linux controller (diagnostic 2X)

This experimental, synchronous offline controller connects:

1. bounded, packed RGBA8 AF01 records from an explicitly chosen source;
2. native Vulkan `ps_downscale` into 384×256 BGRA8;
3. the original DualPyr local AFGP worker, requiring strictly admitted
   Linux VitisAIExecutionProvider sessions, not substitute models;
4. native Vulkan `ps_dualpyr_4tap` at phase 0.5 using the worker's three
   finite RGBA16F outputs and the corresponding real-frame pair.

It requires **the original NPU worker**. There is no CPU/GPU model
fallback, synthetic motion or automatically substituted model. Before
reading any input it requires the selected Python environment's strict
VitisAI provider inventory to pass. That preliminary check does not
initialize models; actual worker admission and device access checks happen
in the separately launched worker. AFGP has no startup greeting, so its
first successful response establishes protocol readiness, not proof of
execution inside hardware. Native Vulkan may run on software in a test
environment. Neither hardware execution, gaming performance, live pacing
nor Gamescope/VRR presentation is established by this controller.

## Build and usage

Use a trusted AMD Linux environment, matching XRT and local Linux EPContexts
as documented in [DEVICE_SMOKE.md](../npu-preflight/DEVICE_SMOKE.md).
Use only trusted SPIR-V produced and ABI-validated by
[compile_shaders.py](../vulkan-shaders/README.md). The application requires
explicit opt-in to both trusted inputs; it does not authenticate, download,
or validate arbitrary third-party shaders/models.

From the repository root:

```sh
cargo build --locked --release --manifest-path tools/dualpyr-native-pipeline/Cargo.toml
set -o pipefail
python3 tools/linux-capture/frame_stream.py fixture --count 3 |
  tools/dualpyr-native-pipeline/target/release/ally-dualpyr-native-pipeline \
    --count 3 --python /trusted/venv/bin/python \
    --worker "$(pwd)/tools/npu-preflight/dualpyr_worker.py" \
    --models /trusted/linux-contexts --shaders /trusted/validated-spv \
    --run-trusted-linux-contexts --trust-shaders
```

By default only metadata is printed: source PTS, generation, pair IDs,
real/generated kind, worker disposition and skip reason. Generated pixels
are actually composited but discarded after metadata reporting. The default
soft processing budget is 1000 ms per source frame (not a real-time target)
and hard worker-I/O deadline 30000 ms; override using
`--frame-budget-ms` and `--worker-timeout-ms` (1..300000 ms).
The soft budget starts after the complete input frame arrives; a valid
late midpoint is discarded while the worker's real anchor still advances.
The hard deadline is per AFGP request/finish and raw output record, not a
guarantee that GPU driver calls are interruptible. The input reader waits
for the producer's exact EOF.

Input count N is 1..120, dimensions 1..1920 × 1..1080, strictly increasing
source PTS and explicit packed RGBA. A geometry change, gap greater than
250 ms or gap less than 2 ns starts a new generation (first real ID 1).
Static, cut, stale, primed and over-budget frames emit real input only.
A ready pair spanning an already-emitted intervening static frame is also
skipped: a nonadjacent anchor must not produce an apparently adjacent 2X
midpoint. On valid ready responses the retained anchor changes even if the
midpoint is skipped. Any hard worker/renderer/input/output error stops the
batch; no substitute inference or frame is fabricated.

## Optional AF02 typed output

Add `--output-af02` **only** when stdout is a trusted local FIFO consumer.
AF02 pixels are written to stdout; metadata goes to stderr, separately.
Regular files, terminals and other non-FIFO sinks are refused. The output
write deadline covers each complete record. No raw image files are created
by the controller. Raw pixels can be sensitive; use an authorized source
and trusted receiver.

Each record is a 64-byte little-endian header followed immediately by its
packed top-down RGBA8 payload. There is no padding.

| Offset | Type | Meaning |
| ---: | --- | --- |
| 0 | 4 bytes | ASCII AF02 |
| 4 | 4 bytes | ASCII RGBA |
| 8 | u16 | 1=real, 2=generated midpoint |
| 10 | u16 | reserved zero |
| 12 | u32 | width 1..1920 |
| 16 | u32 | height 1..1080 |
| 20 | u32 | stride = width × 4 |
| 24 | u32 | payload bytes = stride × height, at most 8294400 |
| 28 | u32 | reserved zero |
| 32 | u64 | source PTS in nanoseconds, strictly increasing; UINT64_MAX excluded |
| 40 | u64 | generation, starts at 1 and increments on reset |
| 48 | u64 | first source frame ID |
| 56 | u64 | second source frame ID |

Real records have first==second==current ID; generated records have
first<second, the actual adjacent source pair in the same generation,
and PTS equal to the floor midpoint strictly between them. The real input
pixel order, including alpha, is preserved; generated RGBA derives from
the Vulkan compositor's BGRA output.

There are exactly N real records and at most N−1 generated records in a
successful batch, so total records are variable in N..2N−1 (max 239).
Require EOF at a record boundary and producer exit 0. The final metadata
`completed=true` is printed only after input EOF and worker EOF/exit 0.
A partial stream on any error is not a successful batch; check both
producer and consumer exit statuses (e.g. `set -o pipefail`).

## Verification

```sh
cargo test --locked --manifest-path tools/dualpyr-native-pipeline/Cargo.toml
ALLY_SPV_DIR=/trusted/validated-spv cargo test --locked \
  --manifest-path tools/dualpyr-native-pipeline/Cargo.toml \
  --test offscreen -- --ignored --test-threads=1
```

The offscreen tests run the actual native Vulkan downscale and midpoint
shader with a test-only mock AFGP subprocess. They exercise explicit RGBA
channel order, midpoint pixels and timestamps, static/cut/anchor history,
geometry and PTS resets, budget drops, malformed responses, output bounds
and EOF. The mock is not part of the production entry point and is not
evidence of NPU model execution or visual quality on the Ally.
