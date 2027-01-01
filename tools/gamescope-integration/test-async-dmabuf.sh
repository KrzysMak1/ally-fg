#!/usr/bin/env bash
# Standalone generated-protocol wire test (private socketpair, no GPU).
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
base=$(pkg-config --variable=pkgdatadir wayland-protocols)
protocol="$base/stable/linux-dmabuf/linux-dmabuf-v1.xml"
if [[ ! -r "$protocol" ]]; then
    protocol="$base/unstable/linux-dmabuf/linux-dmabuf-unstable-v1.xml"
fi
test -r "$protocol"
sha256sum "$protocol"
wayland-scanner client-header "$protocol" "$dir/linux-dmabuf-client.h"
wayland-scanner server-header "$protocol" "$dir/linux-dmabuf-server.h"
wayland-scanner private-code "$protocol" "$dir/linux-dmabuf.c"
read -r -a flags <<< "$(pkg-config --cflags wayland-client wayland-server)"
read -r -a libs <<< "$(pkg-config --libs wayland-client wayland-server)"
cc "${flags[@]}" -c "$dir/linux-dmabuf.c" -o "$dir/linux-dmabuf.o"
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Wmisleading-indentation -Werror -pedantic \
    -I "$dir" "${flags[@]}" "$here/test_async_dmabuf_import.cpp" "$dir/linux-dmabuf.o" \
    "${libs[@]}" -o "$dir/test"
timeout 5 "$dir/test"
