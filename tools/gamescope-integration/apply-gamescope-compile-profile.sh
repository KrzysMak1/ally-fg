#!/usr/bin/env bash
# Source-only experimental profile overlay, AFTER exact Stage0-9.
set -euo pipefail
[[ $# == 2 ]] || { echo 'HOLD: profile and Stage9 source tree required' >&2; exit 2; }
profile=$1
source_tree=$2
integration="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
case "$profile" in
    stage9) exit 0 ;;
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
sha256sum "$integration/$patch"
git -C "$source_tree" apply --check "$integration/$patch"
git -C "$source_tree" apply "$integration/$patch"
for header in "${headers[@]}"; do
    cmp "$integration/$header" "$source_tree/src/AllyFG/$header"
done
