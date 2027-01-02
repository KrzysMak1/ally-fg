# Verify the portable RIFE model before NPU admission

Ally-FG's upstream [v0.5.0 release](https://github.com/sdil87/ally-fg/releases/tag/v0.5.0)
and [third-party notices](https://github.com/sdil87/ally-fg/blob/a6361dd1c313ab22f2610b7fdd6510a53cabc12c/THIRD_PARTY_NOTICES.md)
describe three original **DualPyr v4-Fast** context models. Their pretrained
weights carry CC BY-NC 4.0; the linked [D2E-Original](https://huggingface.co/datasets/open-world-agents/D2E-Original)
is a gameplay training dataset, not a released portable DualPyr checkpoint.
The inspected Windows `v4_{enc,coarse,ref4}_ctx.onnx` files are compiled
embedded EPContexts. No portable original graph/checkpoint was identified in
the upstream public release metadata; do not strip the context, relabel those
weights, or replace them with a different graph under the original ABI.

The distinct portable candidate is [Practical-RIFE 4.22 lite](https://github.com/hzwer/Practical-RIFE/blob/main/README.md).
Its author explicitly applies the project [MIT license](https://github.com/hzwer/Practical-RIFE/blob/main/LICENSE)
to the published model downloads. Retain the notices. The earlier local
export used the author's `train_log/IFNet_HDv3.py` and `flownet.pkl` from the
[4.22 lite archive](https://drive.google.com/file/d/1Smy6gY7BkS_RzCjPCbMEy-TsX8Ma5B0R/view?usp=sharing),
removed only training-only teacher/caltime parameters, and exposed fixed
midpoint backward flow and sigmoid mask. This is not the original DualPyr
architecture or a quality/performance-equivalent replacement.

| Development record | Exact observation |
| --- | --- |
| Official archive SHA-256 observed by the previous export | `5e123e7a9951940e607353906167a903443be4303ac091d6c6a35a43e35cf840` |
| Existing `export.py` Git blob / SHA-256 | `da657aba6a7dd96edd02faf7d440f61f271fcb4e` / `d458a430655aa10500a887363020dad4a9c35db736c42b650dcb5e920123ae7c` |
| Documented offline environment | Python 3.12, torch 2.8.0+cpu, NumPy 2.2.6, ONNX 1.19.1, ORT 1.23.2 |
| Known ONNX SHA-256 / file bytes | `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24` / 24,249,907 |
| Actual ONNX producer metadata | PyTorch 2.8.0, IR 8, opset 17 |
| Inputs / outputs | FP32 NCHW `a,b` [1,3,256,384], `flow` [1,4,256,384], `mask` [1,1,256,384] |
| Graph metadata | 305 standard-domain nodes, 321 embedded initializers (209 FP32, 112 INT64), no external data, function or training graph |

These hashes pin observed development bytes, not a publisher signature. The
current metadata inspection does not re-open the source archive, execute
its Python, load its checkpoint via pickle, or run the exported model.

## Explicit read-only operator check

Given a previously exported trusted local file and independently selected
exact model digest, use a local Python with the ONNX metadata parser
(e.g. the export environment's `onnx==1.19.1`). No AMD SDK is required for
this check; generic ONNX Runtime is neither imported nor used.

```sh
python3 -B tools/npu-model-port/verify_artifact.py \
  --model /trusted/local/lite.onnx \
  --expected-sha256 dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24
```

Only one bounded, non-symlink regular file is read; the complete byte
identity is checked before parsing, and metadata is obtained from the same
immutable snapshot, without resolving external initializer files. It prints
only JSON summary metadata, no weights/tensors or raw paths. A wrong pin,
file extent, digest or graph metadata is rejected. This is **artifact
identity only**; it is not source or license authentication, NPU admission,
model portability proof, or live frame generation. No download, installation,
model execution, CPU/GPU model fallback or activation occurs.

[AMD's Ryzen AI 1.9 documentation](https://ryzenai.docs.amd.com/en/latest/model_quantization.html)
explicitly describes FP32 → BF16 compilation inside VitisAI. A separate
hand-written quantization or invented standalone compiler is not required.
Use the [existing native VitisAI admission](NATIVE-ADMISSION.md) with the
actual trusted matching Linux SDK, followed by the same-session
[private native stream diagnostic](PRIVATE-NATIVE-STREAM-DIAGNOSTIC.md).
All-NPU compiler coverage, per-run provider assignment and attributable
physical XDNA execution/quality/performance remain HOLD. No Windows context
or CPU/GPU execution is used to get around a failure.

The metadata check was exercised on the existing local exact artifact with
ONNX 1.24.0, without model inference. Six neutral tests use only disposable
files or a minimal synthetic ONNX metadata fixture; neither trained weights
nor a surrogate model is tracked or distributed by this diagnostic.
