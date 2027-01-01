# Native RIFE/VitisAI admission-only prototype

The [native ORT API](ORT-RUN-PROFILE-PROBE.md) and
[neutral per-run lifecycle test](ORT-RUN-LIFECYCLE.md) establish prerequisites
for a future native streaming worker. This separate prototype admits a
trusted, pinned RIFE session using the native C API; it **does not execute
inference or accept frames**. No production launcher/capture/presentation
changes, no CPU/GPU inference fallback and no claimed physical execution.

## Explicit local compiler-admission diagnostic

Build against the exact upstream [ORT v1.25.0 C headers](ORT-RUN-PROFILE-PROBE.md)
and local OpenSSL development headers/library (SHA-256). A future vendor
runtime must expose the compatible API 25 surface; a generic ORT with API 25
is not sufficient. Verify the header blobs as in the API probe.

```sh
HEADERS=/trusted/ort-1.25.0/include/onnxruntime/core/session
test "$(git hash-object "$HEADERS/onnxruntime_c_api.h")" = 98a716ed30df062799677246888281770becb2c3
test "$(git hash-object "$HEADERS/onnxruntime_ep_c_api.h")" = 07d9ca19e766dba1765ad7bbf907b845e58499e3
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$HEADERS" \
    tools/npu-model-port/native_rife_admit.c -ldl -lcrypto -o /tmp/native-rife-admit
```

With a trusted local AMD SDK and its verified dependencies and Python
environment (the existing midpoint report checker requires NumPy and
onnxruntime imports), run from the repository root as a normal user.
Use an explicitly trusted binary and absolute trusted library path:
loading native libraries may execute code, so it is not sandboxed. The
prototype does not download, install, or modify system packages.

```sh
/path/to/vendor/venv/bin/python -B tools/npu-model-port/native_rife_admit.py \
    --binary /tmp/native-rife-admit \
    --trusted-vitisai-library /absolute/trusted/vendor/libonnxruntime.so \
    --model /trusted/local/lite.onnx --compile-timeout 1800
```

The supervisor creates one empty, owner-only temporary cache and starts
a private native child using anonymous pipes. It rejects conflicting
`XLNX_ONNX_EP_REPORT_FILE` or `ORT_LOAD_CONFIG_FROM_MODEL` environment
values. ORT's [v1.25 session source](https://github.com/microsoft/onnxruntime/blob/v1.25.0/onnxruntime/core/session/inference_session.cc)
reads the latter environment variable; setting it to 0 disables model-
supplied ORT config. The child itself verifies these values and the
private cache and refuses root execution.

The native child performs the following steps:

1. Opens only the supplied regular library and resolves OrtGetApiBase
   from the same file (not a dependency). Requires API 25 and actual
   exact VitisAI provider enumeration; CPU registration can coexist but
   is never appended as fallback.
