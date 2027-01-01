"""Test-only neutral admission wire peers. No SDK/model execution."""
import json
import os
from pathlib import Path
import signal
import struct
import sys
import time

MODEL=b"neutral-admission-model"
REPORT={"deviceStat":[{"name":"all","nodeNum":1},{"name":"NPU","nodeNum":1}]}


def exact(n):
    data=bytearray()
    while len(data)<n:
        part=os.read(0,min(n-len(data),65536))
        if not part:raise EOFError("neutral native EOF")
        data.extend(part)
    return bytes(data)


def native(root,mode):
    # Native peer only owns standard private control ends and null stderr.
    for entry in os.listdir("/proc/self/fd"):
        fd=int(entry)
        if fd<3:continue
        try:os.fstat(fd)
        except OSError:continue
        raise AssertionError("unexpected inherited native fd")
    if mode=="descendant":
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        if os.fork():os._exit(0)
        marker=root/"neutral-armed"
        marker.write_text(str(os.getpid()))
        time.sleep(20)
        os._exit(91)
    os.write(1,b"READY\n")
    length=struct.unpack("<Q",exact(8))[0]
    assert length==len(MODEL) and exact(length)==MODEL
    report=REPORT
    if mode=="mixed":
        report={"deviceStat":[{"name":"all","nodeNum":1},{"name":"CPU","nodeNum":1},{"name":"NPU","nodeNum":0}]}
    (root/"vitisai_ep_report.json").write_text(json.dumps(report))
    os.write(1,b"ADMITTED\n")
    # This fixture never accepts GO or any frame/Run request.
    assert exact(5)==b"stop\n" and os.read(0,1)==b""
    if mode=="changed":
        (root/"vitisai_ep_report.json").write_text(json.dumps({"deviceStat":[{"name":"all","nodeNum":2},{"name":"NPU","nodeNum":2}]}))
    os.write(1,b"DONE\n")
    if mode=="native_fail":sys.exit(19)


def supervisor(root,mode,digest,bdf,deadline,deps,native_in,native_out,status_fd):
    from unittest.mock import patch
    from types import SimpleNamespace
    for entry in os.listdir("/proc/self/fd"):
        fd=int(entry)
        if fd<3 or fd in (native_in,native_out,status_fd):continue
        try:os.fstat(fd)
        except OSError:continue
        raise AssertionError("unexpected inherited supervisor fd")
    for fd in (0,1,2):assert os.readlink(f"/proc/self/fd/{fd}")=="/dev/null"
    if mode=="crash":
        until=time.monotonic()+3
        while not (root/"neutral-armed").is_file():
            if time.monotonic()>=until:raise TimeoutError("neutral descendant marker")
            time.sleep(.01)
        os._exit(17)
    for path in deps.split(os.pathsep):
        if path:sys.path.insert(0,path)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import private_native_admission as p
    class MockSnapshot:
        def env(self):return dict(os.environ)
    # Neutral CI dependency interpreters may be newer than the explicitly
    # required vendor CPython 3.12. Substitute only endpoint-local SDK
    # version metadata, preserve the real isolated flag and never mutate
    # the process-wide sys.version_info used by NumPy/ORT imports.
    # Actual private endpoint/control/report code runs, no SDK/session.
    neutral_sys=SimpleNamespace(flags=sys.flags,version_info=(3,12))
    with patch.object(p,"sys",neutral_sys), \
         patch.object(p,"_revalidate_digest",return_value=MockSnapshot()), \
         patch.object(p,"_revalidate"),patch.object(p,"_verify_current_python"), \
         patch.object(p.admission,"pinned_model",return_value=MODEL):
        if mode=="status_mismatch":
            summary=p._summary
            with patch.object(p,"_summary",side_effect=lambda *args:dict(summary(*args),snapshot_sha256="b"*64)):
                p._endpoint(Path("/neutral-manifest"),Path("/nonexistent-neutral-model"),root,
                            bdf,digest,30,deadline,native_in,native_out,status_fd)
        else:
            p._endpoint(Path("/neutral-manifest"),Path("/nonexistent-neutral-model"),root,
                        bdf,digest,30,deadline,native_in,native_out,status_fd)
    if mode=="supervisor_fail":sys.exit(17)


if __name__=="__main__":
    role,root,mode=sys.argv[1:4]
    if role=="native":native(Path(root),mode)
    elif role=="supervisor":
        digest,bdf,deadline,deps,*fds=sys.argv[4:]
        supervisor(Path(root),mode,digest,bdf,int(deadline),deps,*map(int,fds))
    else:raise ValueError("neutral fixture role")
