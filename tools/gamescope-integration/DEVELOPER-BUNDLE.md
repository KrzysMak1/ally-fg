# Isolated developer Gamescope bundle (no installation or launch)

The [pinned compile workflow](COMPILE-CI.md) proves the real patched no-VR
Gamescope build, not a release. Its public CI deliberately uploads no
binary artifacts; the CI hashes are evidence, not a downloadable package.
This additional tool stages a **trusted retained local build** into a new,
separately named user-owned directory for later development. No command
here launches Gamescope, starts a gaming session, installs packages, changes
system files, activates WSI or selects an NPU model. The ordinary CachyOS
Gamescope remains untouched.

Accepted source profiles are exactly Stage **0–7**, **0–8** or **0–9** with
all corresponding ordered patches; Stage9 must match its exact qualified
patch SHA-256 `20367c52a7d47bcaf5d8933ba9459dd10d66c3d7d59eeb8efa057d145327cc4b`.
Any later stage or altered Stage9 patch is refused. Verification binds the
manifest's full patch-name set and SHA-256 syntax to the selected profile;
missing predecessors, extra overlays and relabeling Stage9 as an earlier
profile are denied. Serialized JSON key order is irrelevant; ordered patch
replay and compile-log order are checked separately at staging. The upstream revision is always
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. Actual Arch CI for Stage 0–8
passed **718/718** steps at ally-fg
`e41d11a9513863f265ed729efc42d32517dd6f82` in
[run 53207521365/job 164768550157](https://github.com/KrzysMak1/ally-fg/actions/runs/53207521365/job/164768550157).
ELF SHA-256 `dc6966d19b15949bd179086bed4961a8f7a72788af28828261e359d904270a3a`,
Build ID `557da7086b039e6e41aed55019440f02128dff52`, both generated shader
headers unchanged from the Stage 7 build. Actual Stage 0–9 compile/link also passed 718/718 at
`3b3fc1e174478beb06abf558cc15f7acf3e5ef3e` (tree
`5e47b75894e5f18aaf935faf2ffd0e07089a6300`) in
[run 53208312578/job 164771067928](https://github.com/KrzysMak1/ally-fg/actions/runs/53208312578/job/164771067928).
ELF SHA-256 `d8f84816f8e902faca12ce155585c7a47cc312523bc353d6d11d967bd184b45b`,
Build ID `bdd0a0d05f02a9cc402a5729e7216bedda2ad8e7`, both generated shader
headers unchanged: DualPyr `048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`,
RIFE `5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`.
This development tool has not staged either CI binary or run the real
patched executable.

## Inputs and exact provenance

Use a normal user's previously prepared disposable Arch build environment
with the same [compile workflow dependency contract](COMPILE-CI.md). See
[official Arch package files](https://archlinux.org/packages/extra/x86_64/gamescope/files/)
and [CachyOS Gaming Mode documentation](https://wiki.cachyos.org/configuration/gaming/):
the distribution already provides a compositor and session integration.
Do not replace, shadow or uninstall them. Current Arch packages roll;
the exact source pins and recorded local package list are reproducible
inputs, not a bit-identical package snapshot across future dates.

The existing build script keeps its private work tree. For a future
developer build, from **a trusted checkout of the exact selected stage
revision** and an environment already containing the required dependencies,
capture the whole successful compile console and retain the single work
directory:

```bash
set -euo pipefail
src_repo="$(pwd -P)" # trusted exact Stage 0–7, 0–8 or 0–9 source checkout
retain="$(mktemp -d "$HOME/allyfg-build-retained.XXXXXX")"
{ pacman -Q; RUNNER_TEMP="$retain" bash "$src_repo/tools/gamescope-integration/build-pinned-gamescope.sh"; } \
  2>&1 | tee "$retain/compile.log"
mapfile -t work < <(find "$retain" -mindepth 1 -maxdepth 1 -type d -name 'ally-gamescope-build.*')
test "${#work[@]}" -eq 1
```

This is the existing compile script's network/build behavior, not a download
performed by the stager. If a valid retained build already exists, **do not
rebuild**. For staging use the tool from its own trusted checkout (which
may be newer than the checkout used for the build). Choose the actual
stage profile, commit, retained work directory and new isolated output:

```bash
tool_repo=/absolute/trusted/ally-fg-tool-checkout
python3 -B "$tool_repo/tools/gamescope-integration/stage_developer_bundle.py" stage \
  --work-root "${work[0]}" --ally-root "$src_repo" \
  --ally-commit "$(git -C "$src_repo" rev-parse HEAD)" --stage-profile 0-9 \
  --compile-log "$retain/compile.log" --host-lib-dir /usr/lib \
  --output "$HOME/allyfg-developer-stage9"
python3 -B "$tool_repo/tools/gamescope-integration/stage_developer_bundle.py" verify \
  "$HOME/allyfg-developer-stage9"
```

Use the actual host's canonical native library directories (e.g. /usr/lib
on Arch). An alternate local build can explicitly supply other trusted
host directories. Do not copy Ubuntu system libraries into CachyOS.
An absent dependency, ambiguous candidate, nonrelocatable RPATH/RUNPATH,
wrong source/build profile or omitted evidence is HOLD. No fallback to a
different binary or profile. Do not supply an arbitrary binary or pretend
a CI SHA proves a local compilation.

The stager checks exact source HEAD, Ally-FG revision and ordered logged
patch digests, the original gitlink and wrap pins, and replays the patches
in a private temporary Git index/object directory using the upstream
objects read-only. Expected patched source postimages must match the
retained built tree, with no unexpected tracked/nonignored untracked
source changes, including each initialized submodule and wrap (only the
exact checked wrap Meson overlay is admitted). It checks the Meson no-VR options and the exact binary and
generated shader headers against the successful compile log. ELF64
x86-64 PIE main executable and actual GNU Build ID are verified; all
other selected binaries are checked as their appropriate dynamic ELF type.
Manifest hashes and source/patch/postimage evidence are recorded, not the
raw compile log or absolute private source checkout paths. The stager
does not authenticate the log, attest how the compiler produced bytes,
or prove ignored/generated build inputs are unmodified. Keep the retained
local build and log trusted and unchanged.

## Directory layout and dependency contract

- `runtime/src/gamescope-allyfg`: separately named patched binary. The
  ordinary system `gamescope` is never changed.
- `runtime/src/gamescopereaper`, `gamescope-type`, `gamescopectl`,
  `gamescopestream`: exact matching helper binaries.
- `runtime/layer/libVkLayer_FROG_gamescope_wsi_x86_64.so` and only the
  build-local shared libraries required by the direct local ELF dependency
  closure. Build-relative directories preserve admitted ORIGIN search
  paths; absolute/unknown/escaping or symlink-aliased directories and
  symlinked initial ELF artifacts are rejected rather than
  rewriting binary bytes. No OS, runtime SDK, model weights, context cache,
  GPU driver or vendor library is copied.
- `inactive-wsi/`: relocated copy of the exact pinned x86-64 WSI JSON
  template. [Khronos loader rules](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderLayerInterface.md)
  resolve relative library paths relative to their manifest; its bundled
  library path is relative, but the manifest remains outside default
  loader discovery locations. The original build JSON is evidence only.
  No implicit layer directory is installed, no loader variable is set,
  no layer is enabled. No 32-bit WSI build is implied.
- `share/gamescope/scripts/`, `looks/`, licenses and notices: exact local
  source assets for this developer bundle, not system resources.
  Meson's normal install script deletes/replaces previously installed
  script/look directories; the stager deliberately never runs it.
- `evidence/`: generated compute headers and original WSI manifest.
  `manifest.json`: per-file SHA-256, byte count and mode, build identity,
  exact patch/postimage digests, dependency candidates and all runtime/
  hardware/installation/activation flags false.

The direct dependency contract follows build-local DT_NEEDED through exact
ORIGIN paths, validates named host candidates without executing ldd or the
binary, and does not copy host libraries. It does NOT prove actual loader
cache, transitive host dependencies, symbol-version availability,
dlopen/WSI/driver selection or cross-machine compatibility. Host candidate
Build IDs are observations, not compatibility guarantees. A new target
must repeat dependency checks and physical acceptance. Gamescope's compiled
script directory and reaper PATH lookup would require explicit private
environment setup for a future authorized invocation; no launcher is
generated. The bundle is local developer material, not a redistributable
Arch package or product release. Future public redistribution requires
a separate comprehensive dependency/licensing review.

## Integrity and rollback

Output is a new private directory with non-setuid file modes. The real
canonical parent must be current-user-owned and not group/world writable.
The root and every expected subdirectory are current-user mode 0700;
manifest and data mode 0600, binaries mode 0700. No aliased directory paths.
It is staged in a unique sibling directory, verified and published using Linux atomic
no-overwrite rename. Any failure removes only that private partial staging
directory. Existing output is refused and left untouched. Re-run
`verify` to detect altered/missing/extra files or directories (even empty), symlinks,
foreign ownership or mode changes.
This local manifest is not a publisher signature. Rollback is simply to
discard the newly created isolated bundle when no process is using it;
there are no global system changes to undo. Never move it over an existing
system Gamescope or loader directory.

```bash
python3 -B -m unittest discover -s tools/gamescope-integration \
  -p test_stage_developer_bundle.py -v
```

Tests use only neutral local ELF files and a tiny synthetic compiled DSO,
synthetic Git/source/log manifests, inactive WSI JSON, actual atomic
publication, tampered files and failed-publication cleanup. No compositor,
capture, model, physical device, system installer, permissions modification
or game is executed. Steam process lease/Quick Access preference and exact
source selection remain separate diagnostics; no launch integration or
actual NPU/presentation scheduler is qualified by this bundle.
