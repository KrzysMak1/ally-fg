# Linux provider and ABI validation

Run from tools/npu-preflight with the intended Python environment active.
Use the matching AMD Linux runtime and XRT installation described by
[AMD](https://ryzenai.docs.amd.com/en/latest/linux.html). The generic ORT
wheel may lack VitisAI. This tool only accepts a Python build that already
enumerates VitisAIExecutionProvider. It does not register Windows DLLs,
guess plugin paths or supply release-specific compiler options.

```sh
python3 validate_provider.py
python3 validate_provider.py --models /path/to/local/models
python3 -B -m unittest discover
```

The first command enumerates ONNX Runtime providers. The second also
uses the onnx package to compare ordered, static FLOAT inputs and outputs
for v4_enc_ctx.onnx, v4_coarse_ctx.onnx and v4_ref4_ctx.onnx against the
[AllyFG v0.5.0](https://github.com/sdil87/ally-fg/blob/v0.5.0/THIRD_PARTY_NOTICES.md)
interfaces. Metadata checks do not authenticate models or establish that
EPContext payloads are compatible. The ABI result is independent of the
runtime result. Exit 1 means a requested check failed, including missing
VitisAI. Exit 0 without session initialization only covers preliminary checks.

## Optional session initialization

Only for trusted, self-contained models prepared for the local Linux stack.
Session initialization invokes native provider code and may write caches.
Do not pass downloaded Windows contexts or untrusted files.

```sh
python3 validate_provider.py --models /trusted/linux --init-trusted-linux-sessions
```

This tool conservatively requires ORT 1.x from 1.25 onward for admission,
based on the [1.25 Python API implementation](https://github.com/microsoft/onnxruntime/blob/v1.25.0/onnxruntime/python/onnxruntime_inference_collection.py).
This is a tool compatibility floor, not an AMD support guarantee. It disables
Python retry and sets [ORT session options](https://github.com/microsoft/onnxruntime/blob/v1.25.0/include/onnxruntime/core/session/onnxruntime_session_options_config_keys.h)
to disable CPU EP fallback and record assignments. Missing assignment data,
unexpected registrations, non-VitisAI assignments or changed interfaces
fail admission. ORT may register CPU after VitisAI by default. No CPU
assignment is accepted. Model-supplied session settings are disabled. This deliberately rejects even mixed graphs with CPU glue.

No inference or profiling runs. Recorded assignments describe the ORT
partition. They cannot exclude CPU work inside VitisAI itself. AMD's Linux
examples distinguish VITIS_EP_CPU operators from NPU operators. Confirm
device execution separately with provider diagnostics and hardware traces.
