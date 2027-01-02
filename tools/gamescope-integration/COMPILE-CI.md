# Pinned Gamescope compile-only CI

The [Gamescope pinned compositor compile workflow](../../.github/workflows/gamescope-compile.yml)
is a separate qualification from the existing local source/mock tests. It
runs the genuine patched compositor and WSI build on a standard public
GitHub hosted Linux runner, in a disposable Arch base-devel container.
It does **not** install or launch Gamescope, bind DRM or Wayland, start
a session, run an NPU model or validate actual GPU capture/presentation.
A successful compile still leaves those runtime and hardware gates open.

The job is manually dispatchable, or runs on main pushes changing the
actual Gamescope integration source/patches or compile workflow/script.
It cancels superseded builds on the same ref, has a 45-minute limit, uses
read-only repository permissions and no secrets, and skips private
repositories. Per [GitHub's billing documentation](https://docs.github.com/en/actions/concepts/billing-and-usage),
standard runners on public repositories are free; this workflow selects
only the standard `ubuntu-latest` runner and uploads no artifacts/cache.

The exact [upstream Arch CI workflow](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/.github/workflows/main.yml)
uses an Arch base-devel container, current pacman packages, and GCC
with `--werror --auto-features=enabled`. The no-VR variant disables input
emulation and OpenVR. Our compile script verifies the exact upstream
commit and six relevant gitlinks individually; the unused OpenVR gitlink
is verified but never fetched. It does not recursively initialize
unrelated ReShade dependencies. The exact upstream GLM/stb wrap commits
and applied Meson overlay files are checked, and configure uses
`--wrap-mode=nodownload` plus forced source fallbacks for libliftoff,
vkroots, wlroots and libdisplay-info. No silently different version is
used for those source dependencies. The other distro dependency
versions are logged; Arch's rolling package set and its image tag are
not a bit-for-bit reproducible package snapshot.

Pinned upstream source hashes are verified using the existing probe,
then stage 0, stock-command stage 1, nested feedback identity stage 2 and
raw import capability evidence stage 3, then the Stage 4 optional
stock-command compute diagnostic are checked and applied in order. All
eight Stage 0–4 embedded headers and the embedded compute shader must
match the standalone sources exactly before applying the Stage 5 raw
SDR correction (new admission header also compared exactly), then
Stage 6 stock composite feedback identity overlay, then the Stage 7
separate RIFE aligned-corner input diagnostic, Stage 8 private reduced
pair/atomic focus revocation and Stage 9 full native plus reduced A/B
ownership diagnostic. All ten patches are applied with checks in order.
Stage 2 metadata, Stage 3 per-image format and Stage 4/7/8/9 diagnostic
gates remain explicit opt-in. Both distinct compute
shaders are compiled by the actual Meson generator, and their generated
C headers are checked for presence and hashed after the full build. No hardware
capture or inference is executed by this compile job. Stage 2's stock
feedback ownership fix does not add or evict stock feedback requests.
The previous stage 0+1 source compile passed
on public run [53194491050](https://github.com/KrzysMak1/ally-fg/actions/runs/53194491050)
(job 164727223880, 716/716 steps, executable SHA-256
`4840b3c03ce0c9d711a9822642bd5436ae7e0310c8cd862f4903b6a2fac3e907`).
The subsequent Stage 0–2 full build at ally-fg
`a3d79a754e9c5c638843e1734a50d1b6523a93fa` passed on public run
[53195257969](https://github.com/KrzysMak1/ally-fg/actions/runs/53195257969)
(job 164729719204, 716/716 steps including `Link src/gamescope`,
x86-64 PIE ELF SHA-256
`315b529b4815a9a2cb44258949ddd2501ec179f58691d6934ed05608f8e4ee3a`).
Stage 0–3 subsequently passed at ally-fg
`8446bed58a2a56deed56a1f110e98849f50500d0`, public run
[53197257326](https://github.com/KrzysMak1/ally-fg/actions/runs/53197257326)
(job 164736009405, 716/716 steps, ELF SHA-256
`b2793e9817e19d0efb227673939207114359182794a4f0c0371552b545379ab3`).
Stage 0–4 subsequently passed at ally-fg
`1c1451ba2c345e14630658232b4647b1b5dec161`, public run
[53198766999](https://github.com/KrzysMak1/ally-fg/actions/runs/53198766999)
(job 164740838431, 717/717 steps, ELF SHA-256
`b2e1b79b299e124a66d06eae77b91bc5d232eb30f6394083c9ee5067106078ee`).

**Stage 0–6 actual full compile and link passed** at ally-fg
`22f59c25a58b9a176a22e4001f80351a85f471d8`, exact upstream
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, public run
[53200779070](https://github.com/KrzysMak1/ally-fg/actions/runs/53200779070)
(job 164747195874, 717/717 steps, real executable link). ELF SHA-256
`f670e3bb1614745c677ddd4f018ee313155a176d911c9084c767248462bcb78c`,
Build ID `399573f8f1522cfc4b728192300f4fabfa1c551c`, actual Meson-generated
shader header SHA-256
`048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`.

Stage 7 is a separate [RIFE input source candidate](STOCK-RIFE-INPUT.md).
The updated compile script applies it after Stage 6, compares the exact
new profile/header and shader and the unchanged original DualPyr
shader, then requires both actual Meson-generated headers.

**Stage 0–7 actual full Arch compile and link passed** at ally-fg
`234bbb45727bd8729c01d933044196dcfa7fed01`, exact upstream
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, public run
[53205943572](https://github.com/KrzysMak1/ally-fg/actions/runs/53205943572),
[job 164763582147](https://github.com/KrzysMak1/ally-fg/actions/runs/53205943572/job/164763582147),
718/718 steps including the actual executable link. ELF SHA-256
`9cc975729c177dc06ea9e52ab37de57d86f7eb904cb6e969987cacc8ad2f26f9`,
Build ID `022b2196e1e8730db0bd5104f2d3eb2358a0ac46`, actual Meson-generated
RIFE shader header SHA-256
`5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`.
Independent exact source checks passed 38/38 and the embedded RIFE
shader passed 6/6 actual software Vulkan tests. The build did not execute
these diagnostic fixtures or run the compositor, model or hardware.

Stage 8 is a separate [reduced-pair source candidate](STOCK-RIFE-REDUCED-PAIR.md).
The compile script applies it after Stage7 and compares the exact embedded owned-pair header.
**Stage 0–8 actual full Arch compile and link passed** at ally-fg
`e41d11a9513863f265ed729efc42d32517dd6f82`, public run
[53207521365/job 164768550157](https://github.com/KrzysMak1/ally-fg/actions/runs/53207521365/job/164768550157),
718/718 steps. ELF SHA-256
`dc6966d19b15949bd179086bed4961a8f7a72788af28828261e359d904270a3a`,
Build ID `557da7086b039e6e41aed55019440f02128dff52`. Both generated shader
headers matched the prior compile. Separate pinned-source checks passed
43/43; no physical NPU or compositor execution.

Stage 9 adds the separate [full native/reduced pair diagnostic](RIFE-STAGE9-FULL-DIAGNOSTIC.md), exact patch SHA-256
`20367c52a7d47bcaf5d8933ba9459dd10d66c3d7d59eeb8efa057d145327cc4b`.
The script compares the exact three new embedded headers and unchanged
Stage8 metadata and both shaders. **Stage 0–9 actual full Arch compile
and link passed** at ally-fg `3b3fc1e174478beb06abf558cc15f7acf3e5ef3e`
(tree `5e47b75894e5f18aaf935faf2ffd0e07089a6300`), public run
[53208312578/job 164771067928](https://github.com/KrzysMak1/ally-fg/actions/runs/53208312578/job/164771067928),
718/718 steps. ELF SHA-256
`d8f84816f8e902faca12ce155585c7a47cc312523bc353d6d11d967bd184b45b`,
Build ID `bdd0a0d05f02a9cc402a5729e7216bedda2ad8e7`.
Same actual Meson-generated DualPyr shader-header SHA-256
`048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`
and RIFE shader-header SHA-256
`5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`.
Independent exact source tests passed 47/47; separate actual software shader
qualification remains 6/6 for the identical shader. No actual game capture,
Steam/Decky integration, model, physical hardware or generated presentation
was executed by the compile job.

These are exact source/build qualifications only. Stage 3's evidence
gate is not proof of actual DMA-BUF importer behavior or target driver
support; Stage 5/6 color and feedback association does not establish
actual capture or generated presentation. Stage 7's private reduced-only
input diagnostic is not full-resolution A/B retention or an NPU handoff.
Stage 8/9 add private owned pair and full native source diagnostics; their
checksum data is not a production worker handoff. Later standalone allocator,
worker, coordinator and renderer components are not part of this stock
compositor compile authority. No redundant
source/mock test suite is executed by this compile job. Meson builds the
ordinary full no-VR compositor configuration (DRM/Wayland/WSI/PipeWire)
with the source's actual C++23 and no-exceptions build flags. Input
emulation, benchmarks, OpenVR and executable unit tests are omitted for
this compile-only qualification. Source or dependency failures fail the
job; Meson and compiler output stays in the job log including tail
diagnostics on failure. No successful binary is claimed before the job
actually builds the executable.

The WSI layer requires Vulkan-Headers >=1.4.335. The pinned source also
requires Wayland server >=1.23, libdrm >=2.4.113, wlroots 0.20.x,
libdisplay-info 0.4.x, libliftoff 0.5.x and libavif >=1.0.
The [official Arch wlroots0.20 package](https://archlinux.org/packages/extra/x86_64/wlroots0.20/),
[libdisplay-info package](https://archlinux.org/packages/extra/x86_64/libdisplay-info/)
and [Vulkan headers package](https://archlinux.org/packages/extra/any/vulkan-headers/)
were checked as compatible major versions at workflow preparation;
the actual runner's resolver and Meson checks remain authoritative.

For a separate disposable Arch build environment that already has the
workflow's packages, the same source-build entry point is:

```bash
bash tools/gamescope-integration/build-pinned-gamescope.sh
```

This command downloads the pinned source/dependencies and compiles into
a new temp directory; don't run it against an installed compositor.
It requires sufficient disk and network access. The workflow does not
test actual display, NPU, release timeline lifetimes, or scanout. A
subsequent nested compositor run with validation layers and controlled
explicit-sync frames is an independent gate. See [STOCK-SNAPSHOT.md](STOCK-SNAPSHOT.md).

## Independent experimental overlay compile matrix (runtime still HOLD)

The existing unqualified invocation and `--profile stage9` both retain
exact Stage0–9. The separate public-only
[experimental overlay compile workflow](../../.github/workflows/gamescope-experimental-compile.yml)
uses the same pinned upstream source/dependencies, separate no-VR builds,
no install/launch or artifact upload, fail-fast disabled and seven independent
profiles. Its main-push paths are limited to the exact experimental
patch/header/profile scripts and workflow, or manual dispatch. Each job starts
with a fresh Stage9 tree. No experimental profile changes the default build.

- `--profile viewport-metadata-only`: after Stage0–9, check exact overlay
  SHA-256 `49500395e267a845e6672efbaf10a44f7b806a6acb048aea342e6003090291fe`,
  apply and compare embedded metadata header. No viewport sampling, global
  advertisement or production activation.
- `--profile drm-passive-macro-only`: after Stage0–9, check exact overlay
  SHA-256 `c8133ca7b3e8080eafaadd30d1d2beff7929b3ba72f8f471165437e6bd880beb`,
  apply and compare both embedded headers. Meson's built-in `cpp_args`
  adds `-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT` **only** for this build;
  the actual generated `DRMBackend.cpp` compilation command must contain
  exactly that macro and no conflicting form. The viewport profile must
  have none. This is a compile-only test of the previously guarded
  experimental source, not a launch or runtime environment opt-in.

- `--profile early-source-owner` applies the pinned owner inspection patch
  after verifying the complete Stage9 steamcompmgr.cpp preimage. This and
  the separate exact-commit-origin patch need --unidiff-zero. The job copies the pinned early_source_owner.hpp
  and defines ALLYFG_INSPECT_EARLY_SOURCE via Meson cpp_args. It does not
  grant an image lease or change the owner implementation.
- `--profile exact-commit-origin` is the separate Stage9 alternative to
  early-source-owner, never combined with it in any profile. The ordinary
  exact-origin profile stops at its own overlay; it is also the sole
  prerequisite for the separate backend-release-observation compile. It checks
  both exact Stage9 commit.h/steamcompmgr.cpp preimages, the exact-origin
  patch SHA-256 `b62e7a620a22b6bc38c8cf5f6e09f8c1585925172d56e95e3e501813af8d3e58`,
  both copied headers and exact postimages. Meson's built-in cpp_args
  defines `ALLYFG_EXACT_COMMIT_ORIGIN` alone for this profile, consistently
  across every Gamescope C++ target command; changing commit_t layout
  requires a fresh build. Post-build verification compares actual Ninja
  C++ target objects to the compiler database, requires valid object
  dependencies and checks commit.h plus both headers for commit.cpp,
  steamcompmgr.cpp and wlserver.cpp and any additional consumers. This
  compile-only profile has no source/presentation authority; its actual
  hosted build evidence is recorded below.
- `--profile viewport-sample` verifies the metadata-only intermediate tree
  before adding the diagnostic sample patch. Its third generated header
  must be cs_allyfg_viewport_sample.h. No experimental C++ macro is
  enabled. No runtime opt-in variables or global protocol are enabled.
- `--profile viewport-logical-overlay` applies only the exact Stage9 →
  metadata → sample → logical prerequisite chain in a fresh tree. It
  consistently defines `ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT`
  across all Gamescope C++ target commands, checks the six selected TUs
  and actual Ninja dependencies of every layout consumer, and regenerates
  the same three shaders. It is an inactive private Stage4 tile alternative,
  not stock rendering or a production launch option.
- `--profile backend-release-observation` applies only the exact Stage9 →
  exact-commit-origin → release-binding observation chain. It checks the
  exact-origin intermediate plus the release patch SHA-256
  `488cae88dcb6724c9c0fd26a339e4d857042223fb31a9dda4fac2f7320de833f`
  and runs the strict pinned lifetime-fragment fixture on the already
  prepared intermediate source. Meson's built-in `cpp_args` requires both
  `ALLYFG_EXACT_COMMIT_ORIGIN` and `ALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION`
  exactly once across all Gamescope C++ target commands, checks seven
  named TUs and actual Ninja dependencies of both `commit.h` and
  `backend.h` layout consumers, and regenerates the same two Stage9
  shaders. This is observation-only; even a matching binding remains
  `ReleaseTimelineIsolationUnproven`. See [the HOLD rationale](RELEASE-BINDING-OBSERVATION-HOLD.md).
  No actual full compile of this new profile is asserted here.

The reviewed SHA-256 manifest covers the Stage9 integration files, the
unchanged pinned backend header/implementation and profile-specific
changes. Re-review those hashes on any source revision.
Run `python3 test_compile_profiles.py /path/to/stage9` to exercise all seven
source overlays and negative compiler database fixtures. Each CI leg runs
only its own fixture. Where Ninja is available, each layout fixture
also enumerates a real (intentionally unbuildable) Ninja target graph,
removes the extra C++ TU only from its compiler database and requires the
specific layout target-set mismatch before any ELF check. If local Ninja
is unavailable that graph-specific test explicitly skips; source/argv
checks remain. Hosted runs pass `--require-ninja` and must execute it; no
silent skip is accepted. These fixtures cannot count as a successful build.

Before and after the real Meson build the verifier checks the actual
steamcompmgr, commit, wlserver, rendervulkan and DRMBackend C++ commands
for unique source and object paths and the exact macro selection. After
compilation it requires ELF objects, current Ninja dependency records and
the selected overlay headers. The renderer must include precisely the
expected AllyFG generated headers. Each is regenerated with the same
compiler and byte-compared, and each shader passes spirv-val. The normal
linked executable check remains mandatory. The historical results below
cover only their listed revision and profiles; no unreported build result
is implied.

### Actual hosted full compile matrix, exact revision

At ally-fg `460d8b6aa774eafec209db1407a58b38231de589`, all three separate
Arch no-VR builds actually completed **718/718** steps and linked the real
Gamescope executable. The two experimental jobs logged the actual Meson
`DRMBackend.cpp` compiler argv macro occurrences **1** (DRM) and **0**
(viewport); these are compile flags, not runtime activation.

| Profile | Hosted job (success) | ELF SHA-256 | GNU Build ID |
|---|---|---|---|
| Standard Stage0–9 | [run 53216233121/job 164796198396](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233121/job/164796198396) | `16a729deb50a3b0834e149e091299a55f65dba4c51041b4c03f7472a7b6755b3` | `98557f60adf6904ac691487e20227cba657c00b4` |
| DRM passive macro only | [run 53216233160/job 164796199021](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233160/job/164796199021) | `ac641989fd88c6690f58d192d3c55b2314de367e04d9cb1d87fc7ddffe42f126` | `a510bbabe8c045c3e02efd2f1d543e1336c2076d` |
| Viewport metadata only | [run 53216233160/job 164796199028](https://github.com/KrzysMak1/ally-fg/actions/runs/53216233160/job/164796199028) | `76c2b9ef4bf54451cd527e0f347d3f86fc2adcf47bd4ea40f28f6e19337d9fd3` | `fdae690f2722cbffbf335447bb921679ac5a22ab` |

All three job logs independently record the same embedded shader source
SHA-256 fingerprints: DualPyr `a1b30741354c82f992191c427afa57d27f2e38106b3b016dfca1cffd768d79e6`,
RIFE `558e4dd2184882758637ea75f1e4b272899ca7ea40d7039b79aacccb683f47fa`.
All three also generated the identical Meson shader headers:
DualPyr `048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`,
RIFE `5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`.

Source application/static tests and these full compile/link results are
distinct from actual driver/Steam/NPU/presentation qualification. No
binary was installed or run, no generated-frame or viewport-global
activation, no device or model execution, and no combined overlay build.
The standard Stage9 local bundle contract stays unchanged; the
experimental overlays are not accepted as that standard profile.

### Five-profile hosted full build and post-build verification

At ally-fg `58b3aa2a87ffbae744983503498395d897723c37`, the standard build and all four independent
experimental jobs succeeded. The viewport-sample leg builds its expected
third shader (719 steps); every other leg links at 718/718.

| Profile | Steps | Hosted run/job (success) | ELF SHA-256 | GNU Build ID |
|---|---:|---|---|---|
| Stage9 | 718/718 | [53219653502/164807008555](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653502/job/164807008555) | `2ac7b107accd4b93db0aca3f27521ccf6950c147263948b599faf6bbd2a47707` | `a60acd136a3c045ce939239c766e69bca48bfa03` |
| DRM passive macro | 718/718 | [53219653432/164807007941](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807007941) | `83879dad05dc6d2cc566c320f1f5becfcf02f733752a10b93faf62f05ea47256` | `ec6a85048385ca398ff0edadaa22cf3d74109127` |
| Early source owner | 718/718 | [53219653432/164807008108](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807008108) | `86f8e1ad633a4626e1cd04c9ec94e88b3dcb47162bc2f4771e913a38c86cda15` | `7412b69f6e7b2f5b386179aabd1a432ec4e91197` |
| Viewport sample | 719/719 | [53219653432/164807008224](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807008224) | `c86e4f1920806a7037801cc674a6750d5aa1e08c259cfb3bce2337040f9c67bd` | `0844bb12d6ce7f155678fc6d66e3a3192659e89d` |
| Viewport metadata | 718/718 | [53219653432/164807008342](https://github.com/KrzysMak1/ally-fg/actions/runs/53219653432/job/164807008342) | `35079eed48e9b50d790c2cc4fcfa09f2546c46a9ce5c27b2ad3db161d59c10f9` | `930b6b9949d51e71fce42a915df7fa36875b1c12` |

Each experimental log records successful post-build source-image and actual
TU/object verification: DRM 28, early-source-owner 27, viewport-sample
31 and viewport-metadata-only 27 images. All four verify the five actual
Gamescope objects (steamcompmgr, commit, wlserver, rendervulkan,
DRMBackend); the exact verifier requires ELF objects, valid Ninja deps,
used overlay/generated headers, exact generated compile argv, byte-identical
shader regeneration and spirv-val. The DRM leg requires exactly one
`-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT` per selected TU and no early
macro; the early leg exactly one `-DALLYFG_INSPECT_EARLY_SOURCE` and no DRM
macro. Both viewport legs require neither macro. Standard Stage9 has its
normal build/link/hash checks, not the experimental post-build verifier.

All five logs record the same generated DualPyr and RIFE header hashes
listed above. The viewport-sample verifier additionally records
`cs_allyfg_viewport_sample.h` SHA-256
`e4c1732a0beb9dbf59187db109d7b6325f6d7d05f7cb680f6e7e85ab927e5f3e`;
its corresponding source image in the exact verified manifest is
`bae52b1e67508aa97bb3b12703272641262826df73269abeebe4f6b5e0ec4bb8`.
The viewport-sample profile deliberately includes its metadata prerequisite;
no other experimental overlay combination is qualified. All are compile-only,
no install, compositor run, real capture/lease, display/DRM events, Steam,
physical XDNA or model inference, and no generated presentation. Ordinary
Stage9 remains the default and (among these profiles) the only Stage9
bundle target.

### Additional exact-commit-origin full build

At ally-fg `65ce313040cc674d09bb244272430837bd3acf6a`, [run 53220449162/job 164809545555](https://github.com/KrzysMak1/ally-fg/actions/runs/53220449162/job/164809545555)
succeeded: actual Arch no-VR **718/718** steps, linked executable SHA-256
`03658c431dc7887f8fb2d70109b09cc7c3ddf4334f0b863681fea41cf4782ddf`,
GNU Build ID `0a86ccb7961712e442e310cdc117ab8688d676a1`.
The log records the real omitted-extra Ninja layout-target refusal fixture
PASS, 28 exact source images before/after, exact origin layout macro on
all 40 Gamescope C++ commands and actual post-build Ninja dependencies
on three consumers. The five selected translation-unit/object checks
passed; the two regenerated/validated shader-header hashes are unchanged:
DualPyr `048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`,
RIFE `5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`.
All five experimental jobs in that run and the separate [standard Stage9
job](https://github.com/KrzysMak1/ally-fg/actions/runs/53220449142/job/164809545212)
reported success; this addition records the newly qualified origin profile
without replacing the existing historical five-profile evidence.
The exact-origin layout change is isolated, not combined with early-source-owner
or another overlay. It remains an observation-only source prerequisite:
no real commit/source lease, owner handoff, capture, NPU inference,
compositor execution or generated presentation was established.

### Additional viewport-logical-overlay full build

Actual hosted full Arch `viewport-logical-overlay` at ally-fg
`544fdf36023b2289f9574063335e4babf0ce55af`, [run 53225013841/job 164824419757](https://github.com/KrzysMak1/ally-fg/actions/runs/53225013841/job/164824419757),
linked **719/719** steps. ELF SHA-256
`539ffc47c5b2023989c3a8831181051e975bc4bea3f5e6ced4ce3cf5a0bdb039`,
Build ID `5177e00c702266249c378772deee090f4f7be1aa`. The real omitted-extra
Ninja graph refusal fixture passed. The post-build verifier confirmed 33
exact source images, six named Gamescope translation units, the exact
layout macro on all 40 Gamescope C++ commands, valid Ninja dependencies
on 16 actual consumers and the three regenerated/validated shader headers:
DualPyr `048cda7aa76e7a533337637c1b0fbd026d8358df438b0a693ad6b3ebc327c9e6`,
RIFE `5f3c05446ea79ac8b24eac6d408aba7061613d9ef633836b99df0f81c6d506ee`,
viewport `e4c1732a0beb9dbf59187db109d7b6325f6d7d05f7cb680f6e7e85ab927e5f3e`.
All six experimental jobs in that run succeeded; standard Stage9
[compile run 53225013950](https://github.com/KrzysMak1/ally-fg/actions/runs/53225013950)
also succeeded. This is separate compile/link evidence, not activation.

The same revision's ordinary [Linux-tools job 53225013857/164824419543](https://github.com/KrzysMak1/ally-fg/actions/runs/53225013857/job/164824419543)
failed the new 16-tile fixture step after the exact shader hash and
compiler output. The logs do not establish completion of all 16 hosted
tiles at that revision; the earlier local neutral software results are separate.

At ally-fg `ef2346762f3961e8991bbea65f22a8f693c619b0`, the corrected
[Linux-tools run 53226228797/job 164828398146](https://github.com/KrzysMak1/ally-fg/actions/runs/53226228797/job/164828398146)
passed all 16 actual neutral software Vulkan tiles (cases 0–15), each with
393,216 bytes and maximum one 8-bit channel value error. All eight
outside-crop poison comparisons were byte-identical; the validation-error
and synchronization-hazard gate passed (informational deprecated-layer-
settings warnings only). Full Linux CI and [Windows CI](https://github.com/KrzysMak1/ally-fg/actions/runs/53226228766)
also succeeded. The earlier failed run's actual artifact is unavailable,
so the precise original failure cause is not independently established.
Hosted neutral tile evidence is now PASS, not stock runtime qualification.
No runtime source/command lease, stock display behavior, actual generated
present or physical NPU is qualified.

### Independent composite-gpu-copy candidate

An eighth experimental job checks the exact Stage9 → viewport metadata →
viewport sample → composite GPU-copy overlay. It passes
`-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY` to every Gamescope C++ target,
verifies the entire Ninja target set and transitive rendervulkan.hpp layout
dependencies, requires the actual copy owner header in both steamcompmgr.cpp
and rendervulkan.cpp, and checks all three existing generated shader headers.
The strict exact-source/mock copy/barrier/cap fixture runs on the sampled
preimage before applying the final overlay. Source checks detect missing,
additional or altered profile images, and wrong or omitted layout macros.
Other profiles (including ordinary Stage9) do not select the new macro.
See [COMPOSITE-GPU-COPY-HOLD.md](COMPOSITE-GPU-COPY-HOLD.md) for the narrow
display-domain source seam. Hosted full compile/link and runtime remain HOLD
until independently observed; local source and synthetic argv/graph fixtures
do not qualify either.

The composite-copy profile additionally requires the actual software Vulkan
primitive fixture before its final overlay is applied. The existing disposable
Arch job installs only for this profile the official
[vulkan-swrast](https://archlinux.org/packages/extra/x86_64/vulkan-swrast/)
and [vulkan-validation-layers](https://archlinux.org/packages/extra/x86_64/vulkan-validation-layers/)
packages, verifies the package-owned lavapipe manifest, and explicitly runs
the pinned sampled-preimage fixture with both loader variables and validation
pinned. No second checkout. The strict result requires 12 exact readbacks
(33,708,176 bytes), no positive validation errors, and a specific
SYNC-HAZARD-READ-AFTER-WRITE diagnostic in the separately compiled tiny
negative case. Missing dependencies or diagnostics fail the job. Local
compile-only use without the explicit hosted fixture switch still runs the
existing source/mock fixture. Neither mode runs the Gamescope executable,
accesses a physical GPU/ROG, executes a model, or presents any frame.

### Ninth independent composite-reduced profile

The separate reduced diagnostic stacks only Stage9 → viewport metadata →
sample → composite-gpu-copy → composite-reduced and verifies exactly 37
final source images, plus all predecessor manifests. Both
ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY and
ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED are checked on every actual Gamescope
C++ compile command and the complete Ninja target graph; valid dependencies
must include the original copy layout stamp across its consumers and both
new reduced headers in steamcompmgr.cpp and rendervulkan.cpp. The same three
generated shader headers are independently regenerated and validated.
No new layout or macro is selected in earlier profiles.

The disposable Arch job for this alternative uses the same strictly pinned
software Vulkan dependencies as composite-gpu-copy. On the existing sampled
preimage (no second checkout) it runs the original source/mock and actual
copy fixture, including the specific missing-barrier negative, then the
new reduced pair owner fixture and actual copied-image→RGB shader fixture
before the two final overlays are applied. Failure in any test is fatal.
Local compile-only use still requires both source/mock checks. Full hosted
compile/link and compositor/runtime remain HOLD until independently observed.
The tests involve internal synthetic images and GPU preprocessing only,
not a trained model, per-game authority, physical device, or presentation.
See [COMPOSITE-REDUCED-HOLD.md](COMPOSITE-REDUCED-HOLD.md).

### Tenth independent GPU-backed pair lease profile

The separate lease diagnostic stacks only Stage9 → viewport metadata →
sample → composite-gpu-copy → composite-reduced → composite-gpu-pair-lease,
with 38 exact final source images and all predecessors verified. All
actual Gamescope C++ commands must carry the three exact requested macros
(COPY, REDUCED, PAIR_LEASE with ALLYFG_EXPERIMENTAL_COMPOSITE_ prefix);
every other profile explicitly rejects the new macro. The real Ninja
graph/layout dependency verification remains mandatory, with the original
copy layout stamp and both reduced headers checked, plus the actual
lease header required in both owner translation units. All three original
shader headers remain regenerated and validated.

The existing composite-only disposable Arch software Vulkan dependencies
are also selected for this profile. On the exact already-present sampled
preimage the job preserves the mandatory actual copy proof (including
the specific missing-barrier diagnostic), reduced shader proof and both
source/mock fixtures, then requires the exact lease owner fixture, strict
standalone threaded lease test and actual software Vulkan lease fixture
(12 tensors and six actual private lease retirements). No additional
checkout or physical GPU/ROG, no Gamescope runtime/no worker attached and
no actual NPU model. Local compile-only use still requires all three
source/owner fixtures and the standalone lease test; hosted compile/link
and runtime remain HOLD until independently observed. See
[COMPOSITE-GPU-PAIR-LEASE-HOLD.md](COMPOSITE-GPU-PAIR-LEASE-HOLD.md).

### Eleventh independent worker-pending lease profile

The separate asynchronous-worker lifetime diagnostic stacks only Stage9 →
viewport metadata → sample → composite-gpu-copy → composite-reduced →
composite-gpu-pair-lease → composite-worker-pending. The final overlay
changes one existing header, so the exact manifest remains 38 source images
with a different lease header hash. All four requested macros are checked
on every actual Gamescope C++ command and full Ninja graph; earlier profiles
reject the new macro. Existing owner/layout dependencies require the actual
updated lease header in steamcompmgr.cpp and rendervulkan.cpp, and all three
original shader headers are independently regenerated and validated.

The existing disposable Arch software Vulkan dependencies and mandatory
copy, reduced and lease tests are preserved for this alternative on the same
sampled preimage. It additionally requires the exact source-owner
worker-pending fixture and standalone concurrent terminal-cleanup test,
including cancellation before job-start acknowledgment and no early reclaim
after callback return. No additional GPU execution is claimed for the new
lifetime state; full hosted compile/link and actual runtime remain HOLD
until independently observed. No additional checkout, real worker
attachment, renderer or NPU/model. See
[COMPOSITE-WORKER-PENDING-HOLD.md](COMPOSITE-WORKER-PENDING-HOLD.md).
