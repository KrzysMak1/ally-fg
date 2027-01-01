# One-command RIFE midpoint hardware qualification

Run only on the real Ally X with the compatible AMD XDNA stack and a trusted
local Practical-RIFE 4.22 lite ONNX exported by
[the existing exporter](../npu-model-port). This is a developer qualification
workload, not live frame generation; no display, game capture, or model
downloads are involved.

First check the actual XDNA BDF with the vendor `xrt-smi examine` and which
JSON selector its installed `examine --help` advertises. See
[README](README.md) for the exact XRT context-counter interface and limitations.
From a normal user shell with the matching vendor XRT environment on PATH,
run from the repository root:

```sh
/path/to/vendor/venv/bin/python tools/xdna-hardware-evidence/qualify_rife.py \
  --model /path/to/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
  --output rife-xdna-summary.json
```

Use `--abi json` instead if that is the supported selector. The output must
be a new file. The script sets the AMD compiler report filename in its child
process environment if it was not already specified, and refuses a different
filename. Compiler state and ORT profiling are kept in a fresh temporary
directory for each attempt, so the existing strict admission compiles only
once per test. Compilation can take substantial time and memory. If desired,
use your own explicit process supervisor (e.g. `timeout -k 15s 30m ...`);
the model's native compiler/run is not internally proven to have a wall-clock
deadline. The XRT snapshot commands have their own bounded timeouts. Never
treat an interrupted result as success.

The script requires a driver-bound AMD XDNA device and trusted local XRT
before importing the vendor runtime or reading the model. The inherited
midpoint admission checks the exact pinned ONNX digest
`dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`,
disables ORT CPU EP assignment and retry and model-supplied configuration,
requests VitisAI, checks one fresh AMD `deviceStat` compiler report for
`all == NPU > 0` and no CPU or VITIS_EP_CPU nodes before first inference,
and validates the fixed tensor ABI.

It then uses the **same live process and session** for one warmup, a balanced
baseline XRT snapshot, 1..32 measured midpoint pairs of deterministic
synthetic RGB inputs, a second XRT snapshot and per-run ORT profiling. The
session stays alive through both snapshots. Each output is validated using
the existing midpoint field bounds. The measured bracket requires positive,
balanced submitted/completed XDNA command deltas on the same PID/start identity,
BDF and contexts; no errors, resets or ambiguous context changes. The compiler
report is re-read and must be unchanged. Every warmup and measured model-run
window must contain exclusively VitisAI kernel events. Missing XRT context
counters, compiler report evidence, or strict profile evidence is a HOLD, not
a CPU/GPU fallback. The output is written mode 0600 only after all checks.

The output includes model/record digests, compiler counts, context deltas,
monotonic bracket, and measured model invocation latency. It never includes
model contents, pixels, tensors, raw AMD compiler logs or unrelated PID names.
Vendor runtime logs may still appear in the terminal during model creation;
keep them private if they contain local paths. The temporary artifacts are
not persisted by this helper.

No device or model was executed in the development cloud. The local summary
contains `npu_only_verified=false`, `hardware_attestation=false`,
`bf16_reference_compared=false`, and `live_pipeline_verified=false` even
if all checks succeed. The counters and compiler/profile evidence are strong
corroboration of this model's physical XDNA activity, not independent
attestation of every internal operator. BF16 numerical accuracy against
offline reference, sustained real-time deadline, rendering, presentation,
and device/game acceptance remain separate mandatory gates. The synthetic
pairs are a repeatable qualification workload, not optical quality testing.

Tests use only mock sessions and synthetic evidence without vendor runtime,
model weights or hardware:

```sh
python3 -B -m unittest discover -s tools/xdna-hardware-evidence -v
```
