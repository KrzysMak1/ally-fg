# Native ORT per-run profile lifecycle: neutral reference only

This test answers one prerequisite for the [RIFE streaming gate](README.md#streaming-gate-not-implemented):
can the official ORT C API deliver a separate final profile immediately
after each Run, without ending a long-lived session's profiling?

It is **not** a production CPU backend. The test binary accepts no model
path, frames, or provider selection. It only embeds one synthetic Add
operator, IR8/opset17, two inputs and one output float32 [1,4], no learned
weights, 148 bytes, SHA-256
`77201db175478291d0504b39a1ba263dfbeda742636552cddedf277125fbd62e`.
It explicitly refuses a runtime advertising any provider besides CPU
and optional Azure. No VitisAI, GPU, actual RIFE model, or display is used.

The embedded graph can be independently regenerated with ONNX (offline):

```python
import onnx
from onnx import helper, TensorProto
v = lambda n: helper.make_tensor_value_info(n, TensorProto.FLOAT, [1,4])
m = helper.make_model(
    helper.make_graph([helper.make_node("Add", ["x","b"], ["y"], name="SyntheticAdd")],
                      "synthetic_profile_fixture", [v("x"),v("b")], [v("y")]),
    opset_imports=[helper.make_opsetid("",17)], ir_version=8,
    producer_name="allyfg-test-only")
onnx.checker.check_model(m, full_check=True)
data = m.SerializeToString(deterministic=True)
```

## Explicit generic reference test

Use the exact upstream [v1.25.0 C headers](ORT-RUN-PROFILE-PROBE.md) with
Git blob hashes `98a716ed30df062799677246888281770becb2c3` (C API) and
`07d9ca19e766dba1765ad7bbf907b845e58499e3` (EP C API). Use a known
trusted generic runtime supporting API 25 or later. Executing a trusted
shared library executes native code; do not load an arbitrary library
or run as root. The test makes no package downloads or installations.

From the repository root:

```sh
HEADERS=/trusted/ort-1.25.0/include/onnxruntime/core/session
test "$(git hash-object "$HEADERS/onnxruntime_c_api.h")" = 98a716ed30df062799677246888281770becb2c3
test "$(git hash-object "$HEADERS/onnxruntime_ep_c_api.h")" = 07d9ca19e766dba1765ad7bbf907b845e58499e3
cc -std=c11 -Wall -Wextra -Werror -pedantic -isystem "$HEADERS" \
    tools/npu-model-port/test_ort_run_lifecycle.c -ldl -o /tmp/ally-native-run-lifecycle
python3 -B tools/npu-model-port/test_ort_run_lifecycle.py \
    --binary /tmp/ally-native-run-lifecycle \
    --trusted-generic-cpu-library /absolute/trusted/libonnxruntime.so
```

The Python driver uses a new private temporary output directory, two
distinct per-run filename prefixes and a 15-second supervisor deadline
per response/exit. Each trace is a bounded regular non-symlink file,
at most 8 MiB, with duplicate JSON keys rejected. The native process
creates one session with session-level profiling disabled, performs two
simple Add runs with different input values and checks exact outputs.
Immediately after each Run returns, while the same session and its run
options are alive, it waits for the parent to acknowledge a complete
trace. The parent requires exactly one completed model_run and one
matching SyntheticAdd kernel interval entirely within it, with CPU
provider evidence. Only then may the worker proceed. The first trace
must remain byte-identical across the second run, and both must remain
unchanged after successful process exit. No profiler/session teardown
is used to establish early finalization.

A success exit 0 has status `neutral_cpu_reference_per_run_lifecycle`,
two trace digests, `same_session=true`,
`verified_before_next_run=true`, and false hardware/streaming flags.
Failure exits nonzero; do not relax an interval, profile or provider
check to get a success. The parser also has negative mutation tests:

```sh
cd tools/npu-model-port
python3 -B -m unittest -v test_ort_run_lifecycle
```

This only checks the **generic ORT CPU reference** API lifecycle. The
future native VitisAI path must separately validate real compiler/session
admission, provider-internal placement, per-run VitisAI events, attributable
XDNA command counters, BF16 quality and latency; it must not use this test's
CPU provider list or fixture parser policy.

## Future native VitisAI API contract (not implemented)

The exact official [ORT v1.25.0 C header](https://github.com/microsoft/onnxruntime/blob/v1.25.0/include/onnxruntime/core/session/onnxruntime_c_api.h)
declares the dedicated API since 1.18:

```c
SessionOptionsAppendExecutionProvider_VitisAI(
    OrtSessionOptions* options,
    const char* const* provider_options_keys,
    const char* const* provider_options_values,
    size_t num_keys);
```

It returns an OrtStatus pointer (null on success), as declared by
ORT_API2_STATUS. Use the actual header, not a copied ABI layout. A non-VitisAI
build returns failure. AMD's [model compilation and deployment guide](https://ryzenai.docs.amd.com/en/latest/modelrun.html)
documents the corresponding C++ VitisAI attachment and provider options.
A real native worker would pass the fresh cache directory/key and
`enable_cache_file_io_in_mem=0`, use the optional BF16 config only when
reviewed, and preserve the strict CPU-assignment-disable flag and fresh
compiler-report checks from the existing Python admission. No CPU EP is
to be attached as fallback. The API25 run profiling test does not qualify
that actual AMD runtime or attachment path.

The generic test establishes neither NPU execution nor the ability to load
the pinned RIFE graph. The original model hash and all production code
remain unchanged.
