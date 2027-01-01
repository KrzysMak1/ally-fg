"""Opt-in DualPyr v4 host prototype. No capture, presentation or disk output.

Use Pipeline(directory, trust_linux_contexts=True).push(generation, id, bgra)
with already resized uint8 [256,384,4] frames. Returns (status, pair, textures).
Only 'ready' carries contiguous little-endian RGBA16F [3,128,192,4] for t2..t4.
Run sequentially. Hardware execution still needs independent confirmation.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

import preflight
from run_device_smoke import check_context
import validate_provider as v

ENC, COARSE, REF = v.ABI


def _sessions(directory):
    if sys.platform != "linux":
        raise ValueError("Linux required")
    import onnxruntime as ort
    v.require_provider(v.inventory(ort))
    if not any(d["amdxdna_bound"] and "rw" in d["nodes"].values()
               for d in preflight.devices(Path("/"))):
        raise ValueError("no accessible amdxdna device")
    blobs = v.read_models(Path(directory))
    for blob in blobs.values():
        check_context(blob)
    return {n: v.admitted_session(ort, n, blobs[n])[0] for n in v.ABI}


def _validate(values, spec):
    if len(values) != len(spec):
        raise ValueError("tensor count")
    for a, (key, shape) in zip(values, spec):
        if (not isinstance(a, np.ndarray) or a.dtype != np.float32
                or list(a.shape) != shape or not np.isfinite(a).all()):
            raise ValueError(f"invalid tensor {key}")


def _up(a):
    # src/ort_npu.rs bilinear_up2_seq, horizontal first, align_corners=False.
    for axis in (3, 2):
        size = a.shape[axis]
        x = np.arange(2 * size, dtype=np.float32) * .5 - .25
        lo = np.floor(x)
        weight = (x - lo).reshape((-1, 1) if axis == 2 else (-1,))
        idx = lo.astype(np.intp)
        a = (a.take(idx, axis=axis, mode="clip") * (1 - weight)
             + a.take(idx + 1, axis=axis, mode="clip") * weight)
    return a


def _nearest(a):
    return a.repeat(2, axis=2).repeat(2, axis=3)


def _warp(a, flow):
    h, w = a.shape[2:]
    y, x = np.indices((h, w), dtype=np.float32)
    qx = (x + flow[0] * 16).clip(0, w - 1)
    qy = (y + flow[1] * 16).clip(0, h - 1)
    ix, iy = qx.astype(np.intp), qy.astype(np.intp)
    dx, dy = qx - np.floor(qx), qy - np.floor(qy)
    jx, jy = np.minimum(ix + 1, w - 1), np.minimum(iy + 1, h - 1)
    return np.ascontiguousarray(
        a[:, :, iy, ix] * ((1 - dx) * (1 - dy))
        + a[:, :, iy, jx] * (dx * (1 - dy))
        + a[:, :, jy, ix] * ((1 - dx) * dy)
        + a[:, :, jy, jx] * (dx * dy))


def _pack(ab, logits):
    # Match Rust f32_to_f16 including ties, saturation and its subnormal path.
    planes = np.concatenate((ab, logits), axis=1).reshape(3, 4, 128, 192)
    bits = planes.view(np.uint32)
    sign = (bits >> 16) & 0x8000
    exp = ((bits >> 23) & 255).astype(np.int32) - 112
    mant = bits & 0x7fffff
    normal = (exp << 10) + ((mant + 4096) >> 13).astype(np.int32)
    shift = (14 - exp).clip(0, 24).astype(np.uint32)
    tiny = (((mant | 0x800000) >> shift) + 1) >> 1
    mag = np.where(exp > 0, np.minimum(normal, 0x7bff), np.where(exp < -10, 0, tiny))
    return np.ascontiguousarray((sign | mag).transpose(0, 2, 3, 1), dtype="<u2").view("<f2")


def _motion(prev, curr, streak):
    a, b = (x.reshape(3, -1)[:, ::17] for x in (prev, curr))
    # Sequential f32 accumulation in pixel then RGB order as in src/motion.rs.
    sad = np.cumsum(np.abs(b - a).T.ravel(), dtype=np.float32)[-1] / np.float32(a.size)

    def hist(data):
        return np.stack([np.bincount(row, minlength=16)
                         for row in (data * np.float32(15.999)).astype(np.int32)])

    delta = np.abs(hist(a) - hist(b)).astype(np.float32)
    l1 = np.cumsum(delta * np.float32(1 / a.shape[1]))[-1] / np.float32(3)
    cut = (sad > np.float32(.16) or (sad > np.float32(.035) and l1 > np.float32(.28))
           or (sad > np.float32(.025) and l1 > np.float32(.42)))
    return cut, not cut and sad < np.float32(.0035 if streak >= 10 else .0008)


class Pipeline:
    def __init__(self, directory, *, trust_linux_contexts=False):
        if trust_linux_contexts is not True:
            raise ValueError("explicit trust required")
        self._sessions = _sessions(directory)
        self.reset()

    def reset(self):
        self.generation = self.frame_id = self.previous = self.features = self.older = None
        self.streak = 0

    def _run(self, name, *args):
        ins, outs = v.ABI[name]
        _validate(args, ins)
        session = self._sessions[name]
        if not v.valid_registration(session):
            raise ValueError("provider changed")
        values = session.run([k for k, _ in outs], {k: a for (k, _), a in zip(ins, args)})
        if not v.valid_registration(session):
            raise ValueError("provider changed")
        _validate(values, outs)
        return values

    def push(self, generation, frame_id, bgra):
        if any(type(i) is not int or not 0 <= i < 2**64 for i in (generation, frame_id)):
            raise ValueError("expected unsigned 64-bit IDs")
        if generation != self.generation:
            self.reset()
            self.generation = generation
        elif self.frame_id is not None and frame_id <= self.frame_id:
            return "stale", None, None
        if (not isinstance(bgra, np.ndarray) or bgra.shape != (256, 384, 4)
                or bgra.dtype != np.uint8):
            raise ValueError("expected 256x384 BGRA8")
        rgb = np.ascontiguousarray(bgra[:, :, 2::-1].transpose(2, 0, 1)[None], np.float32)
        rgb *= np.float32(1 / 255)
        pair = None if self.frame_id is None else (self.frame_id, frame_id)
        cut = False
        if pair:
            cut, static = _motion(self.previous, rgb, self.streak)
            if static:
                self.streak = min(self.streak + 1, 2**32 - 1)
                return "static", pair, None
        # Commit history only after all required stages succeed.
        with np.errstate(over="raise", invalid="raise"):
            current = self._run(ENC, rgb)
            if not pair or cut:
                status, textures, older = "cut" if cut else "primed", None, current[1]
            else:
                status, textures, older = "ready", self._refine(current), self.features[1]
        self.previous, self.features, self.older = rgb, current, older
        self.frame_id, self.streak = frame_id, 0
        return status, pair, textures

    def _refine(self, current):
        f0, f1 = self.features, current
        ab, c, ctx, ui = self._run(COARSE, self.older, f0[1], f1[1], f0[2], f1[2],
                                   np.full((1, 1, 32, 48), .5, np.float32))
        flow = _up(ab)
        warps = [_warp(f, flow[0, i:i + 2]) for i, f in
                 zip((0, 2, 4, 6), (f0[0], f1[0], f0[0], f1[0]))]
        return _pack(*self._run(REF, f0[0], f1[0], *warps, flow, _up(c), _nearest(ctx),
                                _nearest(ui), np.full((1, 1, 64, 96), .5, np.float32)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--run-trusted-linux-contexts", action="store_true", required=True)
    args = parser.parse_args()
    report = {"hardware_execution": "unverified", "frames": []}
    try:
        pipeline = Pipeline(args.models, trust_linux_contexts=args.run_trusted_linux_contexts)
        frame = np.zeros((256, 384, 4), np.uint8)
        frame[:, 32:96, :3] = 128
        for i in range(3):
            status, pair, _ = pipeline.push(0, i, np.roll(frame, i * 4, axis=1))
            report["frames"].append(dict(status=status, pair=pair))
            if status != ("primed" if i == 0 else "ready"):
                raise ValueError("unexpected synthetic sequence")
    except (Exception, SystemExit) as exc:
        report["error"] = str(exc)
    print(json.dumps(report))
    return int("error" in report)


if __name__ == "__main__":
    sys.exit(main())
