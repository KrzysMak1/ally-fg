"""Protocol-only mock child for tests; never call an inference provider."""
import os
import struct
import sys
import time

HEADER = struct.Struct("<4sHHIQQQ")
FRAME_BYTES = 393216
TEXTURE_BYTES = 589824
case = sys.argv[1]
source = sys.stdin.buffer
sink = sys.stdout.buffer


def write(kind, generation=0, first=0, second=0, payload=b"", *, length=None, magic=b"AFGP", version=1):
    raw = HEADER.pack(magic, version, kind, len(payload) if length is None else length,
                      generation, first, second)
    # Force many reads and writes, including a split header.
    for i in range(0, len(raw), 3):
        sink.write(raw[i:i + 3])
        sink.flush()
    for i in range(0, len(payload), 4093):
        sink.write(payload[i:i + 4093])
        sink.flush()


def exact(n):
    data = bytearray()
    while len(data) < n:
        x = source.read(min(1379, n - len(data)))
        if not x:
            raise EOFError
        data.extend(x)
    return data


def req():
    magic, version, kind, length, gen, current, reserved = HEADER.unpack(exact(36))
    assert (magic, version, kind, length, reserved) == (b"AFGP", 1, 1, FRAME_BYTES, 0)
    frame = exact(FRAME_BYTES)
    assert len(frame) == FRAME_BYTES
    return gen, current


def pack():
    half = struct.pack("<HHHH", 0x3C00, 0x8000, 0x7BFF, 0x0001)
    return half * (TEXTURE_BYTES // len(half))


if case == "early_fatal":
    write(7)
    sys.exit(1)
if case == "early_fragment":
    raw = HEADER.pack(b"AFGP", 1, 2, 0, 1, 10, 10)
    sink.write(raw[:3])
    sink.flush()
    req()
    sink.write(raw[3:])
    sink.flush()
    assert not source.read(1)
    sys.exit(0)
if case == "early_reply":
    write(2, 1, 10, 10)
    time.sleep(10)
if case == "stall_write":
    time.sleep(10)
if case == "empty":
    assert not source.read(1)
    sys.exit(0)

g, f = req()
if case == "stall_read":
    time.sleep(10)
if case == "short_header":
    sink.write(b"AFGP")
    sink.flush()
    sys.exit(1)
if case == "bad_magic":
    write(2, g, f, f, magic=b"NOPE")
    sys.exit(1)
if case == "bad_version":
    write(2, g, f, f, version=2)
    sys.exit(1)
if case == "bad_length":
    write(2, g, f, f, length=0xFFFFFFFF)
    sys.exit(1)
if case == "bad_kind":
    write(99, g, f, f)
    sys.exit(1)
if case == "bad_generation":
    write(2, g + 1, f, f)
    sys.exit(1)
if case == "bad_ids":
    write(2, g, f - 1, f)
    sys.exit(1)
if case == "bad_fatal":
    write(7, g, f, f)
    sys.exit(1)

write(2, g, f, f)
if case in ("good", "wrong_anchor", "nonfinite", "short_payload", "bad_ready_size", "unexpected_stale", "unexpected_primed"):
    anchor = f
    g, f = req()
    if case == "wrong_anchor":
        write(6, g, anchor + 1, f, length=TEXTURE_BYTES)
        sys.exit(1)
    if case == "nonfinite":
        data = bytearray(pack())
        data[-2:] = struct.pack("<H", 0x7C00)
        write(6, g, anchor, f, data)
        sys.exit(1)
    if case == "short_payload":
        write(6, g, anchor, f, b"\x00\x00", length=TEXTURE_BYTES)
        sys.exit(1)
    if case == "bad_ready_size":
        write(6, g, anchor, f, length=TEXTURE_BYTES - 2)
        sys.exit(1)
    if case == "unexpected_stale":
        write(5, g, f, f)
        sys.exit(1)
    if case == "unexpected_primed":
        write(2, g, f, f)
        sys.exit(1)
    write(3, g, anchor, f)
    g, f = req()
    write(5, g, f, f)
    g, f = req()
    write(6, g, anchor, f, pack())
    anchor = f
    g, f = req()
    write(4, g, anchor, f)
    anchor = f
    g, f = req()
    write(6, g, anchor, f, pack())
    g, f = req()
    write(2, g, f, f)

assert not source.read(1)
if case == "trailing":
    sink.write(b"X")
    sink.flush()
elif case == "nonzero":
    sys.exit(3)
elif case == "stall_exit":
    os.close(1)
    time.sleep(10)
