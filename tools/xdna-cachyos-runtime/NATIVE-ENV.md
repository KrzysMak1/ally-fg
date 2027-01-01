# Native RIFE SDK environment snapshot (explicit trusted local diagnostic)

The existing [runtime preflight](README.md) checks host/device availability,
wheel integrity and Python provider registration. The ELF audit only examines
explicit direct dependency candidates. Neither confirms that the separate
native C host and the supervisor's Python process can see compatible VitisAI
APIs with the **same explicit SDK search configuration**. This additional
diagnostic checks that gap before any model file can be read.

AMD's [Ryzen AI 1.9 Linux installation guide](https://ryzenai.docs.amd.com/en/latest/linux.html)
documents Ubuntu 24.04, CPython 3.12, XRT 2.26.89 (202620), XDNA plugin
2.26.260102.59, the runtime archive or optional preview installer, and an
SDK-root environment variable plus SDK ONNX Runtime library directory.
Upstream [XRT setup.sh](https://github.com/Xilinx/XRT/blob/master/src/runtime_src/tools/scripts/setup.sh)
sets XILINX_XRT, its library and executable search directories; the
[version metadata reader](https://github.com/Xilinx/XRT/blob/master/src/runtime_src/tools/scripts/pkg_hw_platform.sh)
uses BUILD_VERSION in version.json. The official SDK example identifies
PCI 1022:17f0 as STX/KRK family, not a unique handheld model. Arch/CachyOS
native XRT packages are independently versioned; do not assume the reference
Ubuntu packages work on Arch or install Ubuntu driver DEBs there. See the
runtime README for Arch package and driver version caveats. Use the actual
trusted local build, not a guessed wheel filename. No installer/archive
download, shell setup script execution, system package change or CPU/GPU
model fallback is provided.

## Explicit local inputs

Build the exact repository [API25 probe](../npu-model-port/ORT-RUN-PROFILE-PROBE.md)
and [native stream diagnostic host](../npu-model-port/native_rife_stream.py)
against the reviewed ORT C headers. These are separate binaries with different
entry points; the following check runs **only** the API probe. The stream
binary is pinned for the future owner and never launched. Obtain trusted
SDK and XRT artifacts independently, and inspect them with the existing ELF
audit first. The locally selected AMD Python venv must already exist, with
CPython 3.12, NumPy, VitisAI ORT and required dependencies. No generic ORT
is accepted as a production provider.

Write a small JSON manifest of the following shape, substituting actual
absolute paths, independently verified digests and observed version strings
(the paths and hashes below are placeholders, not actual AMD filenames or
package claims). Use `sha256sum` on your trusted copies. For the Python
executable use its **lexical venv bin/python path**, not the symlink's
resolved system interpreter path; the tool checks the target bytes while
preserving venv invocation. For XRT the version JSON must use the official
BUILD_VERSION field; the selected core/SHIM shared objects must be from the
same verified native stack. Installed package layouts may differ. If any
role cannot be established, leave the gate HOLD.

```json
{
  "release": "ryzen-ai-1.9.0",
  "ort_version": "<exact runtime version>",
  "xrt_version": "<exact BUILD_VERSION>",
  "sdk_root": "/trusted/sdk",
  "xrt_root": "/trusted/xrt",
  "venv_root": "/trusted/venv",
  "lib_dirs": ["/usr/lib", "/trusted/sdk/onnxruntime/lib", "/trusted/xrt/lib"],
  "path_dirs": ["/trusted/xrt/bin", "/usr/bin"],
  "device_bdf": "0000:01:00.1",
  "device_node": "accel0",
  "artifacts": {
    "native_probe": {"path": "/trusted/ort-run-profile-probe", "sha256": "<64 lowercase hex>"},
    "native_stream": {"path": "/trusted/native-rife-stream", "sha256": "<64 lowercase hex>"},
    "ort_library": {"path": "/trusted/sdk/onnxruntime/lib/<actual native ORT .so>", "sha256": "<64 lowercase hex>"},
    "python": {"path": "/trusted/venv/bin/python", "sha256": "<64 lowercase hex>"},
    "python_ort_extension": {"path": "/trusted/venv/lib/python3.12/site-packages/onnxruntime/capi/<actual pybind .so>", "sha256": "<64 lowercase hex>"},
    "xrt_version_json": {"path": "/trusted/xrt/version.json", "sha256": "<64 lowercase hex>"},
    "xrt_core": {"path": "/trusted/xrt/lib/<actual selected XRT core .so>", "sha256": "<64 lowercase hex>"},
    "xdna_shim": {"path": "/trusted/xrt/lib/<actual selected XDNA SHIM .so>", "sha256": "<64 lowercase hex>"}
  }
}
```

On an Arch-native installed XRT stack, the appropriate root might instead
be /usr, with the exact installed XRT version JSON and shared objects
under that tree. Use the actual package files rather than substituting
Ubuntu's /lib/x86_64-linux-gnu path. Ordered directories are explicit:
there is no inherited LD_LIBRARY_PATH, LD loader injection, PYTHONPATH,
arbitrary provider environment, or ambient PATH passed to subprocesses.
The fresh environment contains only the specified search paths, SDK/XRT/venv
roots, real user's HOME, C locale and ORT_LOAD_CONFIG_FROM_MODEL=0. Python
runs isolated and must import ORT/NumPy inside its given venv.

```sh
python3 -B tools/xdna-cachyos-runtime/native_env.py \
  --probe-trusted-local-sdk --manifest /trusted/native-sdk-manifest.json
```

This opt-in executes local trusted code: the native probe dlopens user-supplied
ORT, tests callable official API25 RunOptions profiling and exactly one
registered VitisAI EP, but never opens a model or creates a session. The
Python process must report isolated CPython 3.12, the identical exact ORT
version, exactly one VitisAI registration and its pinned pybind extension
path. An API25 but generic CPU-only ORT refuses **before Python import or
device admission**, even if its version otherwise matches. It never reads a
model path because none exists in the contract. The exact target BDF must
resolve to the single accelerator entry, AMD vendor 1022 device 17f0 with
amdxdna binding, accessible character node and matching sysfs major/minor.
Multiple accelerator entries are HOLD because no verified VitisAI device
selector is available here. The device identity and manifest/artifact hashes
are checked again after the probes.

Result `local_sdk_environment_snapshot_only` means these explicit checks
succeeded in a snapshot. All runtime artifacts are user-provided; hashes
verify equality with the supplied manifest, **not publisher signature**.
No tool-generated download or global install occurs. Native library loading,
Python imports/.pth startup and dynamically loaded provider code can execute
arbitrary trusted vendor code; this is not a sandbox and cannot guarantee
such code creates no cache files or makes no network calls. The wrapper
limits manifest, artifacts, output bytes and probe time, uses no shell, and
reaps its own process group. It doesn't authenticate the complete dependency
closure, loader cache/default/RPATH/dlopen choice, exact in-memory loaded
XRT/SHIM version or native/Python build equivalence. Equal ORT version
strings are a compatibility gate, not proof both builds are identical.
BUILD_VERSION metadata is not the loaded runtime version. Sysfs identity
does not prove which hardware a provider uses. A later private owner must
reconstruct the same explicit environment and independently revalidate the
pinned artifacts; this report is **not** a durable launch ticket, and does
not activate the supervisor, import a game frame, or attest hardware.
Only the existing pinned-model all-NPU compiler/graph/profile and correlated
XDNA hardware evidence gates establish later qualification.

Tests:

```sh
python3 -B -m unittest discover -s tools/xdna-cachyos-runtime -p test_native_env.py -v
```

The test directory uses neutral synthetic file/provider fixtures (not actual
SDK or inference). Bounded subprocess tests execute only a neutral local
Python script, including timeout/oversized output and a descendant holding
stdout. The synthetic sysfs fixture uses /dev/null's character-node identity
without opening it; it does not represent actual NPU hardware.
