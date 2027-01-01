"""RQ01 Linux qualification only. No live presentation or hardware attestation."""
import argparse
import fcntl
import os
import stat
import struct
import sys

import numpy as np

import midpoint as m

BATCH = struct.Struct("<4sI")
PAIR = struct.Struct("<IIQQ")
PIXELS = 384 * 256


def check_meta(meta, previous):
    w, h, a, b = meta
    if (any(type(x) is not int for x in meta) or not 2 <= w <= 4096
            or not 2 <= h <= 4096 or w*h*4 > 32 << 20
            or not 0 <= a < b < 2**64-1 or not 2 <= b-a <= 250_000_000
            or (previous and (w, h, a) != (*previous[:2], previous[3]))):
        raise ValueError("Invalid RQ01 geometry or timestamps")


def send(model, source, sink, count):
    if type(count) is not int or not 1 <= count <= m.MAX_PAIRS:
        raise ValueError("Invalid pair count")
    results = m.midpoints(model, source, count)
    if len(results) != count:
        raise ValueError("Incomplete batch")
    previous = None
    headers = []
    for result in results:
        meta = result.width, result.height, result.a_ns, result.b_ns
        check_meta(meta, previous)
        m.validate(result.flow, result.mask)
        headers.append(PAIR.pack(*meta))
        previous = meta

    def write(data):
        if sink.write(data) != len(data):
            raise OSError("Short RQ01 write")

    write(BATCH.pack(b"RQ01", count))
    for header, result in zip(headers, results):
        write(header)
        write(result.flow[0].transpose(1, 2, 0).astype("<f4", copy=False).tobytes())
        write(result.mask.astype("<f4", copy=False).tobytes())
    sink.flush()


def receive(source, expected):
    """Buffered receiver. Caller must also require successful worker exit."""
    magic, count = BATCH.unpack(m.exact(source, BATCH.size))
    if magic != b"RQ01" or not 1 <= count <= m.MAX_PAIRS or count != len(expected):
        raise ValueError("Bad RQ01 batch")
    pending = []
    previous = None
    for wanted in expected:
        meta = PAIR.unpack(m.exact(source, PAIR.size))
        check_meta(meta, previous)
        if meta != wanted:
            raise ValueError("Wrong source pair")
        flow = m.exact(source, PIXELS*16)
        mask = m.exact(source, PIXELS*4)
        rgba = np.frombuffer(flow, "<f4").reshape(-1, 4)
        weight = np.frombuffer(mask, "<f4")
        if (not np.isfinite(rgba).all() or not np.isfinite(weight).all()
                or (np.abs(rgba) > [383, 255, 383, 255]).any()
                or weight.min() < 0 or weight.max() > 1):
            raise ValueError("Invalid RQ01 fields")
        pending.append((meta, flow, mask))
        previous = meta
    if source.read(1) != b"":
        raise ValueError("Trailing RQ01 data")
    return tuple(pending)


def private_pipe(fd):
    if (fd < 3 or not stat.S_ISFIFO(os.fstat(fd).st_mode)
            or not os.readlink(f"/proc/self/fd/{fd}").startswith("pipe:[")
            or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_WRONLY
            or not os.get_blocking(fd)):
        raise ValueError("Expected inherited blocking anonymous write pipe")
    os.set_inheritable(fd, False)
    return os.fdopen(fd, "wb")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--pairs", type=int, required=True)
    parser.add_argument("--output-fd", type=int, required=True)
    args = parser.parse_args()
    try:
        with private_pipe(args.output_fd) as output:
            send(args.model, sys.stdin.buffer, output, args.pairs)
    except (ValueError, RuntimeError, OSError) as error:
        raise SystemExit(str(error))
