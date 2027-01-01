# Private pinned native admission-only launch (not production streaming)

This source endpoint combines the exact native SDK environment gate
published at `974d0f9f3a09596a5fdb248e8fe73ab71ce2c687`
(`tools/xdna-cachyos-runtime/native_env.py`) with the existing native
RIFE C admission **only** branch. The current reviewed source base is
`6eec948`. There is no supported public CLI, no production service or
compositor caller, no frame transport, GO, Run, motion fallback or
activation. Actual vendor code may execute only when a trusted future
local caller explicitly invokes this private admission diagnostic with
real independently trusted inputs and passes every local gate. We have
not run it on an actual vendor stack or physical NPU.

## Launch schema and trust boundary

A future trusted outer owner would call the private
`_launch_admission_only(manifest, model, expected_bdf, compile_timeout)`
with explicit absolute trusted local SDK manifest and model path,
independently expected BDF (must exactly match manifest) and a bounded
1..3600 second compilation timeout. No path is discovered or fetched;
no package installation or source/model download. The model path is
validated lexically only until native READY.

The existing [native environment schema](../xdna-cachyos-runtime/NATIVE-ENV.md)
is unchanged. The caller must independently verify artifact provenance,
including the exact reviewed native probe and native stream host builds;
SHA equality to caller pins is not publisher authentication. Trusted
SDK/repository paths and dependencies must not be concurrently mutated
or contain malicious code. This is not a sandbox.

1. Normal Linux x86_64 non-root user (real/effective UID equal),
   exclusive child reaping, no SIGCHLD auto-ignore. Load the exact
   manifest/roots/lists/eight role pins. Run the pinned native API25
   probe in the exact allowlisted environment; registered VitisAI and
   callable profiling surface must pass before any accelerator
   association, Python import, native session launch or model read.
   Generic CPU-only ORT is refused even when API25 exists.
2. Require the exact single expected 1022:17f0 amdxdna bound BDF/accel
   node, character node accessibility and current sysfs major/minor.
   Run the pinned lexical isolated CPython 3.12 VitisAI probe and exact
   version/extension checks. Retain the complete manifest/pin identity
   tuple and device association; hash a canonical private snapshot,
   re-read all pins and current device identity after probes and
   immediately before the native launch. The snapshot is correlation,
   not a reusable launch ticket.
3. Create one fresh owner-only cache, two independent directly owned
   process groups, and private native stdin/stdout plus an atomic
   status pipe. Native executable is the manifest-pinned
   **native_stream** host, which supports the distinct
   `--admit-trusted-vitisai-only` branch in reviewed C source. Pass
   exactly the resolved pinned native ORT library and private cache.
   No streaming mode, no GO and no Run. The intermediary is the
   manifest-pinned **lexical** venv Python with -I -B and the exact
   repository private endpoint. Both use the same allowlisted SDK
   environment plus XLNX_ONNX_EP_REPORT_FILE only; default stdio
   is null except native private control pipes. The outer parent holds
   both direct process leases, passes only the three required anonymous
   descriptors to the intermediary, and closes unused copies. No
   native PID/PGID comes from a worker, pipe message or external caller.
4. The intermediary receives no process authority. Validate its own
   exact isolated Python executable/import/extension/provider and
   manifest+device snapshot. Native C independently checks the exact
   library inode/GetApi(25)/VitisAI provider attachment and CPU
   fallback disabled before READY. Revalidate snapshot/device after
   READY **before** reading the model, verify exact pinned SHA
   `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`,
   revalidate again before sending its bounded immutable length and
   bytes. Native C independently checks that model digest, ABI and
   all-VitisAI graph assignment. After ADMITTED the existing compiler
   report checker must pass; revalidate before sending only
   `stop\n` and native input EOF (never GO or frame input).
5. Require actual native DONE/response EOF and unchanged compiler
   report and snapshot. Intermediary writes one private bounded
   AU01 status record (magic, u32 little-endian length and canonical
   JSON, <=4096 bytes and PIPE_BUF; no stdout raw output).
   Status is not a hardware receipt. Outer requires status EOF,
   successful exact native AND supervisor exits using WNOWAIT,
   terminates both exact groups before reap, then independently
   revalidates the manifest/device and re-reads the unchanged report,
   compares that exact status and removes its owned cache. Both
   process exits alone or a successful status alone are insufficient.

All polling/pipe/compile and group-retirement waits have explicit
bounds; hashing trusted local files is size bounded but regular disk
I/O itself is not a hard-real-time operation. Snapshot revalidation
cannot make pathname lookup/exec/dlopen and device changes atomic;
trusted local immutable artifacts, exclusive group ownership and no
concurrent external reaper remain prerequisites. Vendor code or foreign
dependencies can execute arbitrary code; a process group is not
containment for malicious or daemonizing descendants. Actual vendor
group non-escape and transitive loaded-library/runtime equivalence
remain unqualified. The outer owner must survive to retire both direct
groups; on failure it attempts TERM/KILL to both before reaping each,
refuses any lost ownership, and retains exact unretired leases/cache
in AdmissionFailure for explicit cleanup retry. Cache removal uses its
held exact directory descriptor, bounded no-symlink traversal and
path identity checks; if replaced or over bound, leave remainder for
review rather than recursively deleting an unrelated tree.

## Result is not an enablement decision

A successful private report means only software API/provider registration,
compiler assignment and native session creation (admission-only).
It reports exact snapshot/model/report digests and BDF, and deliberately
sets model_inference_run, per_run_profiles_verified, hardware_verified,
provider_device_selection_verified, streaming_qualified and
live_pipeline_verified to false. The native admission-only branch disables
profiling and never executes Run, so **no per-run profile exists**; absence
cannot be treated as a passed streaming gate. Before any real model
streaming, require independently verified actual per-run exclusive
VitisAI profile + compiler report, device/driver association, attributable
XDNA hardware counters, numerical quality and runtime performance,
and actual compositor/presentation acceptance. No fake NPU or CPU/GPU
production fallback.

## Verification

```sh
cd tools/npu-model-port
python3 -B -m unittest -v test_private_native_admission test_native_rife_admit
```

Actual neutral process fixtures use separate direct subprocess groups and
the real private pipe/admission/report/status code with mocked SDK
snapshot and synthetic model bytes; no model session or vendor runtime.
Tests cover exact pin/device revalidation, generic/no READY refusal before
model access, changed snapshot after READY, alias refusal, real
READY/ADMITTED/stop/DONE/EOF with strict compiler report, final status
mismatch/mixed/changed reports and nonzero either child, partial spawn,
intermediary crash while the native leader already exited leaving a live
same-group descendant (pidfd verifies exit after owned cleanup), and
safe cache replacement/symlink refusal.

Optional actual generic refusal test (explicit trusted local API25 probe
compiled using the exact reviewed official header blobs and generic ORT
shared object; no model/device access):

```sh
ALLY_TEST_GENERIC_PROBE=/trusted/ort-run-profile-probe \
ALLY_TEST_GENERIC_ORT=/trusted/libonnxruntime.so \
ALLY_TEST_GENERIC_VERSION=1.32.0 \
python3 -B -m unittest -v test_private_native_admission.TestPrivateAdmission.test_actual_generic_local_probe_refusal
```

The test copies those explicit local files into an owned temporary
synthetic manifest. On the available generic ORT 1.32.0, the actual
native probe reported API25 and profiling callable, VitisAI false,
no session/Run, exit 1. The private launch refused before target
device/Python/model/worker operations. This is actual generic refusal,
not a real AMD execution or evidence that the hardware is present.
