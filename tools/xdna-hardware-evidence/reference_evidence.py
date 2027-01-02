"""Bounded offline-reference numeric evidence only; never execute a model."""
from dataclasses import dataclass
import hashlib
import os
import re
import stat
import struct

import numpy as np

H, W = 256, 384
MODEL = 'dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24'
HEADER = struct.Struct('<8s32sIII')
MAGIC = b'RIFREF01'
FLOW_BYTES = 4*H*W*4
MASK_BYTES = H*W*4
RECORD_BYTES = 64 + FLOW_BYTES + MASK_BYTES
FILE_BYTES = HEADER.size + 3*RECORD_BYTES
MAX_PAIRS = 32
HEX = re.compile(r'[0-9a-f]{64}\Z')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def tensor(value, channels):
    if (type(value) is not np.ndarray or value.shape != (1, channels, H, W)
            or value.dtype != np.float32 or not value.flags.c_contiguous
            or not np.isfinite(value).all()):
        raise ValueError('invalid fixed FP32 tensor')
    return value.astype('<f4', copy=False).tobytes(order='C')


def fixed_frames():
    """The three already-specified synthetic inputs, no model execution."""
    a = np.random.default_rng(422).random((1,3,H,W), dtype=np.float32)
    return a, np.roll(a,6,axis=3), np.roll(a,-4,axis=2)


def input_key(feed):
    if type(feed) is not dict or set(feed) != {'a','b'}:
        raise ValueError('invalid input pair')
    result = []
    for name in ('a','b'):
        value = feed[name]
        raw = tensor(value,3)
        if value.min()<0 or value.max()>1:
            raise ValueError('invalid normalized input range')
        result.append(digest(raw))
    return tuple(result)


def fields(flow, mask):
    # Match the admitted Python midpoint ABI independently, not only shapes.
    raw_flow = tensor(flow, 4)
    raw_mask = tensor(mask, 1)
    if (np.abs(flow[:, ::2]).max() > W-1 or np.abs(flow[:, 1::2]).max() > H-1
            or mask.min() < 0 or mask.max() > 1):
        raise ValueError('invalid field range')
    return raw_flow, raw_mask


def arrays(raw_flow, raw_mask):
    if (type(raw_flow) is not bytes or type(raw_mask) is not bytes
            or len(raw_flow) != FLOW_BYTES or len(raw_mask) != MASK_BYTES):
        raise ValueError('invalid field byte extent')
    flow = np.frombuffer(raw_flow, '<f4').reshape(1,4,H,W)
    mask = np.frombuffer(raw_mask, '<f4').reshape(1,1,H,W)
    # On a non-little-endian host, canonical decode to native FP32 first.
    return flow.astype(np.float32,copy=False), mask.astype(np.float32,copy=False)


@dataclass(frozen=True)
class Record:
    key: tuple[str,str]
    flow: bytes
    mask: bytes


@dataclass(frozen=True)
class Reference:
    sha256: str
    records: tuple[Record,...]


def read_exact(path, extent=FILE_BYTES):
    if type(extent) is not int or extent not in (FILE_BYTES,FLOW_BYTES,MASK_BYTES):
        raise ValueError('unsupported reference extent')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as f:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size != extent:
            raise ValueError('invalid reference file extent/type')
        raw = f.read(extent+1)
        after = os.fstat(fd)
        identity = lambda st: (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
        if len(raw) != extent or identity(before) != identity(after):
            raise ValueError('reference file changed')
        return raw


def load(path, expected_sha256, model_sha256, feeds):
    if (type(expected_sha256) is not str or not HEX.fullmatch(expected_sha256)
            or model_sha256 != MODEL or type(feeds) not in (list,tuple) or len(feeds) != 3):
        raise ValueError('explicit pinned reference identity required')
    raw = read_exact(path)
    if digest(raw) != expected_sha256 or HEADER.unpack_from(raw) != (MAGIC,bytes.fromhex(MODEL),H,W,3):
        raise ValueError('reference identity mismatch')
    records = []
    for i,feed in enumerate(feeds):
        pos = HEADER.size + i*RECORD_BYTES
        key = (raw[pos:pos+32].hex(),raw[pos+32:pos+64].hex())
        if key != input_key(feed) or any(row.key == key for row in records):
            raise ValueError('reference input digest/order mismatch')
        pos += 64
        flow = raw[pos:pos+FLOW_BYTES]; mask = raw[pos+FLOW_BYTES:pos+FLOW_BYTES+MASK_BYTES]
        fields(*arrays(flow,mask))
        records.append(Record(key,flow,mask))
    return Reference(expected_sha256,tuple(records))


def capture(feed,flow,mask):
    # Snapshot immutable bytes, not a view into mutable vendor output storage.
    return Record(input_key(feed),*fields(flow,mask))


def errors(actual,reference):
    # Float64 arithmetic, nearest-rank absolute-error percentiles across all
    # scalar elements (no interpolation and no relative-error singularities).
    absolute = np.abs(actual.astype(np.float64)-reference.astype(np.float64)).reshape(-1)
    n = absolute.size
    indices = [(n*p+99)//100-1 for p in (50,95,99)]
    ranks = np.partition(absolute,indices)
    return dict(samples=int(n),max=float(absolute.max()),mean=float(absolute.mean()),
                **{f'p{p}':float(ranks[i]) for p,i in zip((50,95,99),indices)})


def compare(reference,captured):
    if (type(reference) is not Reference or type(reference.sha256) is not str
            or not HEX.fullmatch(reference.sha256) or type(reference.records) is not tuple
            or len(reference.records) != 3 or any(type(row) is not Record for row in reference.records)
            or type(captured) not in (list,tuple) or not 1<=len(captured)<=MAX_PAIRS):
        raise ValueError('invalid reference comparison count/identity')
    rows = []
    for i,item in enumerate(captured):
        if type(item) is not Record:
            raise ValueError('invalid captured record')
        matches = [(j,ref) for j,ref in enumerate(reference.records) if item.key == ref.key]
        if len(matches) != 1:
            raise ValueError('no exact reference pair')
        j,ref = matches[0]
        if j != (i+1)%3:
            raise ValueError('unexpected measured reference pair order')
        flow,mask = arrays(item.flow,item.mask)
        ref_flow,ref_mask = arrays(ref.flow,ref.mask)
        fields(flow,mask);fields(ref_flow,ref_mask)
        rows.append(dict(measured_run=i+1,reference_pair=j,input_a_sha256=item.key[0],input_b_sha256=item.key[1],
                         actual_flow_sha256=digest(item.flow),actual_mask_sha256=digest(item.mask),
                         reference_flow_sha256=digest(ref.flow),reference_mask_sha256=digest(ref.mask),
                         flow_abs_error=errors(flow,ref_flow),mask_abs_error=errors(mask,ref_mask)))
    return dict(status='compared_to_supplied_offline_reference',reference_sha256=reference.sha256,
                model_sha256=MODEL,reference_format='RIFREF01 little-endian FP32 NCHW',
                fp32_reference_provenance_verified=False,output_quality_verified=False,
                thresholds_applied=False,measured_pairs=rows)
