"""Neutral private stream wire fixture; no model, SDK or hardware execution."""
import json
import os
from pathlib import Path
import struct
import sys
from unittest.mock import patch

MODEL=b"neutral-stream-model"
HEADER=struct.Struct("<4sIQQQQQ")
INPUT_BYTES=6*256*384*4
OUTPUT_BYTES=5*256*384*4
REPORT={"deviceStat":[{"name":"all","nodeNum":1},{"name":"NPU","nodeNum":1}]}
PROFILE=[dict(cat="Session",name="model_run",ph="X",ts=10,dur=20),
         dict(cat="Node",name="fused_kernel_time",ph="X",ts=12,dur=6,
              args={"provider":"VitisAIExecutionProvider"})]


def exact(n):
    data=bytearray()
    while len(data)<n:
        part=os.read(0,min(n-len(data),65536))
        if not part:raise EOFError("Neutral stream EOF")
        data.extend(part)
    return bytes(data)


def write(data):
    view=memoryview(data)
    while view:
        count=os.write(1,view[:65536])
        if count<=0:raise OSError("Neutral write no progress")
        view=view[count:]


def native(root,level=None,mutate=False):
    # The outer owner alone holds process authority, and native sees only
    # its private stdio. Check exact inherited descriptor set.
    for entry in os.listdir("/proc/self/fd"):
        fd=int(entry)
        if fd<3:continue
        try:os.fstat(fd)
        except OSError:continue
        raise AssertionError("Unexpected native descriptor")
    if level is not None:
        import native_rife_admit as admission
        (root/"rife_vaiml.json").write_bytes(admission.vaiml_bytes(level))
        write(f"VAIML{level}\n".encode())
    write(b"READY\n")
    assert struct.unpack("<Q",exact(8))[0]==len(MODEL)
    assert exact(len(MODEL))==MODEL
    (root/"vitisai_ep_report.json").write_text(json.dumps(REPORT))
    write(b"ADMITTED\n")
    assert exact(3)==b"GO\n"
    fields=b"".join(struct.pack("<f",x)*(256*384) for x in (1.,-2.,3.,-4.,.25))
    while True:
        first=os.read(0,1)
        if not first:
            write(b"DONE\n")
            return
        token=HEADER.unpack(first+exact(HEADER.size-1))
        assert token[0]==b"RFS1" and token[1]==INPUT_BYTES
        assert exact(INPUT_BYTES)==bytes(INPUT_BYTES)
        (root/f"rife_{token[2]}_{token[3]}_neutral.json").write_text(json.dumps(PROFILE))
        if mutate:
            assert level is not None
            (root/"rife_vaiml.json").write_bytes(admission.vaiml_bytes(1 if level!=1 else 2))
        write(HEADER.pack(b"RFR1",OUTPUT_BYTES,*token[2:]))
        write(fields)
        assert exact(1)==b"A"


def supervisor(root,generation,deadline,fds,level=None):
    for entry in os.listdir("/proc/self/fd"):
        fd=int(entry)
        if fd<3 or fd in fds:continue
        try:os.fstat(fd)
        except OSError:continue
        raise AssertionError("Unexpected supervisor descriptor")
    for fd in (0,1,2):assert os.readlink(f"/proc/self/fd/{fd}")=="/dev/null"
    import supervisor_control as sc
    # The only model substitution is explicit neutral synthetic bytes.
    # Actual private SC/RS/RA/SA/controller and compiler/profile validators.
    with patch.object(sc.admission,"pinned_model",return_value=MODEL):
        sc.serve_inherited(root,Path("/neutral-model"),30,generation,deadline,*fds,level=level)


def optional_level(args):
    if args and args[0].startswith("--vaiml-level="):
        option=args.pop(0)
        if option not in ("--vaiml-level=1","--vaiml-level=2","--vaiml-level=3"):
            raise ValueError("Neutral VAIML fixture option")
        return int(option[-1])
    return None


if __name__=="__main__":
    role,root=sys.argv[1:3]
    if role=="native":
        args=sys.argv[3:]
        level=optional_level(args)
        assert args in ([],["--mutate-config-before-response"])
        native(Path(root),level,bool(args))
    elif role=="supervisor":
        generation,deadline=map(int,sys.argv[3:5])
        args=sys.argv[5:];level=optional_level(args)
        supervisor(Path(root),generation,deadline,list(map(int,args)),level)
    else:raise ValueError("Neutral wire role")
