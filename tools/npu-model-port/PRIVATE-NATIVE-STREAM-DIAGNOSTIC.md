# Private native synthetic stream qualification (no renderer authority)

This is the separate, developer-only native **synthetic diagnostic**
boundary, not a production stream launcher. It reuses the reviewed
native SDK manifest gate, private admission-only owner, native
`--stream-trusted-vitisai-only` branch, SC01/SA01/RS01/RA01 controls,
per-run profile parser and XDNA context counter comparison. Source
base `dbb525a`. No public CLI or compositor/FFI production activation;
no actual vendor model was run here.

## Two explicitly different gates

* **Production remains HOLD.** `_production_streaming_hold` refuses
  before any model read/GO/output. No callable accepts a prior
  process's summary, caller-supplied snapshot/boolean, synthetic
  evidence or report as production authority. A real same-session
  native counter bracket inherently requires a native session and
  controlled workload; a separate Python ORT session's context
  evidence cannot authorize a different native PID.
* The private `_launch_private_stream_diagnostic` entry is only an
  explicit trusted local **synthetic workload**, to collect evidence
  for that exact native process/session on real hardware later. It
  does not deliver fields, display frames or enable a renderer, even
  if counter correlation succeeds. Missing SDK/target/tool capability
  refuses before the native session launch. Missing same-session
  contexts after warmup, mixed profiles, stale identity or no positive
  balanced counters fails the entire diagnostic; no successful summary.
  We have not executed this actual vendor path or established physical
  XDNA evidence.

## Prerequisites and exact ownership

The caller supplies explicit absolute independently trusted local SDK
manifest and exact pinned model path, expected BDF matching manifest,
explicit XRT counter tool path and SHA256, exact advertised `format`
or `json` ABI, 1..16 measured pairs and bounded compile timeout.
No discovery/download/installation, no unrelated PID or manual
snapshot input. An optional explicit `level=1`, `2` or `3` keyword on the
private `_launch_private_stream_diagnostic` call now drives the actual
native BF16 VAIML config option for this same-session counter test;
omission keeps the original default native argv, endpoint shape and
summary. No public launcher is added. Both independently started
native and supervisor processes receive the identical exact level token.
The supervisor consumes the native VAIML marker before READY and checks
the fixed requested config bytes before model read, model send and GO.
The config is independently checked before each Run, before native ACK,
before/after tentative RS and before RA commit, before SA status and
terminal teardown. The outer controller also checks the exact requested
bytes independently at admission, before/after each pair and final
recheck; a mismatch fails closed and retires the owned groups. The
optional summary includes requested level and config SHA-256 only,
with `compiler_options_effective_verified=false`: config equality cannot
prove the provider honored the requested options. See [VAIML](VAIML-LEVELS.md). The reviewed native_stream artifact must be the actual
trusted build of this repository's native host. Manifest SHA equality
is not publisher authentication and cannot establish transitive
loaded-library equivalence.

The SDK gate runs the native API25/VitisAI probe first (generic
refusal before device/Python/model), checks exact single bound current
AMD 1022:17f0 XDNA BDF/node, isolated lexical CPython3.12 VitisAI probe,
and retains/revalidates all exact file pins and device association.
The resolved executable counter tool must be inside the explicit XRT
root/search directories and match the pinned identity/hash. Under the
same allowlisted environment, query its actual help for the selected
ABI and run one read-only actual `aie-partitions` report on the
exact target BDF **before launch**. Require known JSON schema and
selected PCI report shape; empty contexts are allowed before a
session, not counted as evidence. No guessed ABI or aggregate load
fallback.

The outer trusted owner creates all seven anonymous private pipes,
directly starts the actual pinned native stream host and independently
the pinned lexical isolated Python supervisor (separate groups), and
keeps both exact direct leader leases. The supervisor receives only
the seven opposite endpoints (no PID authority); its standard streams
are null, unused parent copies close. It inherits the explicit SDK
environment only, validates its actual pinned Python/extension and
counter/SDK/device snapshot. A reject-only optional admission callback
revalidates exact pins/tool/device at native READY before model read,
again after model read before sending bytes, and after the strict
compiler report immediately before GO. Controller cancellation is
checked at those same boundaries. Existing default admission APIs
remain compatible, and admission-only `stop` mode is unchanged.

