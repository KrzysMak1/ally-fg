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

## Optional offline numeric reference on one explicit VAIML trial

If a trusted **independently obtained** FP32 reference already exists, the
single physical qualifier accepts these two additional, paired arguments:

```sh
/trusted/venv/bin/python -B tools/xdna-hardware-evidence/qualify_rife.py \
  --model /trusted/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
  --vaiml-level 2 --fp32-reference /private/rife-reference.bin \
  --fp32-reference-sha256 EXACT_LOWERCASE_64_HEX_SHA256 \
  --output /private/new-reference-comparison.json
```

This explicit developer experiment still needs all the physical target gates
above, including the exact graph assignment API, VitisAI-only execution,
fresh private cache, profiles, positive balanced same-session XDNA counter
deltas, captured device identity matching startup, and unchanged compiler/config
through teardown. A
missing or incompatible reference is rejected before creating the model
session; absence of the real XDNA device is rejected before importing the
vendor runtime or reading either file. The reference does **not** enter
inference, replace it, or enable a fallback. No reference is downloaded or
computed by this tool. The ordinary qualifier and three-level timing
comparison remain unchanged when the new arguments are omitted.

### RIFREF01 reference file contract

The file contains only fixed-width little-endian numeric bytes (never a
pickle, archive, executable, ONNX graph or `.npy` object). Its exact length
is 5,898,484 bytes. Pack fields consecutively without padding or trailing
bytes:

| Offset within header | Value |
|---|---|
| 0..7 | ASCII `RIFREF01` |
| 8..39 | 32 raw bytes of the exact pinned ONNX SHA-256 stated above |
| 40..43 | uint32 height, 256 |
| 44..47 | uint32 width, 384 |
| 48..51 | uint32 record count, 3 |

Each of the three following records (1,966,144 bytes) contains 32 raw bytes
of input `a` SHA-256, 32 raw bytes of input `b` SHA-256, 1,572,864 bytes of
flow `[1,4,256,384]`, and 393,216 bytes of mask `[1,1,256,384]`. Both field
arrays are IEEE-754 FP32, C-contiguous NCHW, little-endian; no channel
reordering or normalization is performed by the comparison. Flow even
channels are bounded by ±383, odd channels by ±255, mask is in [0,1].
All values must be finite. Input-digest bytes are computed on the actual
FP32 little-endian contiguous `[1,3,256,384]` tensors, not on images or
encoded files. The expected three directed pairs in record order are
`(a,b), (b,c), (c,a)`, with the exact existing qualification generator:

```python
import numpy as np
import hashlib

# Input generation/identity only; no model is loaded or executed.
a = np.random.default_rng(422).random((1, 3, 256, 384), dtype=np.float32)
b = np.roll(a, 6, axis=3)
c = np.roll(a, -4, axis=2)
for left, right in ((a,b), (b,c), (c,a)):
    print(*(hashlib.sha256(x.astype('<f4', copy=False).tobytes(order='C')).hexdigest()
            for x in (left,right)))
```

The caller must supply reference fields from their independently trusted
external evidence for those exact inputs/model ABI; the format only binds
bytes and cannot verify that an external implementation used FP32. The
qualifier recomputes input digests from its actual tensors before and after
each measured inference and requires matching reference records. It reads
one fixed-size ordinary non-symlink reference file and checks the caller's
exact SHA-256, not merely its filename or a self-declared hash.

Only this opt-in mode retains a bounded snapshot of each measured pair's
actual fields (at most 60 MiB of field bytes for 32 pairs). The warmup is
validated but excluded from the comparison. Snapshot copying/input hashing
occurs within the overall counter bracket, outside each recorded `Run`
duration; do not directly rank latency against non-reference trials.
Numerical arithmetic occurs after the positive physical counter and strict
compiler/profile gates. Results include each measured run's pair index
(zero-based reference index), exact input and output field digests, and
separate flow/mask absolute-error sample count, max, mean, p50, p95 and p99
(nearest rank) computed in FP64. No raw fields or model contents are written.
The private summary is atomically published only after the remaining
post-teardown checks. There are no quality thresholds or selected winners.

A successful `offline_reference` entry means comparison to supplied bytes,
**not** independently verified reference provenance, BF16 internal precision,
perceptual quality, visible frame generation, or NPU-only attestation.
`bf16_reference_compared`, `hardware_attestation`, `npu_only_verified` and
`live_pipeline_verified` stay false; the added report also explicitly sets
`fp32_reference_provenance_verified=false`, `output_quality_verified=false`
and `thresholds_applied=false`. The development cloud cannot perform this
physical experiment; tests use synthetic fields and neutral mocked session
and evidence only.

### Pack existing reference fields without inference

The optional developer packer accepts exactly three caller-provided raw
little-endian FP32 flow and mask files. It does not import the vendor runtime,
execute an ONNX model, generate reference fields or install anything. First
print the exact input-pair identities from the same qualification generator:

```sh
python3 -B tools/xdna-hardware-evidence/pack_rife_reference.py inputs
```

This works with NumPy alone, no XDNA device. Use the resulting input digests,
the pinned model digest, and the trusted external flow/mask file digests to
assemble a new reference file. For example (replace all digest placeholders
with their independently obtained exact lower-case SHA-256 values):

```sh
python3 -B tools/xdna-hardware-evidence/pack_rife_reference.py pack \
  --model-sha256 dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24 \
  --pair A_SHA B_SHA /private/ab.flow AB_FLOW_SHA /private/ab.mask AB_MASK_SHA \
  --pair B_SHA C_SHA /private/bc.flow BC_FLOW_SHA /private/bc.mask BC_MASK_SHA \
  --pair C_SHA A_SHA /private/ca.flow CA_FLOW_SHA /private/ca.mask CA_MASK_SHA \
  --output /private/new-reference.bin
```

Each `--pair` takes the two input digests, flow path and flow digest, mask
path and mask digest, in that exact order. The three pairs are mandatory
and ordered `(a,b), (b,c), (c,a)`. Each input field must be an ordinary
non-symlink file of the exact fixed byte length in the RIFREF01 contract
above, with exact supplied SHA-256, canonical FP32 little-endian bytes and
finite in-range fields. Use an existing caller-controlled private output
directory. The packer publishes a complete mode-0600 file via atomic
no-replace hardlink, after flushing/fsyncing the temporary file, and prints
its exact SHA-256 as `reference_sha256`. The result can be passed to the
single explicit physical qualifier's `--fp32-reference` and
`--fp32-reference-sha256` arguments. It cannot verify reference provenance,
quality, hardware activity or precision. Never substitute generated zeros
or neutral test data for independently trusted actual reference outputs.
