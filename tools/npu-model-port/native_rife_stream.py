"""Opt-in native VitisAI RIFE streaming diagnostic, synthetic inputs only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import stat
import struct
import subprocess
import tempfile
import time

import native_rife_admit as admission

H, W = 256, 384
INPUT_BYTES = 6*H*W*4
OUTPUT_BYTES = 5*H*W*4
HEADER = struct.Struct("<4sIQQQQQ")
MAX_PAIRS = 32


def remaining(deadline):
    seconds=(deadline-time.monotonic_ns())/1e9
    if seconds<=0:
        raise TimeoutError("Pair deadline expired")
    return seconds


def write_until(pipe,data,deadline):
    admission.write_all(pipe,data,remaining(deadline))


def read_until(pipe,size,deadline):
    if not 0<size<=OUTPUT_BYTES:
        raise ValueError("Invalid candidate length")
    data=bytearray()
    while len(data)<size:
        if not select.select([pipe],[],[],remaining(deadline))[0]:
            raise TimeoutError("Native candidate timeout")
        chunk=os.read(pipe.fileno(),min(65536,size-len(data)))
        if not chunk:
            raise ValueError("Truncated native candidate")
        data.extend(chunk)
    return bytes(data)


def profile_record(root,generation,pair):
    # ORT per-run profiler writes prefix_[timestamp].json in the private
    # root; require one exact prefix, never reuse/import an external trace.
    prefix=f"rife_{generation}_{pair}_"
    found=None
    fd=os.open(root,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        with os.scandir(fd) as entries:
            for i,entry in enumerate(entries,1):
                if i>admission.MAX_CACHE_ENTRIES:
                    raise ValueError("Profile traversal bound")
                if entry.name.startswith(prefix) and entry.name.endswith(".json"):
                    if found is not None or not stat.S_ISREG(entry.stat(follow_symlinks=False).st_mode):
                        raise ValueError("Ambiguous native profile")
                    found=entry.name,admission.bounded_read(entry.name,16 << 20,dir_fd=fd)
    finally:
        os.close(fd)
    if found is None:
        raise ValueError("Missing native profile")
    name,raw=found
    def unique(items):
        obj=dict(items)
        if len(obj)!=len(items):
            raise ValueError("Duplicate profile key")
        return obj
    from midpoint import verify_runs
    events=json.loads(raw,object_pairs_hook=unique)
    verify_runs(events,1)
    duration,=(e["dur"] for e in events if e.get("cat")=="Session" and e.get("name")=="model_run")
    return dict(name=name,sha256=hashlib.sha256(raw).hexdigest(),ort_model_run_us=duration)


def validate_input_arrays(a,b):
    import numpy as np
    for value in (a,b):
        if (value.shape!=(1,3,H,W) or value.dtype!=np.float32
                or not value.flags.c_contiguous or not np.isfinite(value).all()
                or value.min()<0 or value.max()>1):
            raise ValueError("Invalid reduced RGB input")


def input_bytes(a,b):
    validate_input_arrays(a,b)
    return a.astype("<f4",copy=False).tobytes()+b.astype("<f4",copy=False).tobytes()


def validate_candidate(data):
    import numpy as np
    from midpoint import validate
    if len(data)!=OUTPUT_BYTES:
        raise ValueError("Invalid candidate bytes")
    raw=np.frombuffer(data,"<f4")
    flow=raw[:4*H*W].reshape(1,4,H,W)
    mask=raw[4*H*W:].reshape(1,1,H,W)
    validate(flow,mask)


def pair_ids(generation,pair,first,second):
    if (any(type(x) is not int or not 0<x<2**64 for x in (generation,pair,first,second))
            or second<=first):
        raise ValueError("Invalid pair identity")


def run_pair(child,root,report,generation,pair,first,second,a,b,timeout_ms,*,verify=None):
    pair_ids(generation,pair,first,second)
    if type(timeout_ms) is not int or not 1<=timeout_ms<=30000:
        raise ValueError("Invalid pair timeout")
    data=input_bytes(a,b)
    deadline=time.monotonic_ns()+timeout_ms*1_000_000
    return _run_pair_data(child,root,report,generation,pair,first,second,data,deadline,verify=verify)


def run_pair_until(child,root,report,generation,pair,first,second,a,b,deadline,*,verify=None):
    """Same strict per-run gate, with an exact caller-owned absolute deadline."""
    pair_ids(generation,pair,first,second)
    if type(deadline) is not int or not 0<deadline<2**64 or remaining(deadline)>30:
        raise ValueError("Invalid absolute pair deadline")
    data=input_bytes(a,b)
    if verify is not None: verify()
    remaining(deadline)
    return _run_pair_data(child,root,report,generation,pair,first,second,data,deadline,verify=verify)


def _run_pair_data(child,root,report,generation,pair,first,second,data,deadline,*,verify=None):
    token=(generation,pair,first,second,deadline)
    write_until(child.stdin,HEADER.pack(b"RFS1",INPUT_BYTES,*token),deadline)
    write_until(child.stdin,data,deadline)
    response=HEADER.unpack(read_until(child.stdout,HEADER.size,deadline))
    if response!=(b"RFR1",OUTPUT_BYTES,*token):
        raise ValueError("Native candidate identity mismatch")
    candidate=read_until(child.stdout,OUTPUT_BYTES,deadline)
    validate_candidate(candidate)
    # The child is waiting on the acknowledgement with same session and
    # RunOptions alive. No unverified data is returned to the caller.
    profile=profile_record(root,generation,pair)
    if admission.report_summary(root)!=report:
        raise ValueError("Compiler report changed")
    if verify: verify()
    remaining(deadline)
    write_until(child.stdin,b"A",deadline)
    return candidate,profile


def open_admitted(child,root,model,compile_timeout,*,admission_check=None):
    # Preserve admission ordering: generic provider refusal precedes all
    # model access or reduced frame input.
    admission.marker(child.stdout,b"READY\n",30)
    if admission_check is not None: admission_check()
    data=admission.pinned_model(model)
    if admission_check is not None: admission_check()
    admission.write_all(child.stdin,struct.pack("<Q",len(data)),60)
    admission.write_all(child.stdin,data,60)
    del data
    admission.marker(child.stdout,b"ADMITTED\n",compile_timeout)
    report=admission.report_summary(root)
    if admission_check is not None: admission_check()
    admission.write_all(child.stdin,b"GO\n",15)
    return report


def supervise(child,root,model,compile_timeout,pairs,timeout_ms,*,level=None):
    verify=admission.profile_guard(child,root,level)
    report=open_admitted(child,root,model,compile_timeout,admission_check=verify)
    import numpy as np
    rng=np.random.default_rng(422)
    a=rng.random((1,3,H,W),dtype=np.float32)
    records=[]
    for pair in range(1,pairs+1):
        b=np.ascontiguousarray(np.roll(a,1,axis=3))
        start=time.monotonic_ns()
        candidate,profile=run_pair(child,root,report,1,pair,pair,pair+1,a,b,timeout_ms,verify=verify)
        elapsed=time.monotonic_ns()-start
        records.append(dict(pair=pair,profile=profile,verified_pair_ns=elapsed,field_sha256=hashlib.sha256(candidate).hexdigest()))
        del candidate
        a=b
    child.stdin.close()
    admission.marker(child.stdout,b"DONE\n",30)
    admission.expect_eof(child.stdout,5)
    admission.wait_leader_unreaped(child,30)
    return report,records


def run(binary,library,model,compile_timeout,pairs,timeout_ms,*,level=None):
    if level is not None:
        admission.vaiml_bytes(level)
    if (not binary.is_absolute() or not library.is_absolute()
            or type(compile_timeout) is not int or not 1<=compile_timeout<=3600
            or type(pairs) is not int or not 1<=pairs<=MAX_PAIRS
            or type(timeout_ms) is not int or not 1<=timeout_ms<=30000):
        raise ValueError("Explicit trusted paths and bounded diagnostic required")
    if os.getuid()==0 or os.getuid()!=os.geteuid():
        raise ValueError("Normal-user diagnostic required")
    env=dict(os.environ)
    for name,value in (("XLNX_ONNX_EP_REPORT_FILE",admission.REPORT),("ORT_LOAD_CONFIG_FROM_MODEL","0")):
        if name in env and env[name]!=value:
            raise ValueError("Conflicting admission environment")
        env[name]=value
    with tempfile.TemporaryDirectory(prefix="ally-rife-native-stream-") as tmp:
        root=Path(tmp).resolve()
        child=subprocess.Popen([str(binary),"--stream-trusted-vitisai-only",str(library),str(root)]
                               + ([] if level is None else [f"--vaiml-level={level}"]),
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,
                               env=env,start_new_session=True)
        try:
            report,records=supervise(child,root,model,compile_timeout,pairs,timeout_ms,level=level)
        finally:
            try:
                status=admission.terminate_owned_group(child)
            finally:
                child.stdin.close()
                child.stdout.close()
        if status!=0 or admission.report_summary(root)!=report:
            raise ValueError("Native stream teardown/report failed")
        for record in records:
            if profile_record(root,1,record["pair"])!=record["profile"]:
                raise ValueError("Completed native profile changed")
        return dict(status="native_vitisai_synthetic_stream_diagnostic",
                    **admission.profile_result(root,level),model_sha256=admission.PINNED,compiler=report,pairs=pairs,
                    fields=[dict(pair=r["pair"],verified_pair_ns=r["verified_pair_ns"],field_sha256=r["field_sha256"],
                                 ort_model_run_us=r["profile"]["ort_model_run_us"],profile_sha256=r["profile"]["sha256"]) for r in records],
                    hardware_verified=False,npu_only_verified=False,
                    bf16_reference_compared=False,live_pipeline_verified=False,
                    streaming_qualified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--trusted-vitisai-library",required=True,type=Path)
    parser.add_argument("--model",required=True,type=Path)
    parser.add_argument("--compile-timeout",type=int,default=1800)
    parser.add_argument("--pairs",type=int,default=2)
    parser.add_argument("--pair-timeout-ms",type=int,default=30000)
    parser.add_argument("--vaiml-level",type=int,choices=(1,2,3))
    args=parser.parse_args()
    try:
        print(json.dumps(run(args.binary,args.trusted_vitisai_library,args.model,
                             args.compile_timeout,args.pairs,args.pair_timeout_ms,level=args.vaiml_level)))
    except (OSError,ValueError,RuntimeError,TimeoutError,KeyError,TypeError,
            subprocess.TimeoutExpired,ImportError) as error:
        raise SystemExit(f"HOLD: native synthetic stream diagnostic ({type(error).__name__})") from None


if __name__=="__main__":
    main()
