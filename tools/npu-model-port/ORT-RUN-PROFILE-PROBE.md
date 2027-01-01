# ORT run-level profiling API surface diagnostic

The [RIFE streaming gate](README.md#streaming-gate-not-implemented) cannot
release an individual result until its exact inference trace is completed
and validated. Upstream ONNX Runtime added run-level profiling C APIs
in 1.25. Existing Python session-level profiling is not equivalent, and the
inspected generic ORT 1.32.0 Python bindings did not expose a run-profiling
property or method.

This small **developer-only** probe checks the actual C API surface of a
trusted, user-supplied runtime. It does not construct an OrtEnv or OrtSession,
load a model, compile a graph, run inference, open the accelerator, or
qualify streaming. It cannot determine that every internal operator runs on
NPU or that a native provider can successfully initialize on CachyOS.

## Build against exact official declarations

Use the complete official ONNX Runtime v1.25.0 headers obtained separately
from your trusted source. The declarations and struct layout are not
duplicated or inferred from pointer offsets.

* [onnxruntime_c_api.h](https://github.com/microsoft/onnxruntime/blob/v1.25.0/include/onnxruntime/core/session/onnxruntime_c_api.h)
  Git blob `98a716ed30df062799677246888281770becb2c3`.
* [onnxruntime_ep_c_api.h](https://github.com/microsoft/onnxruntime/blob/v1.25.0/include/onnxruntime/core/session/onnxruntime_ep_c_api.h)
  Git blob `07d9ca19e766dba1765ad7bbf907b845e58499e3`.

Verify both with `git hash-object` before compiling; these are source
integrity pins, not proof of an independently authenticated publisher.
The probe deliberately requires `ORT_API_VERSION == 25` in the header.
A newer runtime can expose the backward-compatible GetApi(25) contract.

```sh
cd tools/npu-model-port
HEADERS=/trusted/path/to/onnxruntime-1.25.0/include/onnxruntime/core/session
test "$(git hash-object "$HEADERS/onnxruntime_c_api.h")" = 98a716ed30df062799677246888281770becb2c3
test "$(git hash-object "$HEADERS/onnxruntime_ep_c_api.h")" = 07d9ca19e766dba1765ad7bbf907b845e58499e3
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$HEADERS" \
  ort_run_profile_probe.c -ldl -o /tmp/ort-run-profile-probe
```

The probe never downloads files or installs packages. Select a fresh binary
output path if necessary. Only execute this with a runtime and its resolved
dependencies that you independently trust. Loading a shared object runs
native code, including constructors and destructors; the explicit option is
consent to execute it, not a sandbox. Keep the official AMD SDK dependency
environment and its library paths intact. Do not mix generic ORT with vendor
libraries or run as root.

```sh
/tmp/ort-run-profile-probe --probe-trusted-library \
  /absolute/trusted/vendor/path/libonnxruntime.so
```

The probe requires an absolute regular library path, loads it locally and
checks the OrtGetApiBase symbol belongs to that same file (rather than a
dependency). It obtains version/GetApi(25), verifies the relevant function
pointers through the official header, allocates a standalone OrtRunOptions,
calls RunOptionsEnableProfiling/DisableProfiling on that object and releases
it. No inference occurs, so no profile is expected. It enumerates and
releases the runtime's provider list, refusing anything except one available
VitisAI entry (other registered providers, including CPU, may exist).
An available provider is not proof of assignment or ability to initialize it.

Exit 0 and `status=api_surface_only` mean the limited C interface is callable
and the library advertises VitisAI. This is a prerequisite, **not** an
admission result. Exit 1 is HOLD (the failing phase is shown); exit 2 is
invalid invocation. The result always includes
`session_created=false`, `model_inference_run=false`,
`hardware_verified=false`, and `streaming_qualified=false`.
The vendor implementation, ELF dependencies, profile contents/timing, fresh
compiler all-NPU report, device activity, BF16 quality, and native worker
lifetime must still be verified independently.

## Mock and generic-runtime tests

```sh
bash test_ort_run_profile_probe.sh "$HEADERS"
# Optional known trusted generic CPU-only ORT library:
bash test_ort_run_profile_probe.sh "$HEADERS" /absolute/trusted/libonnxruntime.so
```

The harness validates the exact official header blobs and builds a neutral
mock shared library. It checks success for a mock API surface, refusal for
missing/duplicate VitisAI and missing API 25, and refusal without explicit
opt-in. An optional actual generic CPU-only library must also be refused.
This test does not require the AMD SDK or execute any model. A mock API
surface success is not a real vendor result.

The development host's known generic library version 1.32.0 was independently
observed to return a non-null GetApi(25) pointer. Its Python provider inventory
was CPU/Azure only. The actual vendor runtime remains unavailable; no AMD
probe, session, model inference or physical streaming has been performed.
