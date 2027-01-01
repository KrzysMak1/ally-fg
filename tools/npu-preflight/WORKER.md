# AFGP v1 local worker

Spawn a trusted child with separate anonymous pipes for stdin and stdout.
Keep stderr separate and drain it or inherit it. Do not merge it into stdout.
Use the environment and trusted Linux contexts described in DEVICE_SMOKE.md.

```sh
python3 -B tools/npu-preflight/dualpyr_worker.py --models /trusted/linux --run-trusted-linux-contexts
```

The worker admits all three VitisAI sessions before reading. There is no
startup greeting. Admission failure can send a fatal reply before the first
write completes. Handle broken pipes and enforce a parent-side deadline.
No authentication or network service is provided. Frames and textures stay
in process memory and pipes. A provider may create its own runtime caches.
Success cannot prove hardware execution.

## Header

All messages use exactly 36 bytes, little endian, no padding, followed by
the declared payload. Decode individual fields rather than a native struct.

| Offset | Type | Meaning |
|---:|---|---|
| 0 | 4 bytes | ASCII AFGP |
| 4 | u16 | version 1 |
| 6 | u16 | kind |
| 8 | u32 | payload bytes excluding header |
| 12 | u64 | generation |
| 20 | u64 | first ID |
| 28 | u64 | second ID |

| Kind | Message | Bytes | First, second |
|---:|---|---:|---|
| 1 | frame request | 393216 | current, zero |
| 2 | primed | 0 | current, current |
| 3 | static | 0 | previous, current |
| 4 | cut | 0 | previous, current |
| 5 | stale | 0 | current, current |
| 6 | ready | 589824 | previous, current |
| 7 | fatal | 0 | zero, zero |

Generation echoes the request except fatal, which zeros all three IDs.
Use increasing IDs per generation. Change generation on source resets.
Static and stale do not advance cached history. A cut primes new history.
Use returned IDs to match retained originals, never assume adjacent IDs.

Requests are tight top-down BGRA8, 384 by 256, row stride 1536. Ready
contains three consecutive top-down textures in shader t2/t3/t4 order
(flow A, flow B, logits), each 192 by 128, RGBA binary16 little-endian,
row stride 1536, plane stride 196608. Reject nonfinite values.

Write one full request and read exactly one reply before the next request.
Validate headers and fixed lengths before allocating. Close stdin on a
record boundary after at most 65536 requests and expect EOF and exit 0.
Restart with fresh history for another batch. A fatal response, short read,
unexpected bytes, timeout or nonzero exit ends the stream. Discard pending
textures and never retry with CPU or GPU inference.
