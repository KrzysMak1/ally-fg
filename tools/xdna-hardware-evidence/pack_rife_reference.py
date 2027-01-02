#!/usr/bin/env python3
"""Pack supplied offline numeric fields. Never load or execute a model."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import qualify_rife
import reference_evidence as ref


def fixed_inputs():
    # The exact qualifier generator, using only NumPy (not midpoint/ORT).
    return qualify_rife.pairs(SimpleNamespace(np=ref.np,H=ref.H,W=ref.W),2)


def valid_digest(value):
    return type(value) is str and bool(ref.HEX.fullmatch(value))


def input_manifest():
    feeds = fixed_inputs()
    return dict(status='fixed_synthetic_input_identities',model_sha256=ref.MODEL,
                pairs=[dict(reference_pair=i,input_sha256=list(ref.input_key(feed)))
                       for i,feed in enumerate(feeds)])


def field(path, expected, extent):
    if not valid_digest(expected):
        raise ValueError('explicit lower-case field digest required')
    raw=ref.read_exact(Path(path),extent)
    if ref.digest(raw) != expected:
        raise ValueError('supplied field digest mismatch')
    return raw


def publish(output,raw):
    # Atomic no-replace publication of complete private bytes, not a
    # security boundary against arbitrary same-UID filesystem mutations.
    fd,temp=tempfile.mkstemp(prefix='.rife-reference-',suffix='.tmp',dir=output.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            os.fchmod(out.fileno(),0o600)
            if out.write(raw) != len(raw):
                raise OSError('short reference write')
            out.flush();os.fsync(out.fileno())
        os.link(temp,output,follow_symlinks=False)
    finally:
        os.unlink(temp)


def pack(output,model_sha256,entries):
    if model_sha256 != ref.MODEL or type(entries) not in (list,tuple) or len(entries)!=3:
        raise ValueError('exact pinned model and three ordered pairs required')
    feeds=fixed_inputs()
    parts=[ref.HEADER.pack(ref.MAGIC,bytes.fromhex(ref.MODEL),ref.H,ref.W,3)]
    for feed,entry in zip(feeds,entries):
        if type(entry) not in (list,tuple) or len(entry)!=6:
            raise ValueError('input A/B digests, flow/mask paths and hashes required')
        a,b,flow_path,flow_sha,mask_path,mask_sha=entry
        if not valid_digest(a) or not valid_digest(b) or (a,b)!=ref.input_key(feed):
            raise ValueError('supplied input pair digest/order mismatch')
        flow=field(flow_path,flow_sha,ref.FLOW_BYTES)
        mask=field(mask_path,mask_sha,ref.MASK_BYTES)
        # Shared qualifier ABI validation, including exact LE canonical
        # bytes, fixed tensor geometry, finite flow and mask bounds.
        if ref.fields(*ref.arrays(flow,mask)) != (flow,mask):
            raise ValueError('noncanonical field bytes')
        parts.extend((bytes.fromhex(a),bytes.fromhex(b),flow,mask))
    raw=b''.join(parts)
    if len(raw)!=ref.FILE_BYTES:
        raise ValueError('unexpected packed reference extent')
    result=dict(status='packed_supplied_offline_reference',model_sha256=ref.MODEL,
                reference_format='RIFREF01 little-endian FP32 NCHW',reference_bytes=len(raw),
                reference_sha256=ref.digest(raw),fp32_reference_provenance_verified=False,
                output_quality_verified=False,hardware_attestation=False,npu_only_verified=False)
    publish(Path(output),raw)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('inputs',help='print fixed synthetic input digests (no inference)')
    command=commands.add_parser('pack',help='pack exactly three supplied ordered field pairs')
    command.add_argument('--model-sha256',required=True)
    command.add_argument('--pair',action='append',nargs=6,required=True,
                         metavar=('A_SHA','B_SHA','FLOW_FILE','FLOW_SHA','MASK_FILE','MASK_SHA'))
    command.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        result=input_manifest() if args.command=='inputs' else pack(args.output,args.model_sha256,args.pair)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (OSError,ValueError,TypeError) as error:
        print(f'HOLD: offline reference packing unavailable ({type(error).__name__})',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
