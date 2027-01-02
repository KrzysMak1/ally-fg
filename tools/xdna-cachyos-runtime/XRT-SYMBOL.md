# Targeted XRT/XDNA plugin ABI precheck on Arch/CachyOS

The [AMD upstream issue #1806](https://github.com/amd/xdna-driver/issues/1806)
reported an actual plugin-loading failure on Arch/CachyOS with XRT 2.25.0
and an older 2.21.75 plugin. It occurred even though the kernel was bound to
PCI 1022:17f0. The plugin's undefined C++ name was
`_ZN8xrt_core7elf_int18get_partition_sizeERKN3xrt3elfE`, expected from
`libxrt_coreutil.so.2`. The old XRT
[4eb1f439 source](https://github.com/Xilinx/XRT/blob/4eb1f4392a012b4e6eca759762389c612537f7c7/src/runtime_src/core/common/api/elf_int.h)
contains that exported free function. The later
[06c43a7 source](https://github.com/Xilinx/XRT/blob/06c43a7f93fee129d32def1d372e17a8e69c05d2/src/runtime_src/core/common/api/elf_int.h)
has a different internal structure. The AMD maintainer explicitly recommends
building XRT from the submodule of the same xdna-driver source snapshot as
the plugin. Matching SONAME and GNU version names alone miss removal of a
particular C++ symbol.

This is evidence of the **reported older pair**, not proof every current
Arch build is broken. The [Arch plugin package](https://archlinux.org/packages/extra/x86_64/xrt-plugin-amdxdna/)
listed 1:2.21.75-3 built 2026-12-23 when checked on 2027-01-02. That is newer
than the issue's -2 build; the current exact binary contents and ABI are
unknown here. Do not downgrade packages or replace the driver just because
of the old report.

## Explicit static inspection

Select the actual installed or isolated trusted files of your proposed
XRT stack, not a guessed library version. Supply the exact file hashes
from your trusted package/provenance record; the checks are not independent
publisher signatures. `readelf` must be a trusted GNU binutils executable.

```sh
python3 -B tools/xdna-cachyos-runtime/xrt_symbol.py \
  --readelf /usr/bin/readelf --readelf-sha256 <verified-hash> \
  --shim /trusted/xrt/lib/libxrt_driver_xdna.so.2 --shim-sha256 <verified-hash> \
  --coreutil /trusted/xrt/lib/libxrt_coreutil.so.2 --coreutil-sha256 <verified-hash>
```

The paths above illustrate roles only; use the actual native files. The
precheck validates the canonical file identities and hashes, the x86-64
ELF shared-object metadata and that the shim directly needs the selected
coreutil SONAME. It uses `readelf -DsW` with no shell or ambient provider
configuration to examine a bounded dynamic-image symbol table for both
files. It requires the complete table, rejects tool diagnostics and
unsupported/ambiguous symbol metadata, and rechecks the supplied file
pins afterward. Only exact known symbol metadata is interpreted; a
candidate definition must be an exported function with appropriate
binding, visibility, section index and matching version semantics.

- `known_symbol_candidate_missing` (exit 1): the selected pair contains
  the historical strong undefined reference but no compatible definition
  candidate in the selected coreutil. Stop this proposed pairing.
- `known_symbol_candidate_present` (exit 0): the selected coreutil has a
  candidate for the known reference, **not** proof it will be resolved.
- `known_reference_absent` (exit 0): no undefined reference to the exact
  known name was found; do not infer general compatibility.
- Malformed, incomplete, untrusted or ambiguous inputs refuse without
  printing raw symbol tables or vendor logs.

All report flags for loader resolution, full ABI, loaded runtime, device
and hardware remain false. The tool does not resolve relocations or the
complete dynamic dependency graph, load either library, invoke a driver,
verify mutable file identity atomically across multiple processes, access
`/dev/accel`, install anything, or execute a model. Only trusted local
files in a stable environment are within scope. The executable itself
runs as the caller, not in a sandbox.

Next use the established [native SDK snapshot](NATIVE-ENV.md) and actual
XRT enumeration/counter interface on the target. AMD's supported full
Ryzen AI 1.9 userspace remains Ubuntu 24.04 with CPython 3.12 and the
specified XRT/plugin versions. The existing [runtime guide](README.md)
details the Arch driver, correct firmware/driver and device node, the
matching native XRT/plugin source route, and the isolated SDK environment.
AMD has not established rootless Ubuntu-on-CachyOS container support;
passing only the explicitly accessible accelerator into such a container
is experimental and does not change the host firmware/driver or prove
its compatibility. No privileged container or system-wide workaround is
required or recommended by this diagnostic.

Neutral tests compile tiny shared libraries with the exact historical
symbol and a differently named replacement to reproduce the missing and
present candidate outcomes, as well as a shim without that reference.
The fixture libraries are never loaded or executed. There is no physical
NPU or actual vendor SDK validation here.
