# Native RIFE/VitisAI streaming diagnostic (not activated)

This is the next explicit developer prototype after
[native session admission](NATIVE-ADMISSION.md) and the
[neutral ORT per-run lifecycle test](ORT-RUN-LIFECYCLE.md). It retains the
*same* pinned, strictly VitisAI-assigned native session across a bounded
sequence of real API25 Run calls when the actual AMD runtime is available.
No production capture, scheduler, compositor or presentation integration
is enabled. No CPU/GPU model fallback. No actual AMD execution or physical
streaming has been qualified.

## Explicit build and invocation

The default admission binary remains admission-only. The streaming entry
point is built only by explicitly opting into this diagnostic macro, using
the same reviewed official ORT v1.25.0 C headers and local OpenSSL library
as [native admission](NATIVE-ADMISSION.md).

```sh
HEADERS=/trusted/ort-1.25.0/include/onnxruntime/core/session
test "$(git hash-object "$HEADERS/onnxruntime_c_api.h")" = 98a716ed30df062799677246888281770becb2c3
test "$(git hash-object "$HEADERS/onnxruntime_ep_c_api.h")" = 07d9ca19e766dba1765ad7bbf907b845e58499e3
cc -std=c11 -Wall -Wextra -Werror -pedantic \
    -DALLY_NATIVE_RIFE_STREAM_DIAGNOSTIC -isystem "$HEADERS" \
    tools/npu-model-port/native_rife_admit.c tools/npu-model-port/native_rife_stream.c \
    -ldl -lcrypto -lm -o /tmp/native-rife-stream
```

With a trusted local AMD SDK and its verified dependencies, use the matching
Python environment and trusted local RIFE export. The executable/library
paths must be absolute and explicitly trusted; loading native code is not
sandboxed. Neither the tool nor this diagnostic procedure downloads or
installs packages. Normal user only.

```sh
/path/to/vendor/venv/bin/python -B tools/npu-model-port/native_rife_stream.py \
    --binary /tmp/native-rife-stream \
    --trusted-vitisai-library /absolute/trusted/vendor/libonnxruntime.so \
    --model /trusted/local/lite.onnx --pairs 2 --pair-timeout-ms 30000
```

The Python CLI generates deterministic synthetic reduced RGB inputs locally,
never reads captured game frames and emits only field/profile digests; no
pixel data or generated frames are displayed, saved, or exposed outside its
private worker/controller pipes. It requires the exact pinned original RIFE
export (SHA-256 `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`).
The tests never load or run that graph.

## Private transport and gates

* Admission is unchanged: exact API25, actual VitisAI availability and
  attachment before READY, exact SHA on both sides, CPU fallback disabled,
  fixed tensor ABI and all-VitisAI native graph assignment before ADMITTED.
  Parent checks fresh AMD all=NPU compiler report before sending GO.
* All requests/replies use a 48-byte little-endian header
  `<4sIQQQQQ`: magic (`RFS1` request, `RFR1` candidate),
  payload byte size, generation, pair ID, source A ID, source B ID,
  absolute Linux CLOCK_MONOTONIC deadline (ns). The four IDs are positive;
  pair IDs increase, generation is fixed during this diagnostic, source A
  cannot precede the previous B, and B is strictly newer than A. Reply
  must echo every ID and deadline exactly. No implicit reuse or retry.
* Input is exactly 2,359,296 bytes, two packed FLOAT32 NCHW
  [1,3,256,384] tensors (A then B), finite normalized RGB.
  Output is exactly 1,966,080 bytes, FLOAT32 NCHW [1,4,256,384] flow
  then [1,1,256,384] mask. Host memory is only staging for the admitted
  VitisAI session, not a CPU motion-estimation backend. Native and Python
  validate finite flow within one grid span per axis and mask in [0,1].
  Before **every** Run, native staging is poisoned element by element with
  NaN (strict IEEE semantics; fast-math is rejected at compile time), so
  an untouched or partially overwritten field cannot masquerade as valid
  zero flow/mask or stale prior output. Native also checks that the actual
  output handles remain exactly the preallocated flow/mask handles.
* Native uses fresh RunOptions and a distinct per-run profile prefix
  `rife_<generation>_<pair>` under the same private cache. Session-level
  profiling remains off. The candidate is sent to the private supervisor
  immediately after Run, with the session/run options still alive.
  Supervisor checks the complete distinct profile, exactly one model_run
  and exclusive VitisAI kernel evidence using existing midpoint.verify_runs;
  validates fields and unchanged compiler report; confirms the deadline
  and only then acknowledges with A. Failure never sends an ACK or
  returns a usable candidate. No CPU/GPU retry.
* One request is outstanding at a time; max 32 pairs and per-pair
  deadline 1..30000ms. The child checks the same absolute deadline before
  and after Run and after ACK, while the parent bounds read/write by that
  deadline and terminates the owned group on failures. Timeout supervision
  is external; vendor native Run itself has no proven internal cancel
  deadline. A private regular trace is capped at 16 MiB and its root
  traversal is incremental and bounded, with duplicate JSON keys rejected.
* At completion the worker sees EOF on a complete record boundary only.
  Supervisor requires DONE, protocol EOF, successful unreaped leader exit,
  terminates its original owned process group before reaping (same corrected
  admission cleanup), and rechecks unchanged compiler report and every
  completed profile digest after teardown. No final summary is published
  on failure. Temporary cache and profile files are discarded.

An exit-0 summary of `native_vitisai_synthetic_stream_diagnostic`
includes compiler counts and per-pair field/profile digests. It explicitly
keeps `hardware_verified=false`, `npu_only_verified=false`,
`bf16_reference_compared=false`, `streaming_qualified=false` and
`live_pipeline_verified=false`. Provider labels and compiler assignments
are not independent physical hardware attestation. Require actual XDNA
counters, AMD per-run profile support, BF16 quality, sustained timing and
display acceptance before any promotion. This is not a game launcher.

## Offline and generic refusal tests

```sh
cd tools/npu-model-port
python3 -B -m unittest -v test_native_rife_stream
```

Tests use mocked child responses and neutral tensors, actual strict
midpoint per-run trace parsing on synthetic events, and no AMD SDK.
A separate neutral C test uses the exact native field validation helper,
showing that the old zero-fill strategy accepts untouched fields (RED
control), whereas NaN poisoning rejects untouched/partial/stale fields
and accepts complete finite output with the expected handles (GREEN):

```sh
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$HEADERS" \\
    tools/npu-model-port/test_native_rife_stream_output.c -lm -o /tmp/native-rife-stream-output-test
/tmp/native-rife-stream-output-test
```

This test includes the validation implementation but executes no ORT
library, Run, model or device. The Python tests reject wrong identity,
invalid fields, mixed/missing/invalid trace
evidence, changed compiler report, deadline expiry, invalid input and
missing provider/admission evidence before any model read/GO.

The opt-in native streaming binary must refuse a known trusted generic
CPU-only ORT before READY, even if the supplied model does not exist:

```sh
python3 -B tools/npu-model-port/native_rife_stream.py \
    --binary /tmp/native-rife-stream \
    --trusted-vitisai-library /absolute/trusted/generic/libonnxruntime.so \
    --model /nonexistent/must-not-read
```

No actual vendor runtime, physical model execution or live stream was
tested in development. Keep the existing batch and original DualPyr
paths distinct; do not activate streaming based on neutral fixture tests.
