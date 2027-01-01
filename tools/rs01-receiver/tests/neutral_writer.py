"""Private test subprocess, synthetic fields only. Not a model or authority."""
import hashlib
import os
import select
import struct
import sys
import time

data, receipt, generation, pair, first, second, w, h, a, b, deadline = map(int, sys.argv[1:])
assert data != receipt
flow = struct.pack("<ffff", 1., -2., 3., -4.) * (384 * 256)
mask = struct.pack("<f", .25) * (384 * 256)
payload = flow + mask
fmt = "<4sHHIQQQQIIQQQQ32s32s32s32s"
identity = (generation, pair, first, second, w, h, a, b, a + (b-a)//2, deadline)
hashes = (
    bytes.fromhex("dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"),
    bytes([0xaa]) * 32,
    bytes([0xbb]) * 32,
    hashlib.sha256(payload).digest(),
)
header = struct.pack(fmt, b"RS01", 1, 0, len(payload), *identity, *hashes)
ra = struct.pack(fmt, b"RA01", 1, 0, 0, *identity, *hashes)
assert len(header) == len(ra) == 212 <= os.fpathconf(receipt, "PC_PIPE_BUF")
os.set_blocking(data, False)
os.set_blocking(receipt, False)


def ready(fd):
    remaining = (deadline - time.monotonic_ns()) / 1e9
    if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
        raise TimeoutError("synthetic writer deadline")


view = memoryview(header + payload)
while view:
    ready(data)
    try:
        n = os.write(data, view[:4093])
    except BlockingIOError:
        continue
    if n <= 0:
        raise OSError("no progress")
    view = view[n:]
# Separate atomic receipt after the complete tentative write; test only.
while True:
    ready(receipt)
    try:
        assert os.write(receipt, ra) == len(ra)
        break
    except BlockingIOError:
        continue
os.close(data)
os.close(receipt)
