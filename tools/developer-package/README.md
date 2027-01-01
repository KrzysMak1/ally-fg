# CachyOS local developer components (inactive)

**Build/inventory only.** This is not a distributable Arch package, a
`PKGBUILD`, a release installer, a Steam shortcut, or an active frame
generation session. Keep the system Gamescope, Desktop/Gaming Mode and
Decky Loader untouched. Physical XDNA, capture, compositor ordering,
latency, VRR and actual Decky integration remain HOLD.

The three components are intentionally kept separate:

| Component | Exact retained inputs | Intended private package layout |
|---|---|---|
| Rust diagnostic CLI | `target/release/ally_fg`, Cargo.toml, Cargo.lock | `cli/bin/ally-fg-diagnostic` |
| Decky preferences | `tools/steam-decky-plugin/{plugin.json,package.json,main.py,dist/index.js}`, pnpm lock and Rollup config from the same source | `decky-UNINSTALLED/Ally-FG/` |
| Gamescope | Independently staged and verified existing developer bundle (exact Stage 0–7/8/9 source profile) | Keep its entire existing bundle intact, including separately named `runtime/src/gamescope-allyfg` and inactive WSI JSON |

These are proposed names in a private local layout, not installed locations.
Do not place anything in /usr, Steam's plugin directory, default Vulkan
layer directories, or on PATH. Do not copy the CLI over the upstream
Windows executable. Keep root MIT license and third-party notices with
the local source/build evidence. No model, proprietary cache, vendor SDK,
OS driver, package dependency tree or installed Steam files are bundled.
The Decky layout is a candidate frontend/backend artifact set, not a
claim that a particular Decky Loader accepts/installs it.

## Build-only commands on a prepared local CachyOS environment

Use a normal user's trusted, clean checkout of this repository and an
already prepared toolchain. The [Linux CI](../../.github/workflows/linux-ci.yml)
uses Rust stable for the locked Linux CLI. Decky uses official
[frontend build instructions](../steam-decky-plugin/FRONTEND.md) and
pnpm 9.15.9, with exact direct Decky API 1.1.3, UI 4.12.1, Rollup
plugin 1.0.2, Rollup 4.53.3, TypeScript 5.6.2 and tslib 2.7.0.
The lockfiles pin the complete dependency graph. Arch/CachyOS roll
toolchain packages; record the actual local rustc, Cargo, Node, pnpm
and package versions instead of asserting an unsupported fixed host
package snapshot. All build dependencies must already be locally
available; no vendor downloads, no sudo, no loader installation.

Run only from the actual source checkout, with a new private evidence
directory outside it (the inventory refuses dirty/unignored source).
Use an already available pnpm executable, not an auto-downloading
Corepack shim. If dependencies are not already prepared, stop and prepare
them separately under the locked, audited frontend instructions. These
commands do not install dependencies or start the plugin:

```bash
set -euo pipefail
umask 077
root="$(pwd -P)"
commit="$(git rev-parse HEAD)"
test -z "$(git status --porcelain=v1)"
evidence="$(mktemp -d "$HOME/allyfg-components.XXXXXX")"
{ printf 'ally-fg-source=%s\n' "$commit"
  rustc -Vv; cargo -V; node --version; pnpm --version; pacman -Q
  test "$(pnpm --version)" = 9.15.9
  cargo test --release --locked --offline
  CARGO_TARGET_DIR="$root/target" cargo build --release --locked --offline
  (cd tools/steam-decky-plugin
   pnpm typecheck
   pnpm test
   pnpm build
   pnpm test:startup)
  python3 -B -m unittest discover -s tools/steam-decky-plugin -p 'test_*.py' -v
} 2>&1 | tee "$evidence/build.log"
test -z "$(git status --porcelain=v1)"
```

Project build scripts and already prepared dependency code are trusted
local inputs; offline Cargo is not an OS-level network sandbox. No
application runtime, vendor inference or actual game is launched.
The test suites are neutral source/API diagnostics.

For **Gamescope**, use the separate
[existing developer stager](../gamescope-integration/DEVELOPER-BUNDLE.md)
against a trusted retained build from its exact qualified Stage revision.
Do not rebuild if the retained tree already exists. The existing pinned
compile script has its own explicit build/network behavior; the new
inventory never runs that script. The CI's published ELF hashes are
evidence, not a downloadable binary archive. Do not substitute system
Gamescope or any differently patched build. Retain the whole verified
bundle with its manifest, separate upstream and Ally-FG source commits,
patch profile and dependency candidate evidence.

## Read-only manifest of independently retained components

From the same clean CLI/QAM checkout, supply the existing Gamescope
bundle directory (actual canonical absolute path) and actual build log:

```bash
gamescope_bundle="$HOME/allyfg-developer-stage9" # existing verified private bundle
python3 -B tools/gamescope-integration/stage_developer_bundle.py verify "$gamescope_bundle"
python3 -B tools/developer-package/inventory.py \
  --commit "$commit" --build-log "$evidence/build.log" \
  --gamescope-bundle "$gamescope_bundle" > "$evidence/components.json"
```

Only exit 0 produces a manifest; nonzero is HOLD. The shell can leave an
empty output on refusal, so retain it only after successful command
completion. The tool does not copy, install, execute or modify the
artifacts. It checks exact checkout HEAD and clean tracked/unignored
source before/after, bounded canonical regular-file SHA-256/size
snapshots, actual x86-64 dynamic ELF metadata and Build ID, no privileged
plugin flags, exact reviewed direct versions and lockfile hashes. It
calls the existing Gamescope bundle verifier, then independently binds
its main executable hash/size/Build ID to its manifest. The manifest
records the three distinct local layout roles, and the build log hash
without exposing its contents or absolute locations. A retained Gamescope
source revision can differ from the CLI/QAM checkout: its own exact
qualified profile and provenance are recorded separately.

This is **inventory**, not binary source attestation, package signature,
atomic snapshot across three directories, loader/dependency resolution,
or protection against a concurrent writer replacing paths between hash and
metadata reads. Keep the retained input directories private and unchanged
during inspection; do not inventory adversarial or live-mutating trees.
It is also not proof an arbitrary JS file was produced by Rollup. Retain trusted
build inputs, exact output directories and logs; repeat inventory after
any change. The tool checks existing bytes only and does not prove a
compiler produced them, ignored build inputs were unchanged, or that
the target loader will accept them. Manual layout names do not authorize
a subsequent launch. No bridge, neutral FFI, model or hardware runtime
is activated by this manifest. All runtime/installation/qualification
flags stay false. A real package/distribution decision needs separate
dependency/licensing review, target-device acceptance and explicit
integration. To discard these diagnostics, remove only the isolated
local build/evidence directories after no process is using them.

```bash
python3 -B -m unittest discover -s tools/developer-package -v
```

Neutral tests use a known local ELF, private synthetic bundle manifest,
actual Gamescope integrity verifier, exact clean synthetic Git checkout,
and mock JS/config; they test wrong evidence and unsafe files without
executing the components. No physical target hardware is required.
