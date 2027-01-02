# Practical-RIFE 4.22 lite midpoint for AMD XDNA

Offline candidate for a separate renderer. No app or model dispatch changes.
The [official release table](https://github.com/hzwer/Practical-RIFE/blob/main/README.md)
explicitly applies the project's [MIT license](https://github.com/hzwer/Practical-RIFE/blob/main/LICENSE)
to model downloads. Save the original [4.22 lite ZIP](https://drive.google.com/file/d/1Smy6gY7BkS_RzCjPCbMEy-TsX8Ma5B0R/view?usp=sharing)
locally as lite.zip. Keep upstream notices. No weights or upstream files are included.
The exporter checks the observed archive SHA-256 before executing the reviewed
train_log/IFNet_HDv3.py and loading flownet.pkl with weights_only=True.
This digest pins the retrieved bytes, with no independent publisher signature.
Only the unused teacher and caltime parameters are excluded. The external
[warp](https://github.com/hzwer/Practical-RIFE/blob/main/model/warplayer.py)
is implemented with a constant grid for the fixed dimensions.

## Offline validation

From this directory on Linux with Python 3.12 run

```sh
python3.12 -m venv .venv
.venv/bin/pip install torch==2.8.0+cpu --extra-index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install numpy==2.2.6 onnx==1.19.1 onnxruntime==1.23.2
.venv/bin/python export.py lite.zip lite.onnx
```

The output path must be new. This writes FP32 opset 17 for AMD BF16 compilation.
LeakyReLU becomes max(x,0.2*x). Constants become initializers. The exporter
checks ONNX, names, shapes, operator inventory and CPU reference agreement
against the original network on shifted noise, identity and reverse shift.
CPU ORT is confined to this offline test. Observed maximum absolute errors
were 0.000101 pixels, 0.000872 mask and 0.000299 RGB (rounded up).
Observed graph SHA-256 was dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24.
These checks do not establish BF16 quality, game performance or NPU placement.

For an already exported trusted local file, the [read-only artifact verifier](MODEL-ARTIFACT.md)
checks the exact graph identity and static metadata without importing ONNX
Runtime, PyTorch or executing the model. This does not qualify AMD placement.

## Renderer contract

All tensors are float32 NCHW with batch 1, height 256 and width 384.
Inputs a and b are chronological RGB in [0,1] resized to the model grid.
The model uses t=0.5 and scales 8,4,2,1. Output flow contains four
backward gather offsets in grid pixels (Ax, Ay, Bx, By). Output mask is
one channel, already sigmoid. At grid point p the upstream image is

    mask * sample(a,p+flow.xy) + (1-mask) * sample(b,p+flow.zw)

Use bilinear border clamp with aligned corners. There is no final residual.
For aligned-corner native composition interpolate both fields and multiply
each offset pair by ((width-1)/383,(height-1)/255) before gathering from
the original frames. Native composition needs separate visual validation.
Do not apply DualPyr half-flow or logit processing, or bind to its ABI.

## Hardware gate: compile and qualify using AMD's Linux SDK

Use a separate matching AMD Ryzen AI 1.9 Python 3.12 environment with
VitisAI EP on [STX/KRK or newer](https://ryzenai.docs.amd.com/en/latest/modelrun.html).
See [CachyOS runtime preparation](../xdna-cachyos-runtime) for prerequisites
and the distinction between the AMD-supported Ubuntu userspace and the
experimental native Arch or container route. The offline CPU ORT from
export validation must not be used here.

AMD's [loading models](https://ryzenai.docs.amd.com/en/latest/modelrun.html#loading-models)
guide describes compilation during creation of an ORT InferenceSession
with the VitisAI provider; this workflow does not need a separate compiler
executable or an INT8 quantizer. FP32 ONNX is the input to the BF16 path.
The [optional BF16 compiler configuration](https://ryzenai.docs.amd.com/en/latest/modelrun.html#config-file-options)
defaults to VAIML, optimization level 1 and automatic data layout. This
adapter uses that SDK default; it does not supply an arbitrary custom
configuration, INT8 `target=X2`, or a Windows EP context.

Use the actual qualification helper directly from the repository root
on the target, with the trusted local AMD SDK activated, XRT on PATH
and a verified hardware PCI BDF:

```sh
export XLNX_ONNX_EP_REPORT_FILE=vitisai_ep_report.json
/path/to/vendor/venv/bin/python tools/xdna-hardware-evidence/qualify_rife.py \
  --model /path/to/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
  --output rife-xdna-summary.json
```

Use `--abi json` instead if that selector is advertised by the installed
`xrt-smi examine --help`. See [qualification instructions](../xdna-hardware-evidence/QUALIFY-RIFE.md)
for time/memory bounds and physical XDNA evidence. This is explicit,
local developer execution, not a dry run or a game launcher.

The helper reuses `midpoint.admit()`: it verifies the exact exported
ONNX bytes and creates the VitisAI session with a new temporary cache
directory, `cache_key=rife422`, and `enable_cache_file_io_in_mem=0`.
It requests only VitisAI and disables CPU assignment, constructor retry,
model-supplied configuration and inference retry. The compiler's
[operator assignment report](https://ryzenai.docs.amd.com/en/latest/modelrun.html#operator-assignment-report)
is generated in that fresh cache via the filename environment variable
and checked before the first inference. It requires positive total
node counts, all assigned to the NPU, no CPU or VITIS_EP_CPU nodes.
The exact report digest is checked again after the measured runs. No
imported report, reused cache or external EPContext is accepted as
fresh admission; temporary compiler and profiling files are removed.

The [operator table](https://ryzenai.docs.amd.com/en/latest/ops_support.html)
indicates broad BF16 coverage only. Check compiler diagnostics for the
12 border GridSample nodes, CRD DepthToSpace, Resize and ConvTranspose
if compilation refuses all-NPU placement. Do not select CPU/GPU
inference to work around an unsupported operator. The qualified path
requires exclusive per-run VitisAI profiling and attributable XDNA
hardware command deltas. A compiler report and profile cannot prove
every internal operation physically ran on NPU. The saved summary
does not qualify BF16 numerical accuracy, game latency/quality or live
presentation. Any missing or mixed evidence means interpolation remains
disabled.

The original `probe.py` is only a provider/profile diagnostic: it
does not check the pinned model digest, fresh compiler report or XDNA
context counters. Do not use it as an admission test. Run
`python -m unittest -v test_probe` with ORT 1.23.2 for its mock tests
without loading weights. The qualification helper has separate
[synthetic tests](../xdna-hardware-evidence/QUALIFY-RIFE.md#one-command-rife-midpoint-hardware-qualification).

AMD's [cache guidance](https://ryzenai.docs.amd.com/en/latest/modelrun.html#vitisai-ep-cache)
requires avoiding reuse across VitisAI/driver changes. No deployment
cache or EPContext is published by this workflow; a future persistent
cache must bind the graph, compiler/configuration, provider, driver,
firmware and hardware target and have separate reload validation.
No physical compilation or inference was completed in development
without the actual vendor runtime and hardware.

## Streaming gate (not implemented)

[RQ01](RQ01.md) holds a bounded batch until the ORT session profile has
finished and the worker exits successfully. It cannot provide a truthful
per-pair streaming response just by keeping the Python session alive:
`end_profiling()` finalizes the session trace. Do not release unverified
results or use a previously verified pair as evidence for another pair.

Upstream ORT [1.23.2 run options](https://github.com/microsoft/onnxruntime/blob/v1.23.2/include/onnxruntime/core/framework/run_options.h)
do not expose run-level profiling. The [ORT C API](https://github.com/microsoft/onnxruntime/blob/v1.32.0/include/onnxruntime/core/session/onnxruntime_c_api.h)
documents `RunOptionsEnableProfiling` since 1.25, and the
[1.32.0 session implementation](https://github.com/microsoft/onnxruntime/blob/v1.32.0/onnxruntime/core/session/inference_session.cc)
finalizes each requested run's trace when session-level profiling is
disabled. The locally inspected generic ORT 1.32.0 Python `RunOptions`
had no such profiling methods or properties. Its providers were CPU and
Azure, not VitisAI. This is not a test of the actual AMD vendor runtime.

A future separate streaming worker requires a matching AMD vendor
runtime with a verified per-run profiling interface (possibly its C API
at 1.25 or newer, if that build genuinely exposes it). It must admit the
pinned RIFE graph and fresh all-NPU compiler report before accepting
input, retain one bounded session, correlate each request to a distinct
profile with exactly one completed model run and exclusive VitisAI kernel
events, and discard output on missing evidence, report changes or deadline
failure. Keep the two source IDs and geometry in every reply; the parent
must bound its queue and terminate an unresponsive worker. This protocol
must remain distinct from the original DualPyr AFGP ABI. Physical XDNA,
BF16 quality and performance qualification also remain mandatory.
No streaming activation or CPU/GPU model fallback is provided.
