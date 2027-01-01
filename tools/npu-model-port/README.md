# Practical-RIFE 4.22 lite midpoint for AMD XDNA

Offline candidate for a separate renderer. No app or model dispatch changes.
The [official release table](https://github.com/hzwer/Practical-RIFE/blob/main/README.md)
explicitly applies the project's [MIT license](https://github.com/hzwer/Practical-RIFE/blob/main/LICENSE)
to model downloads. Save the original [4.22 lite ZIP](https://drive.google.com/file/d/1Smy6gY7BkS_RzCjPCbMEy-TsX8Ma5B0R/view?usp=sharing)
locally as lite.zip. Keep upstream notices. No weights or upstream files are included.
The exporter checks the observed archive SHA-256 before executing the reviewed
train_log/IFNet_HDv3.py and loading flownet.pkl with weights_only=True.
This digest pins the retrieved bytes, with no independent publisher signature.
Only the unused teacher and caltime parameters are excluded. The external
[warp](https://github.com/hzwer/Practical-RIFE/blob/main/model/warplayer.py)
is implemented with a constant grid for the fixed dimensions.

## Offline validation

From this directory on Linux with Python 3.12 run

```sh
python3.12 -m venv .venv
.venv/bin/pip install torch==2.8.0+cpu --extra-index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install numpy==2.2.6 onnx==1.19.1 onnxruntime==1.23.2
.venv/bin/python export.py lite.zip lite.onnx
```

The output path must be new. This writes FP32 opset 17 for AMD BF16 compilation.
LeakyReLU becomes max(x,0.2*x). Constants become initializers. The exporter
checks ONNX, names, shapes, operator inventory and CPU reference agreement
against the original network on shifted noise, identity and reverse shift.
CPU ORT is confined to this offline test. Observed maximum absolute errors
were 0.000101 pixels, 0.000872 mask and 0.000299 RGB (rounded up).
Observed graph SHA-256 was dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24.
These checks do not establish BF16 quality, game performance or NPU placement.

## Renderer contract

All tensors are float32 NCHW with batch 1, height 256 and width 384.
Inputs a and b are chronological RGB in [0,1] resized to the model grid.
The model uses t=0.5 and scales 8,4,2,1. Output flow contains four
backward gather offsets in grid pixels (Ax, Ay, Bx, By). Output mask is
one channel, already sigmoid. At grid point p the upstream image is

    mask * sample(a,p+flow.xy) + (1-mask) * sample(b,p+flow.zw)

Use bilinear border clamp with aligned corners. There is no final residual.
For aligned-corner native composition interpolate both fields and multiply
each offset pair by ((width-1)/383,(height-1)/255) before gathering from
the original frames. Native composition needs separate visual validation.
Do not apply DualPyr half-flow or logit processing, or bind to its ABI.

## Hardware gate

Use a separate matching AMD Ryzen AI Python environment with VitisAI EP
on [STX/KRK or newer](https://ryzenai.docs.amd.com/en/latest/modelrun.html).
Run the following on the target with the generated file only.

```sh
python probe.py lite.onnx
```

The [operator table](https://ryzenai.docs.amd.com/en/latest/ops_support.html)
indicates broad BF16 coverage only. Check compiler logs for full BF16 offload,
especially the 12 border GridSample nodes, CRD DepthToSpace, Resize and
ConvTranspose. The probe requests only VitisAI and disables CPU assignment, constructor retry,
model-supplied configuration and inference retry. ORT can register CPU after
VitisAI by default. Any CPU node, unknown kernel provider or missing kernel
evidence fails the probe. Run `python -m unittest -v test_probe` with ORT
1.23.2 to check these gates without loading weights. A profile cannot
prove physical placement inside an EP. Require matching hardware counters,
compiler assignment evidence, BF16 comparison against the offline reference
and measured latency before enabling. If any evidence is missing or mixed,
keep interpolation disabled. No CPU or GPU inference fallback.
