#!/usr/bin/env bash
# Source-only experimental profile overlay, AFTER exact Stage0-9.
set -euo pipefail
[[ $# == 2 || ( $# == 3 && ( ( $1 == viewport-logical-overlay && $3 == --verify-logical-fragments ) ||
    ( $1 == backend-release-observation && $3 == --verify-release-fragments ) ||
    ( $1 == composite-gpu-copy && ( $3 == --verify-composite-copy-fragments || $3 == --verify-composite-copy-vulkan || $3 == --verify-composite-reduced-fragments || $3 == --verify-composite-reduced-vulkan || $3 == --verify-composite-lease-fragments || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-fragments || $3 == --verify-composite-worker-vulkan ) ) ||
    ( $1 == composite-reduced && ( $3 == --verify-composite-reduced-fragments || $3 == --verify-composite-reduced-vulkan || $3 == --verify-composite-lease-fragments || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-fragments || $3 == --verify-composite-worker-vulkan ) ) ||
    ( $1 == composite-gpu-pair-lease && ( $3 == --verify-composite-lease-fragments || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-fragments || $3 == --verify-composite-worker-vulkan ) ) ||
    ( $1 == composite-worker-pending && ( $3 == --verify-composite-worker-fragments || $3 == --verify-composite-worker-vulkan ) ) ) ) ]] || {
    echo 'HOLD: profile and Stage9 source tree required' >&2; exit 2;
}
profile=$1
source_tree=$2
integration="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
verify_images() {
    python3 "$integration/verify-gamescope-compile-profile.py" "$1" "$source_tree" --images
}
flags=()
case "$profile" in
    stage9) exit 0 ;;
    exact-commit-origin)
        patch=gamescope-exact-commit-origin.patch
        digest=b62e7a620a22b6bc38c8cf5f6e09f8c1585925172d56e95e3e501813af8d3e58
        headers=(early_source_owner.hpp exact_commit_origin.hpp)
        # Separate Stage9 alternative; never apply earlier inspection first.
        flags=(--unidiff-zero)
        ;;
    early-source-owner)
        patch=gamescope-early-source-owner.patch
        digest=36f7b60e87c558892ecf0cf42973d33814685662d5a2e7bb18b42dcec3d9b972
        headers=(early_source_owner.hpp)
        # Reviewed context-free hunk, exact Stage9 preimage required.
        flags=(--unidiff-zero)
        ;;
    backend-release-observation)
        patch=gamescope-release-binding-observation.patch
        digest=488cae88dcb6724c9c0fd26a339e4d857042223fb31a9dda4fac2f7320de833f
        headers=(release_binding_observation.hpp)
        ;;
    composite-worker-pending)
        patch=gamescope-composite-worker-pending.patch
        digest=57d18f47c29a9ddac0d1e732623b61ee01ad426ca92b0cb95617afabf41f394b
        headers=()
        ;;
    composite-gpu-pair-lease)
        patch=gamescope-composite-gpu-pair-lease.patch
        digest=76e28f676d0d7f327d47ffd11ee7b71920186aa5788863433cc950ee3cd93a90
        headers=(composite_gpu_pair_lease.hpp)
        ;;
    composite-reduced)
        patch=gamescope-composite-reduced.patch
        digest=d898787e1569040c2d8bb85e5ad6a149170ed23133eb06364326ebd66d4c351e
        headers=(composite_reduced_compute.hpp composite_reduced_pair.hpp)
        ;;
    composite-gpu-copy)
        patch=gamescope-composite-gpu-copy.patch
        digest=313845e6bc2e965d934b11b2ffee8964a178405269f4b35cbf13af0040c773e2
        headers=(composite_gpu_copy_stamp.hpp composite_private_gpu_copy.hpp)
        ;;
    viewport-logical-overlay)
        patch=gamescope-viewport-logical-placement.patch
        digest=081909df8c68a659a4f30c20a797803660d3ed125621fd52f17dc33d47f52751
        headers=(viewport_logical_placement.hpp viewport_logical_tile.hpp)
        ;;
    viewport-sample)
        patch=gamescope-viewport-sample.patch
        digest=58d0b8ba428cd303485fd4f940900f4926b90f9339c41eb460561a24f592e972
        headers=(viewport_geometry.hpp viewport_gpu_coordinates.hpp viewport_sample_bounds.hpp)
        ;;
    viewport-metadata-only)
        patch=gamescope-viewport-metadata.patch
        digest=49500395e267a845e6672efbaf10a44f7b806a6acb048aea342e6003090291fe
        headers=(viewport_commit_metadata.hpp)
        ;;
    drm-passive-macro-only)
        patch=gamescope-drm-passive-correlation.patch
        digest=c8133ca7b3e8080eafaadd30d1d2beff7929b3ba72f8f471165437e6bd880beb
        headers=(drm_passive_relay.hpp drm_request_correlation.hpp)
        ;;
    *) echo "HOLD: unsupported Gamescope compile profile" >&2; exit 2 ;;
esac
printf '%s  %s\n' "$digest" "$integration/$patch" | sha256sum --check --strict
verify_images stage9
if [[ $profile == viewport-sample ]]; then
    bash "$integration/apply-gamescope-compile-profile.sh" viewport-metadata-only "$source_tree"
