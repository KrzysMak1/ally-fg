"""Trusted local DualPyr worker. See WORKER.md for the AFGP v1 pipe ABI."""
import argparse
import os
from pathlib import Path
import struct
import sys

HEADER = struct.Struct("<4sHHIQQQ")
MAGIC = b"AFGP"
VERSION = 1
FRAME_BYTES = 384 * 256 * 4
TEXTURE_BYTES = 3 * 192 * 128 * 4 * 2
MAX_FRAMES = 65536
STATUS = {"primed": 2, "static": 3, "cut": 4, "stale": 5, "ready": 6}
ERROR = HEADER.pack(MAGIC, VERSION, 7, 0, 0, 0, 0)


def _read(stream, size, boundary=False):
    data = bytearray(size)
    offset = 0
    while offset < size:
        n = stream.readinto(memoryview(data)[offset:])
        if n == 0 and boundary and offset == 0:
            return None
        if not n:
            raise ValueError("incomplete record")
        offset += n
    return data


def _write(stream, data):
    view = memoryview(data).cast("B")
    while view:
        n = stream.write(view)
        if not n:
            raise OSError("short write")
        view = view[n:]
    stream.flush()


def _response(pipeline, generation, current, pixels):
    import numpy as np
    frame = np.frombuffer(pixels, np.uint8).reshape(256, 384, 4)
    status, pair, textures = pipeline.push(generation, current, frame)
    kind = STATUS[status]
    if status in ("primed", "stale"):
        if pair is not None:
            raise ValueError("unexpected pair")
        first = current
    else:
        first, second = pair
        if second != current or not 0 <= first < current:
            raise ValueError("invalid pair")
    length = 0
    if status == "ready":
        if (not isinstance(textures, np.ndarray) or textures.shape != (3, 128, 192, 4)
                or textures.dtype != np.dtype("<f2") or not textures.flags.c_contiguous
                or textures.nbytes != TEXTURE_BYTES or not np.isfinite(textures).all()):
            raise ValueError("invalid textures")
        length = TEXTURE_BYTES
    elif textures is not None:
        raise ValueError("unexpected payload")
    return HEADER.pack(MAGIC, VERSION, kind, length, generation, first, current), textures


def serve(source, sink, admit):
    try:
        pipeline = admit()
        count = 0
        while True:
            if count == MAX_FRAMES:
                if _read(source, 1, boundary=True) is not None:
                    raise ValueError("frame limit")
                return 0
            raw = _read(source, HEADER.size, boundary=True)
            if raw is None:
                return 0
            magic, version, kind, size, gen, frame_id, reserved = HEADER.unpack(raw)
            if (magic, version, kind, size, reserved) != (MAGIC, VERSION, 1, FRAME_BYTES, 0):
                raise ValueError("invalid header")
            reply, data = _response(pipeline, gen, frame_id, _read(source, FRAME_BYTES))
            # A partial write is terminal. Never append an error inside a payload.
            try:
                _write(sink, reply)
                if data is not None:
                    _write(sink, data)
            except OSError:
                return 1
            count += 1
    except (Exception, SystemExit) as exc:
        try:
            _write(sink, ERROR)
        except OSError:
            pass
        print(f"DualPyr worker stopped: {type(exc).__name__}", file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--run-trusted-linux-contexts", action="store_true", required=True)
    args = parser.parse_args()

    def admit():
        from dualpyr_pipeline import Pipeline
        return Pipeline(args.models, trust_linux_contexts=args.run_trusted_linux_contexts)

    # Keep native library diagnostics and incidental stdin reads off the protocol.
    with os.fdopen(os.dup(0), "rb", buffering=0) as source, \
            os.fdopen(os.dup(1), "wb", buffering=0) as sink:
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0)
        os.dup2(2, 1)
        return serve(source, sink, admit)


if __name__ == "__main__":
    sys.exit(main())
