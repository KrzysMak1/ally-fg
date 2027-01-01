# Opt-in XDNA midpoint qualification

This bounded adapter compiles the reviewed 384×256 FP32 export with the
AMD BF16 path. It has no playback hook. Use a trusted local model matching
the SHA-256 in midpoint.py. A new export with different bytes requires
review before changing the pin.

## Linux target

Follow [AMD Ryzen AI 1.9 Linux installation](https://ryzenai.docs.amd.com/en/latest/linux.html)
on a supported STX/KRK or newer target with Ubuntu 24.04, Python 3.12,
AMD XRT NPU packages, amdxdna and the matching Ryzen AI virtual environment.
Use the vendor ORT in that environment. Set TARGET_PATH to the installation
parent containing venv. From tools/npu-model-port in bash run

```bash
set -e
source /opt/xilinx/xrt/setup.sh
xrt-smi examine
source "${TARGET_PATH:?}/venv/bin/activate"
export LD_LIBRARY_PATH="/lib/x86_64-linux-gnu:${RYZEN_AI_INSTALLATION_PATH:?}/onnxruntime/lib/${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
export XLNX_ONNX_EP_REPORT_FILE=vitisai_ep_report.json
python -m unittest -v test_midpoint test_probe
python midpoint.py lite.onnx < pair.af01
```

Confirm the expected NPU in xrt-smi before continuing. AMD's
[BF16 and operator assignment instructions](https://ryzenai.docs.amd.com/en/latest/modelrun.html)
make config_file optional. The adapter uses default VAIML BF16 configuration,
no INT8 overlay, enable_cache_file_io_in_mem=0 and a fresh private cache
with key rife422. The compiler must produce one report under that cache
before inference. Its deviceStat must show positive all=NPU with no CPU or
VITIS_EP_CPU work. Missing or changed report formats stop the run. ORT CPU
assignment and retries are disabled. Recorded ORT groups must be exclusively
VitisAI when the runtime exposes the query. Older bindings rely on strict
session creation plus the mandatory AMD report. Profiled kernels must all
identify VitisAI. Temporary compiler and profile files are discarded.

A successful call only qualifies the software checks. Require independent
XDNA activity attributable to this run, BF16 quality comparison and latency
measurements before any live use. The cloud ORT lacked VitisAI, so actual
compiler report generation, partitioning and hardware execution remain
unverified. The adapter buffers results until profiling finishes, so it is
for qualification only.

## Sequential pairs

Use `python midpoint.py lite.onnx --pairs 8 < nine-frames.af01` or call
`midpoint.midpoints(model_path, stream, count)` with 1..32 pairs. Supply
exactly count+1 consecutive frames followed by EOF. Each call creates one
private session, compiles and checks assignment once, then runs adjacent
pairs (A,B), (B,C), etc. Each frame is resized once. The initial geometry
must hold throughout and the gap limit applies between neighbors. A new
call starts fresh even after an error.

One final ORT profile must contain exactly count nonoverlapping model_run
intervals with positive durations and at least one VitisAI kernel fully
inside each interval. Missing or ambiguous evidence, invalid fields and
stream failures reject the entire batch. No early results are emitted.
The returned tuple holds up to 60 MiB of motion arrays. Report and profile
files are each capped at 16 MiB. Unsupported trace formats fail closed.

## In-process contract

Pass a buffered binary stream containing exactly two packed AF01RGBA
records ending in EOF to `midpoint.midpoint(model_path, stream)`.
Each little-endian header contains magic (8 bytes), width, height, stride,
payload size (four uint32), and PTS ns (uint64). Dimensions must match,
2..4096 with at most 32 MiB per frame. The PTS gap must be 2 ns to 250 ms.
The caller retains its native frames. Host prep ignores alpha, resizes RGB
with aligned-corner bilinear sampling and normalizes to [0,1]. Only the
reduced pair enters the model. CLI output contains metadata only.

MotionV1 version `allyfg.rife422.midpoint.v1` carries width, height, a_ns,
b_ns, floor midpoint pts_ns and two read-only C-contiguous float32 arrays.
Bind only to the matching original pair. Flow [1,4,256,384] holds backward
Ax, Ay, Bx, By offsets. Reject magnitudes over one grid span per axis
(383 horizontal, 255 vertical), a conservative adapter policy. Mask
[1,1,256,384] holds the sigmoid A weight in [0,1]. For native pixel p,
bilinearly sample both fields at p / s with s=((width-1)/383,(height-1)/255).
Gather A at p+s*flow.xy and B at p+s*flow.zw with bilinear border clamp.
Blend mask*A+(1-mask)*B. No DualPyr conversion or additional sigmoid.
The adapter writes no frames or fields and performs no GPU inference.
