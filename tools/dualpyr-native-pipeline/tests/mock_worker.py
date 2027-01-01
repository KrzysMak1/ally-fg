"""Test-only AFGP byte fixture. NOT a model or inference fallback."""
import struct
import sys
import time

HEADER = struct.Struct("<4sHHIQQQ")
FRAME = 384 * 256 * 4
TEXTURES = 3 * 192 * 128 * 8
case = sys.argv[1]
source, output = sys.stdin.buffer, sys.stdout.buffer
anchor = None
generation = None


def exact(n):
    data = bytearray()
    while len(data) < n:
        part = source.read(n - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return data


while True:
    first = source.read(1)
    if not first:
        break
    magic, version, kind, size, gen, current, reserved = HEADER.unpack(first + exact(35))
    assert (magic, version, kind, size, reserved) == (b"AFGP", 1, 1, FRAME, 0)
    frame = exact(size)
    if case == "colors":
        # Uniform source RGB changes by 8 on each capture; the actual Vulkan
        # downscale must retain the color channels in BGRA order.
        expected = bytes((30 + 8*(current-1), 20 + 8*(current-1), 10 + 8*(current-1), 255))
        assert frame[:4] == expected, "NPU input channel mismatch"
        assert frame[-4:] == expected, "NPU input boundary mismatch"
    if gen != generation:
        generation, anchor = gen, current
        reply_kind, previous, texture = 2, current, b""
    elif case == "history" and gen == 1 and current == 2:
        reply_kind, previous, texture = 3, anchor, b""
    elif case == "history" and gen == 1 and current == 5:
        reply_kind, previous, texture = 4, anchor, b""
        anchor = current
    else:
        reply_kind, previous, texture = 6, anchor, bytes(TEXTURES)
        anchor = current
        if case == "bad_id":
            previous = 99
        if case == "late":
            time.sleep(.02)
    output.write(HEADER.pack(b"AFGP",1,reply_kind,len(texture),gen,previous,current))
    output.write(texture)
    output.flush()
