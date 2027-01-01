#!/usr/bin/env bash
# Neutral actual private Wayland socketpair; no real desktop or device.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base=$(pkg-config --variable=pkgdatadir wayland-protocols)
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
for name in fifo commit-timing presentation-time; do
    case "$name" in
        fifo|commit-timing) protocol="$base/staging/$name/$name-v1.xml";;
        *) protocol="$base/stable/$name/$name.xml";;
    esac
    test -r "$protocol"
    sha256sum "$protocol"
    wayland-scanner client-header "$protocol" "$dir/$name-client.h"
    wayland-scanner server-header "$protocol" "$dir/$name-server.h"
    wayland-scanner private-code "$protocol" "$dir/$name.c"
done
read -r -a flags <<< "$(pkg-config --cflags wayland-client wayland-server)"
read -r -a libs <<< "$(pkg-config --libs wayland-client wayland-server)"
for name in fifo commit-timing presentation-time; do
    cc "${flags[@]}" -c "$dir/$name.c" -o "$dir/$name.o"
done
cc -std=c11 -Wall -Wextra -Werror -pedantic "${flags[@]}" -I "$dir" \
   "$here/test_ordered_wire.c" "$dir/fifo.o" "$dir/commit-timing.o" "$dir/presentation-time.o" \
   "${libs[@]}" -o "$dir/test"
timeout 5 "$dir/test"