## Same native session bracket

1. Outer independently rechecks SA01 ADMITTED against actual cache
   compiler report. The native PID/start ticks/boot ID come only from
   its own direct live native leader; WNOWAIT must still indicate that
   leader has not exited. No PID supplied by a caller or worker.
2. Run one bounded deterministic synthetic reduced pair to warm the
   context (not motion estimation, no game pixels). Use exact SC01
   request with native immutable PairKey and fixed normalized planar
   FP32 arrays. Single-threaded bounded duplex poll writes SC01 while
   draining unaccepted RS01. Check RS header before fixed payload;
   accept actual distinct RA01, then exact corroborating SA01 and
   independently re-read that pair's strict profile and compiler
   report. All field bytes are discarded inside the private diagnostic,
   never returned or forwarded to any renderer. Only their digest and
   profile digest remain in private metadata.
3. With the **same native live session** idle after warmup, take
   balanced baseline XRT context snapshot. Run 1..16 measured
   synthetic pairs (at most 17 total), then collect after-snapshot
   before another request or FINISH/teardown. Use the exact pinned
   resolved counter executable and selected ABI under the explicit SDK
   environment, timeout and bounded nofollow raw report read inside
   a private temporary directory. Re-read process/device/tool/pins
   before/after; filter target context rows using existing
   `evidence.contexts`. Other PIDs are never retained/output, raw
   JSON is discarded. Existing native ACK ends each run's strict
   per-run profile; after-capture occurs after ACK while the same
   native session is still alive and idle (not a pre-ACK trace).
   If a context disappears/resets at ACK, refuse; never reconstruct
   missing telemetry.
4. Existing `verify_snapshot/compare` require
   local_xrt_snapshot origin, exact native PID/start ticks/boot/BDF and
   selector, stable context set/partition, error-free balanced
   baseline, positive balanced submitted/completed deltas and exact
   monotonic workload bracket. No previous-session or caller/manual
   counter records accepted. All compiler and per-run profiles remain
   unchanged. Pair round-trip timings include transport and validation,
   not isolated hardware Run timing. Counter queries have a conservative
   20-second cap and 25-second window after observed PUBLISHED so they
   cannot intentionally hold the supervisor past its 30-second idle
   deadline. Slower local reporting or artifact rehash is a HOLD.
5. Exact FINISH for last pair with new deadline and actual request EOF,
   matching terminal SA01 chain plus status/RS/RA EOF; then require both
   exact direct leader exits zero (WNOWAIT), retire groups before reap,
   independently re-read all recorded profile digests and compiler
   report, SDK/device/tool pins. On any failure generation cancellation
   closes private channels, both directly owned groups are retired,
   and any failed cleanup retains exact owner/cache for explicit retry.
   Successful result is summary metadata only.

Even a successful summary explicitly reports hardware_verified,
npu_only_verified, hardware_attestation, bf16_reference_compared,
streaming_qualified and live_pipeline_verified **false**. Correlated
XDNA commands + exclusive compiler/profile evidence do not independently
attest every operator, actual BF16 numerical accuracy or sustained
deadline/latency. Real physical target counter capability, vendor
descendant non-escape/runtime equivalence and compositor/presentation
qualification remain separate mandatory HOLD gates. No CPU/GPU model
fallback.

## Tests

```sh
cd tools/npu-model-port
python3 -B -m unittest -v test_private_native_stream_diagnostic test_supervisor_control test_rife_verified_stream test_native_rife_stream
```

