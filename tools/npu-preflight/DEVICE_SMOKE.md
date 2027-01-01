# Independent DualPyr v4 inference smoke

Use a supported AMD NPU with firmware enabled, an amdxdna-bound PCI
function and read/write access to its matching /dev/accel/accelN node.
[AMD Ryzen AI Linux 1.9](https://ryzenai.docs.amd.com/en/latest/linux.html)
lists Ubuntu 24.04 LTS, kernel 6.10 or newer and Python 3.12.x. It recommends
64 GB RAM. Use the matching XRT base, NPU and [XDNA plugin](https://github.com/amd/xdna-driver)
versions for that release. Confirm the device with xrt-smi examine.
CachyOS is outside that documented distribution target. Check kernel,
firmware, shared library ABI, Python wheel and provider compatibility on
the actual machine. A newer kernel alone cannot establish compatibility.

Use NumPy, onnx and an AMD-enabled ORT build meeting [the strict API
requirements](PROVIDER.md) including graph assignment recording (ORT
1.x >= 1.25). Do not replace the AMD build with a generic CPU wheel.
Confirm that the build supports the context IR and opset, target NPU and
compiler/runtime combination. The original v4 signatures came from IR 13,
opset 17. Windows EPContext portability remains unverified.

## Explicit invocation

Only use trusted, self-contained, Linux-compatible VitisAI contexts for
the three original DualPyr interfaces. Filenames and ABI checks cannot
authenticate their origin. Preserve the [upstream CC BY-NC 4.0 terms and
attribution](https://github.com/sdil87/ally-fg/blob/v0.5.0/THIRD_PARTY_NOTICES.md).
Do not point this at an unverified Windows release. Native execution may
write caches. From this directory in the configured runtime environment run

```sh
python3 preflight.py
python3 validate_provider.py --models /trusted/linux
python3 run_device_smoke.py --models /trusted/linux --run-trusted-linux-contexts --repeats 5
```

All three sessions must pass strict admission before the first inference.
The tool independently supplies seeded float32 values in [0,1) to every
input, including feature maps. It checks every output for the exact type,
shape and finite values. Exit 0 covers those checks only. No frame pipeline,
visual correctness or performance target is tested. Exit 1 indicates failure
and any partial measurements must be treated as incomplete.

Each model has one separately timed warmup and 1–50 measured calls.
Monotonic nanoseconds cover synchronous ORT run through host output return,
including transfers and dispatch. Input creation, validation and session
initialization are excluded. The median excludes warmup.

## Optional hardware evidence

Record the driver, firmware, XRT, provider and compiler versions. Capture
AMD provider diagnostics and, where supported by that XRT release, an NPU
command trace with process/context attribution. Correlate completed commands
with the JSON PID, PCI device and per-model Unix nanosecond windows, which
include preparation and warmup. If the trace clock differs, calibrate it
against host time first. Check each model separately for NPU work and
provider-internal CPU operators (AMD reports VITIS_EP_CPU). Reject mixed
execution for NPU-only qualification. Device presence, aggregate utilization
and ORT assignments alone are insufficient. Without attributable evidence
leave hardware execution unverified. The CLI always reports this limitation.
