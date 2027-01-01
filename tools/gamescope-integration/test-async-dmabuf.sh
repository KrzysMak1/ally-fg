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
# Reuse the actual allocator PFN fault fixture with the real private
# Wayland peer. No linked Vulkan loader or device invocation.
cc -std=c11 -Wall -Wextra -Werror -pedantic \
    -c "$here/dedicated_output_allocator.c" -o "$dir/allocator.o"
cc -std=c11 -Wall -Wextra -Werror -pedantic -DALLY_ALLOCATOR_TEST_FIXTURE_ONLY \
    -c "$here/test_dedicated_output_allocator.c" -o "$dir/allocator-mock.o"
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra -Wmisleading-indentation -Werror -pedantic \
    -I "$dir" "${flags[@]}" "$here/test_dedicated_import_coordinator.cpp" \
    "$dir/allocator.o" "$dir/allocator-mock.o" "$dir/linux-dmabuf.o" \
    "${libs[@]}" -o "$dir/coordinator"
timeout 5 "$dir/coordinator"
# Intentional bounded quarantine cases each get their own process.
timeout 5 "$dir/coordinator" --abandon
timeout 5 "$dir/coordinator" --unexpected-release
timeout 5 "$dir/coordinator" --quarantine-disconnect
