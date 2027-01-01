# Attributable XDNA hardware counter evidence

This is a **read-only, same-user XRT snapshot / correlation tool**, not a
model backend or an NPU-only attestation. It reads actual hardware-context
command counters rather than treating ORT provider registration, aggregate
accelerator load, or a PCI ID as proof of physical computation. The user must
run it on the target ROG Xbox Ally X with the compatible XDNA driver,
XRT/firmware and AMD Ryzen AI runtime. We have no physical XDNA test here.

## Which interface is grounded in upstream source?

AMD's public [AMDXDNA UAPI context query](https://github.com/amd/xdna-driver/blob/main/src/include/uapi/drm_local/amdxdna_accel.h)
defines per-context owner PID, context ID, column allocation, submitted and
completed command counters, and errors. The AMD maintainer describes
[`xrt-smi examine --report aie-partitions`](https://github.com/amd/xdna-driver/issues/323)
as a snapshot of processed inference commands. This is stronger attribution
than a device-wide busy percentage.

The matching upstream XRT source identified during investigation (driver's
submodule commit [157ff0a5](https://github.com/Xilinx/XRT/tree/157ff0a5e0904bc78fbebc210d368782a968bc89))
implements the precise JSON fields in
[ReportAiePartitions.cpp](https://github.com/Xilinx/XRT/blob/157ff0a5e0904bc78fbebc210d368782a968bc89/src/runtime_src/core/tools/common/reports/ReportAiePartitions.cpp).
The [JSON envelope](https://github.com/Xilinx/XRT/blob/157ff0a5e0904bc78fbebc210d368782a968bc89/src/runtime_src/core/tools/common/XBHelpMenus.cpp)
contains one selected PCI device ID and its report:
`devices[].aie_partitions.partitions[].hw_contexts[]` with
`pid`, `context_id`, `command_submissions`, `command_completions`, and
`errors`, among other fields. XRT uses JSON strings for many numeric
values. Missing/unknown schema, counters, foreign BDF, duplicate target
context IDs, or absent target contexts fail closed. No attempt is made to
parse unknown versions or fabricate missing telemetry.

The [examine command implementation](https://github.com/Xilinx/XRT/blob/157ff0a5e0904bc78fbebc210d368782a968bc89/src/runtime_src/core/tools/xbutil2/SubCmdExamine.cpp)
supports the legacy `--format JSON --output ...` selector on format-based
builds, and `--json default --output ...` on newer JSON-based builds.
It requires an output file. The actual AMD Ryzen AI 1.9 packaged XRT
2.26.89 hasn't been run here; inspect the installed help and choose only an
advertised selector. The collector does not try invented CLI options,
silently retry a different ABI, or invoke elevated tracing.

Upstream also contains a firmware event trace utility; its
[examine path](https://github.com/Xilinx/XRT/blob/157ff0a5e0904bc78fbebc210d368782a968bc89/src/runtime_src/core/tools/xbutil2/EventTracing/OO_EventTraceExamine.cpp)
requires administrator privileges, and firmware payload schemas vary.
Enabling trace changes device state and has not been verified on Z2
Extreme. This tool deliberately does not enable it. Per-client DRM fdinfo
engine busy-time is useful on [drivers that expose it](https://github.com/torvalds/linux/blob/master/Documentation/accel/amdxdna/amdnpu.rst);
availability varies and it doesn't prove all operators were offloaded. No
such aggregate/utilization metric is accepted as a substitute for context
command counters.

## On the Ally

Use a normal user shell on the **host**, with `xrt-smi` from the matched
vendor installation on PATH. First run the XDNA host/runtime preflight and
official vendor validation (see [runtime preparation](../xdna-cachyos-runtime)).
Then run:

```sh
xrt-smi examine
xrt-smi examine --help
```

Record the exact PCI BDF of the AMD XDNA device and the installed SDK/XRT,
firmware and kernel. The baseline report may have no contexts until an
inference session is created. If your help lists `--format`, use
`--abi format`; if it lists `--json` instead, use `--abi json`. If neither
is available, or if `aie-partitions` is unsupported, the evidence is
unavailable. Don't fall back to a general utilization number or run as root
to overcome absent telemetry. Driver/firmware/XRT versions must align.

### Reproducible RIFE midpoint workload

This uses the existing [strict model admission probe](../npu-model-port) in
the verified AMD environment, not the generic CPU ORT used for offline export.
The example is intentionally interactive so both snapshots occur while the
same process and hardware contexts are alive. Do not execute it until the
provider/SDK and model are trusted. Use a single test model/session in the
process and no unrelated workloads in that process.

In terminal A, from the repository root, enter the vendor Python REPL:

```sh
/path/to/vendor/venv/bin/python -i
```

Then enter these lines:

```python
import sys, os, time, numpy as np, json
from pathlib import Path
sys.path.insert(0, "tools/npu-model-port")
import probe
session = probe.create_session("/path/to/lite.onnx")
a = np.random.default_rng(422).random((1, 3, 256, 384), dtype=np.float32)
b = np.roll(a, 6, axis=3)
flow, mask = session.run(None, {"a": a, "b": b})  # warm up context
assert flow.shape == (1, 4, 256, 384) and mask.shape == (1, 1, 256, 384)
assert np.isfinite(flow).all() and np.isfinite(mask).all()
assert 0 <= mask.min() <= mask.max() <= 1
print("PID", os.getpid())
```

Leave this REPL open. In terminal B, use the actual BDF and PID from the
output. Choose the supported ABI. Pick **new** local output filenames.

```sh
python3 tools/xdna-hardware-evidence/evidence.py capture \
  --bdf YOUR_BDF --pid YOUR_PID --abi format --output before.json
```

Use `--abi json` instead if that was the advertised selector. Now back in
terminal A run only the model's real NPU inference repeatedly, not a separate
GEMM validation or unrelated workload:

```python
start = time.monotonic_ns()
for _ in range(32):
    flow, mask = session.run(None, {"a": a, "b": b})
    assert np.isfinite(flow).all() and np.isfinite(mask).all()
    assert 0 <= mask.min() <= mask.max() <= 1

end = time.monotonic_ns()
print("WORKLOAD", start, end)
p = Path(session.end_profiling())
print("PROFILE", p, "VitisAI events", probe.check_profile(json.loads(p.read_text())))
```

Leave the session alive. In terminal B, take the second snapshot with the
same selector and enter the actual workload timestamps:

```sh
python3 tools/xdna-hardware-evidence/evidence.py capture \
  --bdf YOUR_BDF --pid YOUR_PID --abi format --output after.json

python3 tools/xdna-hardware-evidence/evidence.py compare before.json after.json \
  --workload-start-ns ACTUAL_START --workload-end-ns ACTUAL_END
```

Only after both snapshots may terminal A exit. If using a future container
experiment, the observer must see the **host PID** and the same host monotonic
clock domain; do not compare namespaced PIDs blindly. For an original DualPyr
three-session smoke, create and warm all three approved EP contexts in one
controlled process, bracket repeated execution of the actual encoder/coarse/
refinement chain, and keep all sessions alive. Do not substitute RIFE
evidence for DualPyr.

The collector samples process start ticks and boot ID, checks same-user
ownership and actual sysfs BDF/vendor/driver, bounds both XRT commands (10s help, 30s report), caps help output at 1 MiB and JSON parsing at 8 MiB, discards report stdout/stderr, hashes
the ephemeral raw JSON and retains only target PID context rows. The vendor
report may contain unrelated process names; the full raw report is discarded
locally rather than saved or uploaded. Output files use O_EXCL and mode 0600.
If independent reviewers need full raw XRT evidence, save raw reports yourself
locally and inspect/redact any unrelated details before sharing. A manually
provided file or digest is not independently authenticated.

The comparison accepts only regular input files (one nonblocking descriptor checked with fstat), rejects duplicate JSON keys without echoing their names, and rejects unknown identity fields rather than echoing them from supplied JSON. It requires bracketed monotonic times, same boot/PID/start ticks/
PCI/selector/origin and unchanged context/partition set, zero reported errors,
balanced baseline and completion/submission deltas, and at least one completed
command. It reports **correlated counter activity**, not a count of individual
model inferences or a statement that every command was this model's math.
An idle baseline and controlled single-model process are crucial; any other
work inside the target PID or outside the recorded interval reduces confidence.
If contexts disappear or counters reset, repeat with a persistent session, not
fabricated data. Some in-tree driver/firmware builds do not implement optional
telemetry; unresolved evidence is a legitimate blocker, not evidence that
the model is using CPU or that the NPU is absent.

## Final admission remains separate and stricter

In addition to attributable command-counter activity, require all of:

- Exact deployed model archive/ONNX/EP context hashes, vendor stack versions
  and the physically selected XDNA device.
- Strict ORT provider profiling and no ORT CPU EP fallback as enforced by the
  existing probe, plus AMD compiler assignment logs showing **no internal
  CPU partition** (the EP itself can handle CPU nodes). Ryzen AI
  [AI Analyzer](https://ryzenai.docs.amd.com/en/latest/ai_analyzer.html) can
  supply partition and NPU profiling artifacts when supported.
- Actual BF16 flow/mask output against independent reference data and
  sustained warm latency below the chosen generation deadline.
- Real GPU rendering, display/presentation and game capture remain separate
  qualifications.

This utility never sets `npu_only_verified` or `hardware_attestation` true.
Even `correlated_counter_activity` cannot authenticate manually supplied
logs. Synthetic fixtures are explicitly tagged and return
`fixture_consistent`, never hardware evidence. No CPU/GPU model fallback.

Tests are standard library only and use synthetic reports, no hardware:

```sh
python3 -B -m unittest discover -s tools/xdna-hardware-evidence -v
```
