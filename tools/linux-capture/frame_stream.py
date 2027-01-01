"""Emit bounded AF01 frame records or validate them on stdin."""
import argparse
import os
import select
import stat
import struct
import sys
import time

import probe

HEADER = struct.Struct("<4s4sIIIIQ")
MAX_BYTES = 32 << 20
MAX_COUNT = 120


def validate(magic, fmt, width, height, stride, size, pts, previous):
    if magic != b"AF01" or fmt != b"RGBA":
        raise ValueError("unsupported record version or format")
    if not (1 <= width <= 4096 and 1 <= height <= 4096):
        raise ValueError("invalid dimensions")
    if stride != width * 4 or size != height * stride or size > MAX_BYTES:
        raise ValueError("invalid stride or payload length")
    if type(pts) is not int or not previous < pts < (1 << 64) - 1:
        raise ValueError("missing or non-increasing PTS")


def check_count(count):
    if not 1 <= count <= MAX_COUNT:
        raise ValueError("expected 1..120 frames")


class Writer:
    """Synchronous mapped-frame callback. Never transmit source padding."""
    def __init__(self, write, count):
        check_count(count)
        self.write = write
        self.remaining = count
        self.previous = -1

    def __call__(self, data, width, height, stride, fmt, pts, offset=0):
        if not self.remaining:
            raise ValueError("too many frames")
        row = width * 4
        fields = (b"AF01", fmt.encode("ascii"), width, height, row, row * height, pts)
        validate(*fields, self.previous)
        if stride < row or offset < 0 or offset + (height - 1) * stride + row > len(data):
            raise ValueError("invalid source layout")
        pixels = memoryview(data).cast("B")
        self.write(HEADER.pack(*fields))
        if stride == row:
            self.write(pixels[offset:offset + row * height])
        else:
            for start in range(offset, offset + stride * height, stride):
                self.write(pixels[start:start + row])
        self.previous = pts
        self.remaining -= 1


def exact(source, size):
    data = bytearray()
    while len(data) < size:
        chunk = source.read(size - len(data))
        if not chunk:
            raise ValueError("truncated record")
        data.extend(chunk)
    return data


def records(source, count):
    check_count(count)
    previous = -1
    for _ in range(count):
        fields = HEADER.unpack(exact(source, HEADER.size))
        validate(*fields, previous)
        _, _, width, height, _, size, previous = fields
        yield width, height, previous, exact(source, size)
    if source.read(1):
        raise ValueError("unexpected trailing data")


def fixture(writer, count):
    check_count(count)
    for i in range(count):
        pixels = bytearray(b"\x12\x24\x38\xff" * (64 * 36))
        for y in range(14, 22):
            start = (64 * y + (i * 3) % 57) * 4
            pixels[start:start + 32] = b"\xff\xc0\x40\xff" * 8
        writer(pixels, 64, 36, 256, "RGBA", i * 1_000_000_000 // 60)


def pipe_write(fd, data, deadline):
    view = memoryview(data)
    while view:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([], [fd], [], left)[1]:
            raise TimeoutError("frame output timed out")
        try:
            sent = os.write(fd, view)
        except BlockingIOError:
            continue
        view = view[sent:]


def portal(fd, count, seconds):
    if not stat.S_ISFIFO(os.fstat(fd).st_mode):
        raise ValueError("portal requires a pipe to a trusted consumer")
    blocking = os.get_blocking(fd)
    try:
        os.set_blocking(fd, False)

        def start(deadline):
            return Writer(lambda data: pipe_write(fd, data, deadline), count)

        probe.live(start, count, seconds)
    finally:
        os.set_blocking(fd, blocking)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fixture", "portal", "check"))
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--seconds", type=int)
    args = parser.parse_args()
    try:
        check_count(args.count)
        if args.mode == "portal":
            if args.seconds is None or not 1 <= args.seconds <= 30:
                parser.error("portal requires --seconds 1..30")
            portal(sys.stdout.fileno(), args.count, args.seconds)
        elif args.seconds is not None:
            parser.error("--seconds applies only to portal")
        elif args.mode == "fixture":
            if sys.stdout.isatty():
                parser.error("pipe fixture stdout to a consumer")
            fixture(Writer(sys.stdout.buffer.write, args.count), args.count)
            sys.stdout.buffer.flush()
        else:
            for w, h, pts, pixels in records(sys.stdin.buffer, args.count):
                print(w, h, pts, len(pixels))
    except Exception as error:
        parser.exit(1, f"{args.mode}: {error}\n")


if __name__ == "__main__":
    main()