Actual neutral Python native wire peer and separate Python supervisor
use all seven real private pipes, actual SC/RS/RA/SA protocol, strict
compiler and per-run profile parser on synthetic files, synthetic model
bytes and known candidate fields only. Two pairs complete returning
no field output, exact terminal EOF/leader exit and owner cleanup.
A neutral diagnostic fails after warmup when its synthetic empty
counter report has no owned context, and retires both groups without
summary. Other tests prove production refuses before model/GO,
generic or missing/foreign-BDF counter capability refuses before
launch, pinned XRT tool/ABI preflight, reject-only hook at all three
admission boundaries, no reuse of other PID/context/synthetic
counter evidence, and deterministic normalized input size. A positive
capture fixture uses a real owned direct child PID, mocked read-only XRT
query with a valid local-shaped report, both advertised selectors, exact
query argv/environment, bounded report parsing and foreign-context
filtering before verify_snapshot. A separate complete outer-launch
fixture uses the actual seven-pipe neutral peer, real owned native PID,
warmup + two measured pairs and mocked balanced positive context
reports; it reaches final summary/terminal retirement with all hardware
and streaming flags false and no field bytes exposed. These counter
reports and comparator arithmetic are explicitly synthetic;
it never mints hardware or streaming authority. No actual model/AMD
Run, GPU/NPU device query, or physical ROG test is performed.

Additional neutral level tests exercise actual seven-pipe transport with
explicit level and default, the full mocked-counter bracket at level 2,
invalid/mismatched level and configuration mutation before next pair or
while a native Run response is pending (no accepted publication).
With the official API25 headers a fresh strict native C build was also
invoked against the trusted local generic CPU-only ORT library at level 2:
exit 1, VitisAI unavailable/ambiguous, no READY/VAIML output, config file
or model access. This is provider refusal, not model execution.

### Optional same-session offline RIFREF01 numeric comparison

The private call also accepts `reference_path=Path("/absolute/reference.rifref01")`
and `reference_sha256="<independently obtained lowercase SHA-256>"` together
with explicit `level=1`, `2` or `3`. This is not a public launcher. Both
options are required; the SDK/device gate still precedes reference loading,
and an invalid reference fails before native process creation/model admission.
The existing reference-free path keeps its original local input patterns and
summary. No additional inference or CPU/GPU model path is added.

The optional mode uses the exact Python qualifier's shared seed-422 FP32
NCHW inputs: A, B=roll(A,+6,x), C=roll(A,-4,y). The RIFREF01 reader admits
only the pinned graph, exact fixed extent, hash, and three directed input
pairs A→B, B→C and C→A. A→B is warmup, followed by the existing number
of measured cyclic pairs; even one measured pair performs only two runs.
Actual immutable request byte hashes are checked against the reference before
transport. After verified RS01/RA01/SA01, independent per-run VitisAI profile
and unchanged compiler/config checks, the measured flow is losslessly
reordered from transport HWC to canonical NCHW and the mask retained
unchanged. At most sixteen measured results are temporarily retained (30 MiB
of canonical field bytes); warmup fields are excluded. The comparison is
performed only after the actual same-process XRT counter bracket, FINISH,
both clean exits, and post-teardown report/profile/config/SDK/tool checks.
Those checks run again before removing the cache; failure returns no
successful summary, and cancellation clears retained fields.

`offline_reference` contains only per-pair hashes and absolute error
statistics from the shared reference comparator. No raw fields or renderer
submission are returned. The supplied offline reference is not independently
proven to originate from the FP32 graph: `fp32_reference_provenance_verified`,
`output_quality_verified`, `bf16_reference_compared`, and all hardware/live
qualification flags remain false. No thresholds are applied. This is not
proof of effective BF16 options or physical NPU execution.

Neutral private wire tests check exact seed-422 input hashes at the actual
native fixture reader, nonuniform output lanes/order, both two- and one-pair
measured modes, missing/mismatched reference options before spawn, and refusal
without comparison on absent counter delta. All fixtures are local synthetic
bytes, not trained graph execution or actual XDNA queries.
