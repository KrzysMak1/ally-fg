#!/usr/bin/env bash
set -euo pipefail
xml="${1:?exact official wayland-protocols1.38 xwayland-shell-v1.xml}"
printf '%s  %s\n' a6589c3205d1f424cbd2708c1507daf143db2d355dcd931f6f79986c0dc205b6 "$xml" | sha256sum --check --strict
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
wayland-scanner client-header "$xml" "$work/xwayland-shell-client.h"
wayland-scanner server-header "$xml" "$work/xwayland-shell-server.h"
wayland-scanner private-code "$xml" "$work/xwayland-shell-protocol.c"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I "$work" \
  $(pkg-config --cflags wayland-client wayland-server) \
  "$here/test_xwayland_shell_wire.c" "$work/xwayland-shell-protocol.c" \
  $(pkg-config --libs wayland-client wayland-server) -o "$work/test"
timeout 10s "$work/test"
echo 'PASS: 5 actual private xwayland-shell-v1 wire cases; no X11 or title authority'
