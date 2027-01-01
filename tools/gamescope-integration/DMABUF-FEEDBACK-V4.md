# Nested Wayland linux-dmabuf v4 feedback diagnostic

## Why this is a separate blocker

Pinned Gamescope
[`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, WaylandBackend.cpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2584)
binds the host's linux-dmabuf global at version **3**, even when a newer
version is advertised. The listener records modifier events, but cannot
provide main-device or target-device tranche feedback. The existing
[import path](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2294)
passes a supplied dmabuf to create_immed; it does not establish that a
new dedicated output allocator selected the host compositor's device.

This standalone component collects version 4 **default feedback** from
an explicitly supplied connected Wayland FD. It is not a Gamescope patch,
does not change stock allocation/presentation, and does not connect to a
desktop automatically. It does not allocate/import any dmabuf or open a
DRM device. No actual host compositor or physical AMD device was used in
development. This is diagnostic evidence, not physical allocation proof.

## Primary protocol and parser contract

The reviewed [official wayland-protocols linux-dmabuf XML, tag 1.41](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/1.41/stable/linux-dmabuf/linux-dmabuf-v1.xml)
([source mirror](https://github.com/wayland-mirror/wayland-protocols/blob/1.41/stable/linux-dmabuf/linux-dmabuf-v1.xml),
Git blob `12d09fb28f263924402ab826dcd4746ecee4c506`) declares interface v5;
the collector deliberately binds **v4**. At that version the main-device
event and target-device/flags/formats tranches are mandatory, unlike v3.
Do not assume newer protocol versions that changed main-device semantics.
The locally available packaged XML (v5) was
SHA-256 `ef39de11196083a41e865737f71e89a9ce3d61b94d2dbbed9b156cd89d6bb97f`.

`dmabuf_feedback.hpp` is a bounded independent state machine:
- Each table FD is owned and closed even on malformed events. The table
  must be a regular file, exact positive advertised size divisible by 16,
  at most 65536 entries (u16 indices), mapped PROT_READ/MAP_PRIVATE.
  Parse native-endian u32 fourcc, four unused padding bytes, native-endian
  u64 modifier. Copy entries and release mapping/FD immediately. Repeated
  table values are allowed by the protocol; unused padding is ignored.
  The trusted compositor promises immutable table contents. A deliberately
  hostile concurrent file truncation could SIGBUS this separate diagnostic;
  it is not an untrusted-server sandbox and is not embedded in stock.
- Device arrays must have exactly local `sizeof(dev_t)`, copied without
  alignment assumptions; nonzero valid major/minor round trip. Tranche
  indices must be native-endian u16, nonempty even-length, bounded and
  reference an existing table entry. Flags at v4 permit the scanout hint
  only; unknown bits are HOLD.
- A transaction requires one main device, ordered target/flags/formats
  (one or more formats events), tranche_done, and final done. The table
  may be reused on a later update. Duplicates within or across tranches
  with the same advertised target node and flags are rejected. At most
  128 tranches and 65536 cumulative format/modifier pairs. Any malformed
  event invalidates the parser; an incomplete transaction is never
  published. The previous snapshot is unavailable during pending updates.
- The collector validates main and every target `dev_t` against the exact
  sysfs DRM class node, matching `dev` contents and actual character-node
  `st_rdev` under /dev/dri (metadata only, no DRM open). It compares the
  canonical physical sysfs device path, **not raw dev_t**, because primary
  and render DRM nodes may differ. All devices must resolve, one tranche
  must target the same locally mapped main physical device, and duplicate
  pairs across resolved same-physical-device/flags are rejected. This
  establishes only a mapping in the diagnostic process's local namespace.
  A supplied connected socket may be forwarded or proxied: local sysfs and
  device-node identity alone cannot establish that the actual Wayland peer
  uses the same DRM device numbering/namespace. That equivalence must be
  independently verified by the future trusted process owner. No overall
  host-device qualification is asserted by this collector.
- Ordered tranche flags, target nodes and exact fourcc/modifier pairs are
  reported, not unioned across host devices. The scanout flag is only a
  preference hint, not proof of actual allocation or direct scanout.

## Build and neutral tests

Use local trusted wayland-client headers/library, wayland-scanner and the
packaged stable linux-dmabuf protocol XML. Generate bindings in a private
build directory; no generated source or binary is committed.

```sh
XML=/usr/share/wayland-protocols/stable/linux-dmabuf/linux-dmabuf-v1.xml
T=$(mktemp -d)
wayland-scanner client-header "$XML" "$T/linux-dmabuf-v1-client-protocol.h"
wayland-scanner private-code "$XML" "$T/linux-dmabuf-v1-protocol.c"
cc -std=c11 -c "$T/linux-dmabuf-v1-protocol.c" -o "$T/proto.o"
c++ -std=c++20 -Wall -Wextra -Werror -pedantic \
    tools/gamescope-integration/test_dmabuf_feedback.cpp -o "$T/parser-test"
"$T/parser-test"
c++ -std=c++20 -Wall -Wextra -Werror -pedantic -I"$T" \
    tools/gamescope-integration/dmabuf_feedback_probe.cpp "$T/proto.o" \
    -lwayland-client -o "$T/probe"
python3 -B tools/gamescope-integration/test_dmabuf_feedback_wire.py --binary "$T/probe"
```

The parser test first verifies exact JSON for a synthetic resolved device
with escaped physical-path characters and for an unresolved device; then
uses neutral memfds and verifies FD closure, native-endian
unaligned array parsing, multi-event formats, duplicate-table entries,
table reuse, pending/done atomicity and malformed event rejection.
The socketpair peer test sends a real Wayland registry/global with
advertised v5, verifies client **binds v4**, passes a table via SCM_RIGHTS,
and sends two feedback tranches with intentionally fake unresolved
major 511 devices. The collector must report structural feedback but
exit 1 for unresolved device identity. A v3-only global and invalid
tranche index must return HOLD without a qualified snapshot. Neither
fixture starts a compositor, opens a desktop or touches user pixels.

Source-only syntax was checked against local generated protocol headers,
C++20 strict warnings and parser test; actual executable tests require a
writable build environment. The test binary never requests physical DRM
or NPU access.

## Explicit diagnostic invocation

If a future controller has an already-connected trusted Wayland Unix
stream FD, transfer ownership explicitly:

```sh
/path/to/probe --collect-trusted-wayland-fd "$CONNECTED_FD"
```

No implicit WAYLAND_DISPLAY/WAYLAND_SOCKET discovery, no real socket is
opened by this tool. It validates connected AF_UNIX SOCK_STREAM and rejects
standard-stream aliases, binds only v4, requests default feedback and uses
a bounded five-second poll/prepare_read loop instead of an unbounded
roundtrip. libwayland owns the FD after connect_to_fd. A removed/ambiguous
global, legacy event on a v4 binding, malformed/incomplete feedback or
timeout returns HOLD. An initial valid snapshot is observational only;
the diagnostic disconnects and cannot claim continuing validity.

A complete structural snapshot reports `feedback_collected=true` and
`local_device_identity_resolved=true` only if all local node mappings and
main/tranche physical matches resolve. Nevertheless the diagnostic returns
nonzero (HOLD), explicitly keeps `peer_namespace_equivalence_verified=false`
and `device_identity_verified=false` because it cannot prove the actual
peer uses that local device namespace. It also keeps
`allocator_qualified=false` and `import_verified=false`. A future caller
must establish peer/local namespace equivalence independently; a forwarded
socket, local sysfs match or successful protocol exchange alone is not proof.
This parser supplies only host default-device/format/modifier evidence.
A future dedicated allocation path must intersect the exact chosen
physical device and specific tranche with **surface-specific feedback**
where required, track subsequent feedback invalidation, prove the actual
allocated image's exact modifier/plane count/usage and successful host
import/release, and preserve ordinary rendering on refusal. In particular
the separate explicit ARGB8888 linear-modifier allocator preflight is
not replaced by this collector. Do not activate production frame
generation based on this evidence alone.