elif [[ $profile == viewport-logical-overlay ]]; then
    # The only legal logical preimage is the exact normal sample profile.
    bash "$integration/apply-gamescope-compile-profile.sh" viewport-sample "$source_tree"
    verify_images viewport-sample
    if [[ $# == 3 ]]; then
        python3 -B "$integration/verify_viewport_duplicate_source.py" "$source_tree"
        python3 -B "$integration/verify_viewport_logical_placement_source.py" "$source_tree"
        python3 -B "$integration/verify_viewport_logical_overlay.py" "$source_tree"
    fi
elif [[ $profile == composite-worker-pending ]]; then
    bash "$integration/apply-gamescope-compile-profile.sh" composite-gpu-pair-lease "$source_tree" "${@:3}"
    verify_images composite-gpu-pair-lease
elif [[ $profile == composite-gpu-pair-lease ]]; then
    # Forward strict fixtures to the exact sampled preimage once, then
    # require the complete reduced overlay before applying the lease.
    bash "$integration/apply-gamescope-compile-profile.sh" composite-reduced "$source_tree" "${@:3}"
    verify_images composite-reduced
elif [[ $profile == composite-reduced ]]; then
    # The sample preimage is still available during the prior copy overlay's
    # strict fixture; no second checkout. Verify the exact copy result next.
    bash "$integration/apply-gamescope-compile-profile.sh" composite-gpu-copy "$source_tree" "${@:3}"
    verify_images composite-gpu-copy
elif [[ $profile == composite-gpu-copy ]]; then
    bash "$integration/apply-gamescope-compile-profile.sh" viewport-sample "$source_tree"
    verify_images viewport-sample
    if [[ $# == 3 ]]; then
        python3 -B "$integration/verify_composite_gpu_copy_source.py" "$source_tree" "$source_tree"
        if [[ $3 == --verify-composite-copy-vulkan || $3 == --verify-composite-reduced-vulkan || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-vulkan ]]; then
            python3 -B "$integration/verify_composite_copy_vulkan.py" "$source_tree" "$source_tree"
        fi
        if [[ $3 == --verify-composite-reduced-fragments || $3 == --verify-composite-reduced-vulkan || $3 == --verify-composite-lease-fragments || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-vulkan || $3 == --verify-composite-worker-fragments ]]; then
            python3 -B "$integration/verify_composite_reduced_source.py" "$source_tree" "$source_tree"
        fi
        if [[ $3 == --verify-composite-reduced-vulkan || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-vulkan ]]; then
            python3 -B "$integration/verify_composite_reduced_vulkan.py" "$source_tree" "$source_tree"
        fi
        if [[ $3 == --verify-composite-lease-fragments || $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-vulkan || $3 == --verify-composite-worker-fragments ]]; then
            python3 -B "$integration/verify_composite_gpu_pair_lease_source.py" "$source_tree" "$source_tree"
            (
                lease_test_dir=$(mktemp -d)
                trap 'rm -rf -- "$lease_test_dir"' EXIT
                g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic -pthread \
                    "$integration/test_composite_gpu_pair_lease.cpp" -o "$lease_test_dir/test"
                timeout 15 "$lease_test_dir/test"
            )
        fi
        if [[ $3 == --verify-composite-lease-vulkan || $3 == --verify-composite-worker-vulkan ]]; then
            python3 -B "$integration/verify_composite_gpu_pair_lease_vulkan.py" "$source_tree" "$source_tree"
        fi
        if [[ $3 == --verify-composite-worker-fragments || $3 == --verify-composite-worker-vulkan ]]; then
            python3 -B "$integration/verify_composite_worker_pending_source.py" "$source_tree" "$source_tree"
            (
                worker_test_dir=$(mktemp -d)
                trap 'rm -rf -- "$worker_test_dir"' EXIT
                g++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic -pthread "$integration/test_composite_worker_pending.cpp" -o "$worker_test_dir/test"
                timeout 15 "$worker_test_dir/test"
            )
        fi
    fi
elif [[ $profile == backend-release-observation ]]; then
    # Only the independent exact-origin profile can precede this observer.
    bash "$integration/apply-gamescope-compile-profile.sh" exact-commit-origin "$source_tree"
    verify_images exact-commit-origin
    if [[ $# == 3 ]]; then
        python3 -B "$integration/verify_release_binding_observation.py" "$source_tree"
    fi
fi
git -C "$source_tree" apply "${flags[@]}" --check "$integration/$patch"
git -C "$source_tree" apply "${flags[@]}" "$integration/$patch"
if [[ $profile == early-source-owner || $profile == exact-commit-origin ]]; then
    for header in "${headers[@]}"; do
        cp "$integration/$header" "$source_tree/src/AllyFG/"
    done
fi
for header in "${headers[@]}"; do
    cmp "$integration/$header" "$source_tree/src/AllyFG/$header"
done
if [[ $profile == composite-reduced ]]; then
    cmp "$integration/composite_private_gpu_copy_reduced.hpp" "$source_tree/src/AllyFG/composite_private_gpu_copy.hpp"
elif [[ $profile == composite-gpu-pair-lease ]]; then
    cmp "$integration/composite_private_gpu_copy_lease.hpp" "$source_tree/src/AllyFG/composite_private_gpu_copy.hpp"
elif [[ $profile == composite-worker-pending ]]; then
    cmp "$integration/composite_gpu_pair_lease_worker_pending.hpp" "$source_tree/src/AllyFG/composite_gpu_pair_lease.hpp"
fi
verify_images "$profile"
