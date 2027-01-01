# Explicit ELF GNU version-name availability (read-only)

The [existing direct ELF audit](README.md#5-read-only-native-dependency-diagnosis)
checks `DT_NEEDED` candidates and SONAMEs, not actual dynamic loader
resolution. A matching SONAME does not establish that the object
provides every required GNU symbol-version namespace. AMD's supported
[Ryzen AI Linux 1.9 runtime](https://ryzenai.docs.amd.com/en/latest/linux.html)
targets Ubuntu 24.04, while Arch/CachyOS's
[glibc](https://archlinux.org/packages/core/x86_64/glibc/) and
[libstdc++](https://archlinux.org/packages/core/x86_64/libstdc++/)
packages roll independently. A concrete extra prerequisite for a trusted
local AMD ORT library, provider, XRT or SHIM is availability of its
exact version requirements (e.g. GLIBC, GLIBCXX, CXXABI or other named
version namespaces). A version number printed by a package manager,
a higher-looking version, or a filename match alone is insufficient.
Do not install Ubuntu driver/system packages into CachyOS.

The [Linux Standard Base ELF versioning specification](https://refspecs.linuxfoundation.org/LSB_3.0.0/LSB-Core-generic/LSB-Core-generic/symversion.html)
and [loader startup sequence](https://refspecs.linuxfoundation.org/LSB_2.0.0/LSB-Core/LSB-Core/symstartseq.html)
describe the version requirements and definitions. The optional
`inspect(..., versions=True)` reuses this repository's actual ELF64
x86-64 PT_DYNAMIC/string table reader and additionally walks the
bounded GNU version-needed and version-defined structures
(`DT_VERNEED/DT_VERNEEDNUM`, `DT_VERDEF/DT_VERDEFNUM` via file-backed
PT_LOAD mappings). The opt-in validates every LOAD file/memory size,
file range, virtual overflow and alignment; PT_DYNAMIC must agree with
its declared file offset, and each dynamic string-table/version-record
span must have exactly one file-backed virtual mapping, including rejection
of partial/identical overlapping LOADs. It checks exact linked record counts, offsets,
string and index bounds, SysV ELF name hashes, dependency names and
primary definitions; it does not count the base SONAME marker as an
available version. No section-header assumption. Missing, malformed,
ambiguous or unsupported evidence is HOLD. Weak missing versions are
also treated conservatively as HOLD; private version requests are not
a public ABI pass.

## Explicit local commands

Run only on trusted, unchanged local files that have independent
release and SHA-256 provenance, identified by the existing SDK
manifest and direct ELF audit. No binary executes; no `ldd`, `dlopen`,
loader invocation, SDK import, network download, system mutation or
model inference. Resolve exact **real canonical** filenames first,
including usual distro SONAME aliases, and use the exact absolute
paths rather than symlink aliases. Never search arbitrary private
directories or guess a vendor provider filename.

```bash
# Replace with the actual explicit SDK artifact, not a guessed filename.
source=/trusted/actual-sdk-artifact.so
result=0
python3 -B tools/xdna-cachyos-runtime/elf_versions.py "$source" || result=$?
test "$result" -eq 3
```

This first command is inventory only, listing exact version-needed
SONAMEs and names. For each such SONAME, independently select one
actual trusted candidate using your exact SDK environment and the
existing direct dependency audit. Repeat with **every and only**
required candidate. For illustration, if the actual inventory lists
only libc.so.6 and libstdc++.so.6 (do not assume this):

```bash
python3 -B tools/xdna-cachyos-runtime/elf_versions.py "$source" \
  --candidate "libc.so.6=$(realpath /usr/lib/libc.so.6)" \
  --candidate "libstdc++.so.6=$(realpath /usr/lib/libstdc++.so.6)"
```

Choose the actual candidate in the reviewed local runtime, not a host
library chosen by version string. The selected candidate must be an
ordinary dynamic shared ELF object with exact SONAME. No automatic
candidate ordering, substitution, fallback or dependency package
installation. If another version-needed object is listed, explicitly
include it as well. If a candidate SONAME lacks a version requirement
it belongs to the existing direct audit, not this map. Repeat for
each relevant SDK/XRT/provider artifact and its actual direct
candidate objects; this tool does not traverse dependencies.

Exit 0 = all requested public **version names** are present in the
explicit candidate snapshots. Exit 3 = inventory only, any missing
name, private version request, missing/malformed/mismatched evidence
or no version requirements (no scope to verify). Output lists exact
required/missing names only, not the supplied paths.

This is a necessary **static diagnostic**, not actual symbol resolution.
It does not verify each dynamic symbol's version/index/definition,
relocations, ABI semantics, weak interposition, IFUNC, loader search
order/cache/transitive closure, Python extension ABI, dlopen or in-memory
library identity. A candidate can define the required version namespace
but omit a needed symbol. It cannot certify actual Ubuntu SDK
compatibility on Arch. Keep input files private, trusted and unchanged
during reading; this is not authentication against concurrent/adversarial
replacement. The exact native/Python provider/device/ABI gate and
mandatory actual all-NPU compiler/profile/counter qualification remain
separate. No vendor library or real XDNA run was tested in the cloud.

## Neutral verification

```bash
python3 -B -m unittest discover -s tools/xdna-cachyos-runtime -p 'test_elf*.py' -v
```

The version tests compile tiny neutral DSOs with a shared SONAME but
different version scripts, link a consumer against one, then verify
the correct candidate and refuse the wrong version without executing
any DSO. Malformed counts, hashes, invalid/overlapping LOADs, unmapped PT_DYNAMIC
and unsafe aliases fail closed. Existing
direct audit behavior is unchanged by default.
