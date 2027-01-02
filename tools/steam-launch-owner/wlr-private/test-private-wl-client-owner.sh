#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
cc -std=c11 -Wall -Wextra -Werror -pedantic -pthread \
  $(pkg-config --cflags wayland-client wayland-server) \
  "$here/private_wl_client_owner.c" "$here/test_private_wl_client_owner.c" \
  $(pkg-config --libs wayland-client wayland-server) -o "$work/test"
timeout 15s "$work/test"
echo 'PASS: eight private wl_client direct-child identity/lifetime neutral cases'