2. Uses dedicated `SessionOptionsAppendExecutionProvider_VitisAI`
   (official [C header](https://github.com/microsoft/onnxruntime/blob/v1.25.0/include/onnxruntime/core/session/onnxruntime_c_api.h)),
   with cache_dir, cache_key and enable_cache_file_io_in_mem=0 per
   AMD's [model compilation guide](https://ryzenai.docs.amd.com/en/latest/modelrun.html).
   Defaults are the AMD BF16 compiler defaults, not INT8 target switches.
   Adds `session.disable_cpu_ep_fallback=1` and
   `session.record_ep_graph_assignment_info=1`. No model data is read
   or sent before provider attachment succeeds and the child says READY.
3. Supervisor reads a bounded regular non-symlink model file, verifies
   the exact RIFE SHA-256, sends an 8-byte little-endian length and that
   immutable byte sequence. Native child independently verifies exact
   SHA-256 with OpenSSL before CreateSessionFromArray. No arbitrary
   graph, downloaded context or imported cache is accepted:
   `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`.
4. Validates names, counts, FLOAT32 rank4 and fixed extents
   a/b [1,3,256,384] and flow [1,4,256,384], mask [1,1,256,384].
   Native API24+ graph-assignment functions require at least one group,
   nonempty node lists and every group identifying VitisAI. Missing
   graph evidence or any other EP is HOLD. Emits ADMITTED only then.
5. The parent checks one fresh compiler assignment report while the
   session is still alive. It reuses the existing midpoint all-NPU report
   checker (positive all == NPU, no CPU or VITIS_EP_CPU), checks the
   exact report digest, sends STOP and EOF, waits for session teardown,
   requires success and unchanged report. Temporary cache is deleted.

Model input is capped at 64 MiB, report at 16 MiB. Cache traversal counts
entries incrementally (4096 entries/depth 8), opens directories relative
to already-open descriptors with O_NOFOLLOW, rejects symbolic links and
special objects, and checks/reads the regular report through one bounded
nonblocking descriptor. Duplicate JSON keys are rejected. Pipe operations
and startup/cleanup have bounded deadlines; compile timeout is explicitly
1..3600 seconds. The parent requires protocol EOF before waiting for
leader exit and observes exit with WNOWAIT, retaining ownership of the
original process-group ID. On success or failure it signals the private
session group (bounded SIGTERM grace, then SIGKILL) before reaping the
leader; it never relies on poll() or signals a potentially reused ID
after reaping. A descendant holding stdout after the leader exits is
therefore still terminated. This supervises the private group, not a
malicious trusted library that escapes into a new session.
Non-protocol output, missing evidence or interrupted admission is HOLD.
Vendor logs can still appear separately in the terminal and may include
local details; do not share raw logs indiscriminately.

Exit 0 prints `native_vitisai_session_admission_only`, pinned model
digest, compiler report digest/counts, exclusive graph assignment and
false `model_inference_run`, `hardware_verified`,
`streaming_qualified` and `live_pipeline_verified` fields. Exit 1 is
HOLD (native child phase and supervisor error class). Even a successful
admission would be compiler/session evidence only; no physical XDNA or
BF16 numerical proof.

## Offline checks

```sh
cd tools/npu-model-port
python3 -B -m unittest -v test_native_rife_admit
```

These tests mock the child and use neutral synthetic compiler report data;
they cover failure before model read, mixed/missing evidence, wrong model
hash, successful handshake, report-change refusal, incremental cache bounds,
and symbolic-link/special-object refusal. A disposable subprocess regression
creates a short-lived leader and a sleeping descendant holding stdout; the
supervisor must time out, kill its own group before reaping, and verify
that exact descendant is terminated/reaped by the test subreaper. No model
or vendor execution is involved.

A developer with a known trusted generic CPU-only ORT library can explicitly
exercise fail-closed native refusal using a nonexistent model path:

```sh
python3 -B tools/npu-model-port/native_rife_admit.py \
    --binary /tmp/native-rife-admit \
    --trusted-vitisai-library /absolute/trusted/generic/libonnxruntime.so \
    --model /nonexistent/must-not-read
```

Expected failure: native `HOLD: VitisAI provider unavailable or ambiguous`
before READY, and supervisor exits nonzero. No model file is opened,
no OrtSession is created. The real AMD runtime has not been tested; keep
native streaming disabled.

## Remaining native streaming work

The prototype intentionally closes the session after admission. The future
worker must preserve that exact live admitted session and same report
identity, accept only bounded reduced paired input with explicit generation
and source IDs/deadlines, and use one distinct native RunOptions per request.
Parent must verify complete per-run VitisAI-only events (existing strict
profile gate), unchanged compiler report and field ABI before any returned
motion data can be consumed. A missing/mixed/late result drops interpolation,
not switches execution to CPU or GPU. Physical XDNA qualification, BF16
quality, actual provider per-run lifecycle and bounded live timing remain
mandatory. No frame transport or fallback is activated in this patch.
