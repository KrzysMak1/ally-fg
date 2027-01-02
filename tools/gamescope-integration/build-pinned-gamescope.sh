#!/usr/bin/env bash
# Compile-only on a disposable standard public GitHub runner's Arch container.
# No install, application launch, real device, NPU, secrets, or GPU required.
set -euo pipefail

profile=stage9
if (( $# != 0 )); then
    [[ $# == 2 && $1 == --profile ]] || { echo 'HOLD: use --profile PROFILE' >&2; exit 2; }
    profile=$2
fi
case "$profile" in
    stage9|composite-gpu-copy|composite-reduced|composite-gpu-pair-lease|composite-worker-pending|exact-commit-origin|backend-release-observation|early-source-owner|viewport-sample|viewport-logical-overlay|viewport-metadata-only|drm-passive-macro-only) ;;
    *) echo 'HOLD: unsupported Gamescope compile profile' >&2; exit 2 ;;
esac
profile_meson_args=()
if [[ $profile == exact-commit-origin ]]; then
    profile_meson_args+=('-Dcpp_args=-DALLYFG_EXACT_COMMIT_ORIGIN')
elif [[ $profile == backend-release-observation ]]; then
    # Both layout macros must be uniform on every Gamescope C++ target.
    profile_meson_args+=("-Dcpp_args=['-DALLYFG_EXACT_COMMIT_ORIGIN','-DALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION']")
elif [[ $profile == composite-worker-pending ]]; then
    profile_meson_args+=("-Dcpp_args=['-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY','-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED','-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE','-DALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING']")
elif [[ $profile == composite-gpu-pair-lease ]]; then
    profile_meson_args+=("-Dcpp_args=['-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY','-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED','-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE']")
elif [[ $profile == composite-reduced ]]; then
    profile_meson_args+=("-Dcpp_args=['-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY','-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED']")
elif [[ $profile == composite-gpu-copy ]]; then
    profile_meson_args+=('-Dcpp_args=-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY')
elif [[ $profile == viewport-logical-overlay ]]; then
    profile_meson_args+=('-Dcpp_args=-DALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT')
elif [[ $profile == early-source-owner ]]; then
    profile_meson_args+=('-Dcpp_args=-DALLYFG_INSPECT_EARLY_SOURCE')
elif [[ $profile == drm-passive-macro-only ]]; then
    profile_meson_args+=('-Dcpp_args=-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT')
fi

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
integration="$root/tools/gamescope-integration"
pin=7b1e43e0d713808195b561b1544a9c37ad6ad2a0
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/ally-gamescope-build.XXXXXX")"
source_tree="$work/source"
build_tree="$work/build"
logs="$work/logs"
mkdir -p "$logs"

# The job console is the retained compile log. Avoid artifacts/cache storage.
# Retain the exact dependency/configuration error on setup or compile failure.
on_exit() {
    local rc=$?
    if (( rc != 0 )); then
        printf 'Gamescope compile FAILED (%d); no runtime result.\n' "$rc" >&2
        if [[ -f "$build_tree/meson-logs/meson-log.txt" ]]; then
            printf '\n==== Meson configuration diagnostic (last 250 lines) ====\n' >&2
            tail -n 250 "$build_tree/meson-logs/meson-log.txt" >&2
        fi
        if [[ -f "$logs/compile.log" ]]; then
            printf '\n==== Compile diagnostic (last 150 lines) ====\n' >&2
            tail -n 150 "$logs/compile.log" >&2
        fi
    fi
}
trap on_exit EXIT

printf 'Ally-FG commit: '
# The container checkout may belong to the runner UID; scope trust to this path only.
git -c safe.directory="$root" -C "$root" rev-parse HEAD
printf 'Gamescope commit: %s\n' "$pin"
printf 'Gamescope compile profile: %s\n' "$profile"
gcc --version | head -n 1
g++ --version | head -n 1
meson --version
ninja --version
shader_compiler="$(command -v glslang || command -v glslangValidator)"
"$shader_compiler" --version
df -h "$work"

# Fetch only the exact upstream commit, not full history or a different release.
git init "$source_tree"
git -C "$source_tree" remote add origin https://github.com/ValveSoftware/gamescope.git
git -C "$source_tree" fetch --no-tags --depth=1 origin "$pin"
git -C "$source_tree" checkout --detach FETCH_HEAD
test "$(git -C "$source_tree" rev-parse HEAD)" = "$pin"

# Confirm the exact gitlinks, then initialize only those relevant to this
# non-VR compositor. OpenVR alone contains ~495 MiB of tracked blobs and
# the unneeded ReShade nested gitlinks are deliberately not initialized.
declare -A submodules=(
    [src/reshade]=696b14cd6006ae9ca174e6164450619ace043283
    [thirdparty/SPIRV-Headers]=d790ced752b5bfc06b6988baadef6eb2d16bdf96
    [subprojects/wlroots]=d783533489e1f75d6886c2ab5c5960090ef268f8
    [subprojects/libdisplay-info]=c67a3e9bedb05ab61c7443704a1a107e76254595
    [subprojects/libliftoff]=47b903e6a0c018852ff327ececba2e9ad8c62c37
    [subprojects/vkroots]=20733b938267dcac60f6ac105dbb757f9cc8df9c
)
for path in "${!submodules[@]}"; do
    expected="${submodules[$path]}"
    entry="$(git -C "$source_tree" ls-tree HEAD -- "$path")"
    [[ "$entry" == "160000 commit $expected"$'\t'"$path" ]]
    git -C "$source_tree" submodule update --init --depth 1 -- "$path"
    test "$(git -C "$source_tree/$path" rev-parse HEAD)" = "$expected"
    printf 'Pinned gitlink %s %s\n' "$path" "$expected"
done
test "$(git -C "$source_tree" ls-tree HEAD -- subprojects/openvr)" = \
    "160000 commit ff87f683f41fe26cc9353dd9d9d7028357fd8e1a"$'\t'"subprojects/openvr"
git -C "$source_tree" submodule status

# The reviewed inputs (31 hashes, including actual Meson flags) must match
# pristine upstream. This is a source admission step, not a second mock CI.
python3 "$integration/probe.py" --source-tree "$source_tree"
for patch in gamescope-stage0-observer.patch gamescope-stage1-stock-snapshot.patch gamescope-stage2-wayland-identity.patch gamescope-stage3-raw-sample-capability.patch gamescope-stage4-stock-downscale.patch; do
    sha256sum "$integration/$patch"
    git -C "$source_tree" apply --check "$integration/$patch"
    git -C "$source_tree" apply "$integration/$patch"
done
for header in observer.hpp latest_worker.hpp pair_gate.hpp stock_snapshot.hpp snapshot_slots.hpp present_identity.hpp raw_image_capability.hpp stock_downscale.hpp; do
    cmp "$integration/$header" "$source_tree/src/AllyFG/$header"
done
cmp "$integration/diagnostic_downscale.comp" "$source_tree/src/shaders/cs_allyfg_diagnostic_downscale.comp"
sha256sum "$source_tree/src/shaders/cs_allyfg_diagnostic_downscale.comp"
# Stage5 overlays the stock snapshot/downscale admission predicates. Verify
# all pristine Stage0–4 embedded headers above before applying the overlay.
patch=gamescope-stage5-raw-sdr-admission.patch
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
cmp "$integration/raw_sdr_admission.hpp" "$source_tree/src/AllyFG/raw_sdr_admission.hpp"
# Stage6 changes only diagnostics and stock-output identity association.
patch=gamescope-stage6-composite-feedback-identity.patch
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
# Stage7 adds the exact distinct RIFE FP32 input shader and capture profile.
patch=gamescope-stage7-rife-input.patch
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
cmp "$integration/rife_capture_profile.hpp" "$source_tree/src/AllyFG/rife_capture_profile.hpp"
cmp "$integration/../rife-vulkan-input/rife_input.comp" "$source_tree/src/shaders/cs_allyfg_rife_input.comp"
cmp "$integration/diagnostic_downscale.comp" "$source_tree/src/shaders/cs_allyfg_diagnostic_downscale.comp"
sha256sum "$source_tree/src/shaders/cs_allyfg_rife_input.comp"
# Stage8 only adds immutable reduced-slot identity and a private owned
# pair diagnostic. No production worker or generated output is activated.
patch=gamescope-stage8-rife-reduced-pair.patch
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
cmp "$integration/rife_reduced_pair.hpp" "$source_tree/src/AllyFG/rife_reduced_pair.hpp"
# Stage9 adds an opt-in same-command full native copy and private pair
# diagnostic only. Check the exact embedded headers before real compile.
patch=gamescope-stage9-rife-full-source.patch
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
for header in stock_rife_full_source.hpp rife_stage4_adapter.hpp rife_full_diagnostic.hpp; do
    cmp "$integration/$header" "$source_tree/src/AllyFG/$header"
done
# Earlier Stage8 stamp and both compiled shaders stay byte-identical.
cmp "$integration/rife_reduced_pair.hpp" "$source_tree/src/AllyFG/rife_reduced_pair.hpp"
cmp "$integration/../rife-vulkan-input/rife_input.comp" "$source_tree/src/shaders/cs_allyfg_rife_input.comp"
cmp "$integration/diagnostic_downscale.comp" "$source_tree/src/shaders/cs_allyfg_diagnostic_downscale.comp"
# Independent profiles apply only their declared chain; Stage9 default is unchanged.
if [[ $profile != stage9 ]]; then
    python3 "$integration/test_compile_profiles.py" "$source_tree" "$profile" --require-ninja
    if [[ $profile == viewport-logical-overlay ]]; then
        # Run the existing strict source-fragment fixture on the already-applied
        # sampled preimage, before the final logical alternative. No second checkout.
        bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-logical-fragments
    elif [[ $profile == composite-worker-pending ]]; then
        if [[ ${ALLY_VERIFY_COMPOSITE_COPY_VULKAN:-0} == 1 ]]; then
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-worker-vulkan
        else
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-worker-fragments
        fi
    elif [[ $profile == composite-gpu-pair-lease ]]; then
        if [[ ${ALLY_VERIFY_COMPOSITE_COPY_VULKAN:-0} == 1 ]]; then
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-lease-vulkan
        else
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-lease-fragments
        fi
    elif [[ $profile == composite-reduced ]]; then
        if [[ ${ALLY_VERIFY_COMPOSITE_COPY_VULKAN:-0} == 1 ]]; then
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-reduced-vulkan
        else
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-reduced-fragments
        fi
    elif [[ $profile == composite-gpu-copy ]]; then
        if [[ ${ALLY_VERIFY_COMPOSITE_COPY_VULKAN:-0} == 1 ]]; then
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-copy-vulkan
        else
            bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-composite-copy-fragments
        fi
    elif [[ $profile == backend-release-observation ]]; then
        # Strict exact pinned lifetime fixture on the existing exact-origin
        # preimage, before the final overlay; no second checkout or device.
        bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree" --verify-release-fragments
    else
        bash "$integration/apply-gamescope-compile-profile.sh" "$profile" "$source_tree"
    fi
    # Audit the exact already-applied sampled profile in place. This only
    # qualifies the duplicate/feedback/lease and logical placement prerequisites, never
    # changes commit admission or starts the compositor.
    if [[ $profile == viewport-sample ]]; then
        python3 -B "$integration/verify_viewport_duplicate_source.py" "$source_tree"
        python3 -B "$integration/verify_viewport_logical_placement_source.py" "$source_tree"
    fi
    cmp "$integration/rife_reduced_pair.hpp" "$source_tree/src/AllyFG/rife_reduced_pair.hpp"
    cmp "$integration/../rife-vulkan-input/rife_input.comp" "$source_tree/src/shaders/cs_allyfg_rife_input.comp"
    cmp "$integration/diagnostic_downscale.comp" "$source_tree/src/shaders/cs_allyfg_diagnostic_downscale.comp"
fi
git -C "$source_tree" diff --check
git -C "$source_tree" diff --stat

# Resolve the exact pinned GLM and stb wrap sources and apply the upstream
# packagefiles Meson overlays. The rest of the compile cannot fetch wraps.
(
    cd "$source_tree"
    meson subprojects download glm stb
)
test "$(git -C "$source_tree/subprojects/glm" rev-parse HEAD)" = 0af55ccecd98d4e5a8d1fad7de25ba429d60e863
test "$(git -C "$source_tree/subprojects/stb" rev-parse HEAD)" = 5736b15f7ea0ffb08dd38af21067c314d6a3aae9
for wrap in glm stb; do
    cmp "$source_tree/subprojects/packagefiles/$wrap/meson.build" "$source_tree/subprojects/$wrap/meson.build"
    printf 'Pinned wrap %s %s\n' "$wrap" "$(git -C "$source_tree/subprojects/$wrap" rev-parse HEAD)"
done

# Upstream CI compiles with --werror and disables libeis input emulation.
# Keep the real Gamescope executable, DRM/Wayland/WSI and PipeWire source;
# OpenVR and executable unit tests are omitted for compile-only qualification.
# Force the source-pinned fallbacks instead of quietly substituting different
# system implementations for those gitlinks. Dependency failure is a failure.
CC=gcc CXX=g++ meson setup "$build_tree" "$source_tree" \
    --wrap-mode=nodownload --werror --auto-features=enabled \
    -Dinput_emulation=disabled -Denable_openvr_support=false \
    -Denable_gamescope=true -Denable_gamescope_wsi_layer=true \
    -Denable_tests=false -Dbenchmark=disabled \
    -Dforce_fallback_for=libliftoff,vkroots,wlroots-0.20,libdisplay-info \
    "${profile_meson_args[@]}" \
    2>&1 | tee "$logs/setup.log"
if [[ $profile != stage9 ]]; then
    python3 "$integration/verify-gamescope-compile-profile.py" "$profile" "$source_tree" "$build_tree"
fi
meson configure "$build_tree"
meson compile -C "$build_tree" -j2 2>&1 | tee "$logs/compile.log"
if [[ $profile != stage9 ]]; then
    python3 "$integration/verify-gamescope-compile-profile.py" "$profile" "$source_tree" "$build_tree" --built
fi
# Meson's real shader generator must produce both exact named headers.
# Their hashes are evidence for this compiler run, not compared against
# a different local glslang version.
for shader in cs_allyfg_diagnostic_downscale cs_allyfg_rife_input; do
    mapfile -d '' -t shader_headers < <(find "$build_tree" -type f -name "$shader.h" -print0)
    test "${#shader_headers[@]}" -eq 1
    test -s "${shader_headers[0]}"
    grep -F "$shader" "${shader_headers[0]}" >/dev/null
    sha256sum "${shader_headers[0]}"
done
test -s "$build_tree/src/gamescope"
file "$build_tree/src/gamescope"
sha256sum "$build_tree/src/gamescope"
df -h "$work"
if [[ $profile == stage9 ]]; then
    printf 'PASS: full pinned Gamescope no-VR source compile only. No installation or runtime qualification.\n'
else
    printf 'PASS: full pinned Gamescope no-VR %s source compile only. No installation or runtime qualification.\n' "$profile"
fi
