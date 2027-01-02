# Native RIFE 4.22 lite BF16 compiler levels

The native admission and standalone stream diagnostics accept
`--vaiml-level 1`, `2` or `3`. Omitting it keeps SDK defaults. This targets
the [AMD Ryzen AI BF16 config_file schema](https://ryzenai.docs.amd.com/en/latest/modelrun.html#config-file-options)
for Ryzen AI 1.9. VAIML uses optimize_level and automatic storage.
The integer-only opt_level and target=X2 options do not apply.
The option selects a compiler experiment, without changing FP32 user
tensors, fixed 384×256 midpoint semantics or the pinned ONNX graph.

Build both diagnostics as described in [admission](NATIVE-ADMISSION.md)
and [streaming](NATIVE-STREAM-DIAGNOSTIC.md) with the adjacent
rife_vaiml.h present. On a separately authorized target, use the same
trusted AMD Linux stack, XDNA device and graph for each trial. Add the
same level argument to both documented commands. For example, append
`--vaiml-level 2` to admission first, then `--vaiml-level 2 --pairs 32`
to the standalone stream if admission passes. Compare with explicit 1
and 3 in separate processes. Use fresh private directories every time.
The streaming trial compiles its own session. No cache is imported.
Do not transfer a winning level between different SDK, device, firmware,
driver, provider or graph builds without repeating qualification.

The child generates an exclusive config file from fixed pass names and
supplies it to VitisAI before session creation. The optional VAIML marker
precedes READY. Python independently reconstructs the exact bytes and
checks them before sending the model, after compiler report validation,
before each pair ACK and at teardown. An old executable or mismatched
configuration fails closed. This assumes a trusted process and private
directory. The digest binds requested bytes only. API 25 availability
does not identify the vendor SDK or prove it honored the request.

Compare ort_model_run_us from the validated single ORT profile window
with verified_pair_ns from the supervisor's monotonic clock. The latter
includes host input serialization, IPC, Run, validation and ACK write.
It excludes generating input arrays, session compilation, post-ACK
hashing and presentation. Separate the first pair from steady state.
These timings include diagnostic overhead. Neither measures isolated
NPU cycles. Keep only trials passing the existing exclusive assignment,
all-NPU compiler report, field and profile gates. Check BF16 quality,
physical command attribution and frame deadlines independently before
selecting any production setting. CachyOS and Z2 Extreme remain unverified.

Source-only tests from this directory with the existing test dependencies
and a C11 compiler

```sh
python3 -B -m unittest test_rife_vaiml test_native_rife_admit test_native_rife_stream test_rife_verified_stream
```

For separately authorized physical target trials, the
[existing hardware-correlation qualifier](../xdna-hardware-evidence/QUALIFY-RIFE.md)
now also accepts explicit VAIML levels and a three-level comparison command.
It uses separate Python VitisAI sessions with fresh private cache and exact
XDNA attribution evidence, not the native stream or live FG. It does not
select a production level or substitute CPU/GPU model execution.

The separate [private native same-session/XRT diagnostic](PRIVATE-NATIVE-STREAM-DIAGNOSTIC.md)
now supports the optional explicit `level=1|2|3` keyword on its trusted
internal launch call. This is the actual native streamed compiler option,
not a different Python ORT session or imported cache. Both process argv
must carry the same level; the native marker and exact config bytes are
validated before model transport/GO, during each private Run/ACK and
receipt/status, and again by the independent outer owner through teardown.
Its result remains synthetic-workload counter metadata only and records
`compiler_options_effective_verified=false`. Native BF16-vs-FP32 reference
alignment, actual physical XDNA/model run and production deadlines remain
HOLD. No CPU/GPU model fallback or model data redistribution.
