# CachyOS AMD XDNA runtime preparation

This is a **read-only host preflight by default**, plus an explicitly requested
offline local Python environment bootstrap. It does not install a driver, modify
system packages, fetch files, run the NPU, or qualify frame generation.

Target: ROG Xbox Ally X / Ryzen AI Z2 Extreme (XDNA 2). The older Ryzen Z1
Extreme is not an NPU target. NPU inference is mandatory: no CPU or GPU model
fallback is provided.

## 1. Host prerequisites

```sh
python3 tools/xdna-cachyos-runtime/runtime.py
```

The report checks the actual driver-bound AMD accelerator's character-device
node, its sysfs major/minor matching the actual node, current user read/write permissions, kernel, architecture, Python 3.12
availability, XRT tool visibility, and memory-lock limits. Exit 1 means a
preflight blocker. Exit 0 means only that further vendor validation is
reasonable, **not** that NPU execution was verified. Finite memlock is flagged
rather than treated as proof of failure; the upstream Arch driver instructions
recommend unlimited limits.

- AMD [Ryzen AI Linux 1.9 installation](https://ryzenai.docs.amd.com/en/latest/linux.html)
  documents Ubuntu 24.04 x86-64, kernel ≥6.10 and Python 3.12, with 64 GB RAM
  recommended (not a hard preflight limit). Its packages are XRT
  `xrt_202620.2.26.89_24.04-amd64-{base,base-dev,npu}.deb`,
  `xrt_plugin.2.26.260102.59.release_24.04-amd64-amdxdna.deb` and
  `ryzen_ai-1.9.0.tgz`. The optional preview is
  `ryzen-ai-runtime_1.9.0-1_amd64.deb` with `setup_ryzen_ai.sh`.
  Do not install Ubuntu driver DEBs directly on CachyOS.
- AMD's upstream [XDNA driver/XRT plugin](https://github.com/amd/xdna-driver)
  explicitly supports Arch Linux and documents native PKGBUILDs. Kernel
  ≥6.14 includes amdxdna, but matching userspace XRT and XDNA SHIM are still
  necessary. Check `CONFIG_AMD_IOMMU` and `CONFIG_DRM_ACCEL` if the device
  is missing. Driver package, firmware (`/usr/lib/firmware/amdnpu`), kernel,
  and userspace stack must be compatible; do not blindly install a second
  conflicting DKMS driver on top of a working in-tree driver.
- On CachyOS, prefer the existing working native driver and an Arch-native
  XRT base + NPU + plugin matched to the upstream XRT submodule/build.
  Official [Arch build steps](https://github.com/amd/xdna-driver#steps-to-create-release-build-packages-arch-linux)
  specify `xrt/build/build.sh -npu -opt`, the XRT package PKGBUILDs
  (`PKGBUILD-xrt-base`, `PKGBUILD-xrt-npu`) followed by the XDNA build
  and `PKGBUILD-amdxdna-driver`, `PKGBUILD-xrt-plugin-amdxdna`.
  Package installation and kernel configuration are intentionally outside
  this utility. Verify existing packages before making system changes.
  The signed Arch Extra packages checked on 2027-01-01 were
  [xrt 1:2.25.0-3](https://archlinux.org/packages/extra/x86_64/xrt/) and
  [xrt-plugin-amdxdna 1:2.21.75-3](https://archlinux.org/packages/extra/x86_64/xrt-plugin-amdxdna/).
  Neither matches AMD's documented 1.9 reference versions above; this
  does not prove incompatibility, but package presence alone is insufficient.
  The native driver/plugin can enumerate hardware while newer telemetry ioctls
  remain unsupported or a firmware mismatch aborts submissions. Verify the
  actual installed XRT/firmware and counter interface before qualifying a model.
- The [driver's PCI table](https://github.com/amd/xdna-driver/blob/main/drivers/accel/amdxdna/amdxdna_pci_drv.c)
  covers AMD CPU/device vendor 1022 (not ATI/GPU vendor 1002) with several NPU IDs, including 17f0 for newer
  devices. The tool verifies driver binding and an actual /dev/accel/
  character node; a PCI ID alone cannot establish NPU capability or model
  compatibility. Do not chmod arbitrary device nodes or run inference as
  root to work around an access issue.

For the reported older Arch XRT/plugin pair with a missing C++ symbol,
use the [targeted static XRT ABI precheck](XRT-SYMBOL.md) on the exact selected
files. It does not infer a failure on the newer package rebuild or replace
actual SDK/device qualification.

After installing/verifying the matching native XRT stack, in a normal user
shell and only from a trusted vendor/local XRT installation, run:

```sh
source /opt/xilinx/xrt/setup.sh
xrt-smi examine
xrt-smi validate
```

Inspect device identity, errors and validation result. The SDK's
`quicktest.py` is a further demonstration, not proof our model offloads
fully: AMD's example output itself includes some CPU-assigned operators.

## 2. Vendor runtime: two routes

The **officially documented full Ryzen AI userspace distro is Ubuntu 24.04**.
AMD's driver supports Arch, but that does not prove that the complete vendor
compiler/wheels run on CachyOS. Test the native user-space path first with
an isolated CPython 3.12 venv and the exact local AMD runtime artifacts. Do
not replace the system Python or install a PyPI CPU-only ORT.

The alternative is an Ubuntu 24.04 userspace/container around the same
CachyOS host kernel. No official AMD documentation found for Ryzen AI 1.9
qualifies rootless Ubuntu-container inference with the host's XDNA driver;
this is an **experimental path**, not a supported workaround. If attempted,
pass only the specific already accessible `/dev/accel/accelN` device and
keep host driver/firmware on the host. A rootless manager must retain the
real user's required device group and limits, and the container XRT/SDK
must be compatible with the host kernel ABI. Never use a privileged
container, mount all devices, install DKMS in the container, or loosen
device permissions to force success. If mounting the accelerator fails or
the vendor tool cannot access it, stop and investigate. The container does
not supply missing hardware or a different kernel.

The official AMD installer remains the reference route on Ubuntu 24.04.
It requires the user to obtain the exact vendor packages from AMD and
accept the applicable terms. Its optional DEB preview may install files under
`/opt`; our utility does not invoke either installer, extract or repack
the vendor runtime, or claim a native Arch installation is successful.

## 3. Optional offline local-wheel bootstrap

Obtain the official runtime artifacts separately from the AMD documentation.
The utility never downloads them and does not infer a wheel filename or
layout that has not been observed. If the vendor distribution does not
contain a compatible VitisAI wheel (for example it requires the vendor
installer or separate libraries), use the documented vendor route; do not
substitute a generic ORT wheel or disable the gate.

Create a manifest beside the user-provided files. Its hashes must come
from your verified copies/provenance record; the utility checks the bytes
against those hashes, **not** an independent publisher signature:

```json
{
  "release": "ryzen-ai-1.9.0",
  "assets": [
    {"kind": "runtime", "path": "ryzen_ai-1.9.0.tgz", "sha256": "<64 lowercase hex characters>"},
    {"kind": "wheel", "path": "<actual AMD provider wheel filename>", "sha256": "<64 lowercase hex characters>"}
  ]
}
```

Add each required official or explicitly verified dependency wheel with its
individual path and SHA-256. Do not include an unrelated generic ORT wheel.
Relative asset paths may not escape the manifest directory. The tool
reports package names and wheel tags and requires a VitisAI wheel marker;
this conservative marker is not a guarantee of official provenance.
The final check is actual VitisAI provider registration, not just filenames.

```sh
python3 tools/xdna-cachyos-runtime/runtime.py --manifest /path/to/manifest.json
# Only after prerequisites and asset provenance are verified:
python3.12 tools/xdna-cachyos-runtime/runtime.py --manifest /path/to/manifest.json \
  --create-venv "$HOME/ally-fg-xdna-venv"
```

The requested venv path must not exist, with an existing parent directory.
The tool copies and re-hashes local wheels, installs them offline with
`--no-index --no-deps`, checks dependencies using pip, and refuses success
if VitisAI is not registered. Pip itself enforces exact wheel ABI/platform tag
compatibility with the invoking CPython 3.12. Vendor native-library and glibc
dependencies remain to be satisfied separately; the venv cannot repair them.
A failed attempt leaves only the explicit target directory for inspection.
The utility itself makes no downloads and asks pip to use only verified local
wheel files. Installing/importing wheels can execute native code or Python
startup hooks such as .pth files; a digest verifies integrity against the
user-provided manifest, not authenticity, and does not sandbox that code or
guarantee it cannot access the network. Only supply trusted official/vendor
wheels and verified dependencies. No sudo, system mutation, wheel building,
model execution or CPU inference fallback is performed by this utility.

## 4. Model gate

Start with portable fixed-shape ONNX opset 17 (RIFE midpoint export).
AMD's [model compilation guide](https://ryzenai.docs.amd.com/en/latest/modelrun.html)
documents the BF16 VAIML configuration using `vaip-pass_init` and
`vaip-pass_vaiml_partition`, with default optimization level 1 and
`preferred_data_storage: "auto"`. The optional `config_file` provider option
selects a matching compiler JSON; don't confuse this with X2, the INT8 backend
target option. Keep compiled context caches tied to exact SDK/driver/model
versions. [Operator coverage](https://ryzenai.docs.amd.com/en/latest/ops_support.html)
is not proof that our graph compiles.

Once the trusted vendor environment genuinely exposes VitisAI, run
[the complete RIFE hardware qualification](../xdna-hardware-evidence/QUALIFY-RIFE.md)
from the repository root with a real device BDF and the supported installed
XRT JSON report selector:

```sh
export XLNX_ONNX_EP_REPORT_FILE=vitisai_ep_report.json
/path/to/vendor/venv/bin/python tools/xdna-hardware-evidence/qualify_rife.py \
  --model /path/to/lite.onnx --bdf YOUR_BDF --abi format --pairs 16 \
  --output rife-xdna-summary.json
```

Use `--abi json` instead if that selector is supported. AMD's documented
compilation occurs when the VitisAI inference session is created; the helper
uses fresh cache state, exact graph bytes, a strict compiler assignment
report before inference and unchanged evidence after repeated runs. The
older `probe.py` is a provider/profile diagnostic only, not a model admission
gate. Require the complete qualification's correlated physical XDNA activity.
BF16 numerical agreement with the offline reference, game quality, and
sustained real-time latency remain separate acceptance gates. Registration
or a synthetic fixture alone is not hardware qualification. No production
CPU/GPU model fallback.

Tests:

```sh
python3 -B -m unittest discover -s tools/xdna-cachyos-runtime -v
```

Fixtures use no accelerator, network, system changes or real wheel execution.

## 5. Read-only native dependency diagnosis

The manifest and initial inventory do not resolve native ELF dependencies.
For a locally obtained, explicit provider or XRT/SHIM shared object, inspect
its direct DT_NEEDED entries without running the object, importing Python
wheels, or using ldd:

```sh
python3 tools/xdna-cachyos-runtime/elf_audit.py /trusted/path/provider.so \
  --lib-dir /usr/lib --lib-dir /opt/xilinx/xrt/lib
```

The bounded parser reads ELF64 x86-64 program headers, dynamic table,
SONAME, RPATH/RUNPATH and required library names. It lists distinct candidate
files in specified directories and object-local search paths (with literal
ORIGIN expansion only), flagging missing, ambiguous, malformed or mismatched
SONAME candidates. Empty/relative paths, other loader tokens and path-bearing
NEEDED entries are not resolved. Exit 0 means no such problem in the
**supplied candidate set**, not successful dynamic loading. Repeat for
individual dependencies as needed; loader caches, default directories,
transitive RPATH inheritance, dlopen, symbol versions, filesystem changes,
provider ABI and vendor provenance are not evaluated. This deliberately
does not run a loader or require a vendor binary to be executable. No
hardware, Arch compatibility or inference qualification is implied.

Resource bounds are applied before decoding or searching: at most 128
DT_NEEDED references, 4096 characters per string/path, 128 search entries,
4096 candidate probes and 256 unique inspected files (metadata cached by
resolved path). The audit labels ELF object type and rejects an executable
or explicit DF_1_PIE candidate; ET_DYN alone does not establish a usable
shared library. ORIGIN is expanded using the canonical target file's parent
for this diagnostic, which may differ from the loader's lexical origin or
namespace. Symlink and filesystem resolution errors stop the audit.
