# Explicit separate SDL/X11 nested title experiment (HOLD)

This is **not** an automatic fallback for the existing Wayland plan.
The caller must explicitly select `Route.SDL_X11_EXPLICIT_HOLD`.  The
ordinary Wayland planner, its exact argv and source correlation remain
unchanged. This variant does not use or satisfy that correlation. Neither
variant is executable by the planner; no directory, socket, process, Steam
setting, capture permission, model inference or presentation is created.

## Why this distinct route is interesting

Pinned Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0` supports an
explicit SDL backend when SDL2 was compiled in (`src/meson.build`).
`src/main.cpp:947–1037` can override requested backend with a startup
script, probes a host Wayland compositor when inherited
`WAYLAND_DISPLAY` exists, and may change SDL's driver. Its explicit SDL
branch does not invoke Wayland first; a failed explicit SDL backend must
not retry another backend. The separate Wayland branch can fall back to
SDL in stock source, so **actual selected backend and driver** must be
verified, not inferred from argv. This planner never invokes that branch.

An eventual exact plan shape for a verified private per-title launch:

```text
/absolute/trusted/gamescope --backend sdl --xwayland-count 1 -w 1280 -h 720 -W 1280 -H 720 -- <exact game argv>
```

This is data, **not an instruction to run it today**. The parent
compositor connection is a strictly explicit local `DISPLAY` of form
`:N` and an explicitly supplied canonical absolute `XAUTHORITY` path.
The startup environment proposal sets these, a distinct private
`XDG_RUNTIME_DIR`, and `SDL_VIDEODRIVER=x11`. It unsets
`WAYLAND_DISPLAY`, `WAYLAND_SOCKET`, stale inner/display and diagnostic
flags, inherited SDL variables except the explicitly set driver, and
`vk_khr_present_wait`. Canonical digest includes exact route, launch,
argv, settings and unset projection. Reconstructed exact plan is checked
before diagnostic evidence correlation. No shell, no logs of command or
credentials, no global changes. Path/name checks do **not** prove actual
environment, auth file, owner, SDL driver, private directory or endpoint;
the caller's inherited names are only bounded plan data.

The owner would have to prove actual outer Xwayland local socket
(including abstract endpoint), peer identity, authorized file identity
and X11 connection, no inherited FD/loader/config override, correct
SDL window/surface attachment to the exact outer title and current epoch,
and actual compiled SDL backend/driver. The private runtime and inner
ingress require the same exclusive accepted-client lineage proof as the
Wayland route. `src/main.cpp:1075–1081` replaces DISPLAY with the inner
Xwayland display after backend setup but does **not** clear XAUTHORITY.
An outer credential must never be treated as inner authorization; an
independently verified child-environment split and private inner
auth/endpoint contract is still missing, as is private Steam/Proton
IPC, controller/audio/input and overlay handling. Do not copy auth
cookies to children or indiscriminately forward host sockets.

`SDLBackend.cpp:264–281` creates an ordinary SDL window and Vulkan
surface, so this route avoids the inner Wayland backend's requirement
for outer wp_viewporter. It does not fix that missing protocol; it adds
another compositor and swapchain boundary. `UsesModifiers=false` is an
output policy, not proof of actual input image compatibility. Verify raw
source geometry/acquire-release, format/import and lifecycle separately.
`Present:349–383` can return 0 for hidden windows, otherwise composites,
attempts Vulkan window presentation, then waits for local composition.
The pinned source explicitly has a PresentationFeedback TODO and reports
no VRR support. A success return, local fence or window-present attempt
does not prove an outer display handoff. No M-before-B reservation or
physical pacing is demonstrated. Headless Present returns 0 without
making a visible frame; it is not a playable fallback.

## Diagnostic contract

`SdlEvidence` lists external observations for exact plan/launch,
actual SDL/X11 backend, distinct endpoint/authority/runtime identities,
outer surface/current window, nested process/primary group lifetimes,
owner revision, exclusive inner ingress and actual title source, child
environment, title IPC, input/overlay and presentation pacing.
`missing_proofs` validates exact types/identities/digest and reports
missing labels; it is **not an authority validator**. Observations must
be supplied by independent owners; even a complete diagnostic report
cannot launch, admit capture or enable anything. Public dataclasses and
booleans are not attestations. No FFI, GPU/NPU activation, Steam launch,
fallback or policy gate is added. Real title source ownership, revocation,
strict model-only NPU qualification and outer delivery remain separate.

## Neutral verification

```sh
python3 -B -m unittest discover -s tools/steam-launch-owner -p test_sdl_x11_title_plan.py -v
GAMESCOPE_SOURCE_DIR=/path/to/exact-pinned-source python3 -B tools/steam-launch-owner/verify_sdl_x11_title_source.py
```

Four neutral tests exercise exact data/opt-in, local display/path/argv
boundaries, every missing proof, actual backend mismatch and fingerprint
replay, and separation from the unchanged Wayland variant. Source audit
hash-pins five files and checks 22 source associations, including
backend build/selection, driver override, private display rewrite,
window present limitations and headless behavior. This is not a
real X11/SDL/Steam session, device or hardware test.
