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

## Explicit BF16 VAIML requested-level comparison (physical target only)

The existing Python VitisAI hardware qualifier now accepts
`--vaiml-level 1`, `2`, or `3`. The level-omitted path is unchanged.
For explicit level only, it requires the graph-assignment API, a fresh
private empty cache, exclusive mode-0600 configuration created from the
same fixed Ryzen AI 1.9 BF16 VAIML schema as the native admission tool,
exact requested configuration bytes before and after the session and
before/after measured runs, and the same strict all-NPU report, assignment,
per-run provider/profile, pinned model and same-session XDNA counter gates.
No CPU/GPU model fallback. Input/output user tensor ABI remains FP32.
The selected driver-bound `1022:17f0` device family is required for this
explicit experiment; it does not uniquely identify the handheld.

After independently establishing the actual ROG Xbox Ally X / Z2 Extreme,
trusted SDK/Python/driver, exact BDF and installed xrt-smi selector, an
explicit local developer may compare all three requested levels with:
Use an existing, caller-controlled private output directory; the path-based
publication is not an isolation boundary against hostile same-UID processes.

```sh
/trusted/venv/bin/python -B tools/xdna-hardware-evidence/compare_vaiml_levels.py \
  --model /trusted/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
  --trial-timeout 1800 --output /private/new-vaiml-comparison.json
```

This launches **three separate Python VitisAI qualification processes**, one
per level, with fresh private caches and independently measured warmup,
compiler/report/profile and balanced attributable XDNA counter activity.
The parent uses the existing unreaped process-group cleanup, bounds trial
wait, rechecks actual BDF/device identity between trials, checks exact
model/config/evidence hashes and validates the child's PID, same-session
counter summary and measured latency before retaining results. It stops on
first missing/failed gate, no retries or partial comparison output. Child
logs are suppressed from the comparison output; run a single explicit
qualifier if developer troubleshooting is needed. A private mode-0600 JSON
with per-level evidence/timing is published only after all three pass, via
a complete same-directory temporary file flushed/fsynced and an atomic
no-replace hardlink; no partial or previous output overwritten. The model/SDK
must already be present; no installer/download, no game/desktop/Steam capture or presentation activation.

This is the existing Python hardware-correlation route, not native private
stream or actual application pipeline performance. Requested config hashes
do not prove SDK honored optimizer levels or that opaque provider operators
never use CPU internally. It reports no winning level and leaves hardware
attestation, NPU-only attestation, BF16 quality comparison and live pipeline
qualification false. Compare latency only on the same actual device,
SDK/driver/TDP settings; independent quality and real-time acceptance are
still required. The development cloud has no device, so only neutral tests
and host-refusal path are exercised here.
