"""Actual private SC01/RS01/RA01 Python seam; synthetic evidence test only."""
import os
import hashlib
from pathlib import Path
import sys
import time
from unittest.mock import patch

mode=sys.argv[1]
if len(sys.argv)>2 and sys.argv[2]=="--dual-owner":
    if len(sys.argv)>3 and sys.argv[3]:
        for path in sys.argv[3].split(os.pathsep):
            if path:
                sys.path.insert(0,path)
    generation=int(os.environ["ALLY_DIAG_GENERATION"])
    deadline=int(os.environ["ALLY_DIAG_ADMISSION_DEADLINE"])
    fds=[int(os.environ[name]) for name in (
        "ALLY_DIAG_NATIVE_IN_FD","ALLY_DIAG_NATIVE_OUT_FD",
        "ALLY_DIAG_REQUEST_FD","ALLY_DIAG_CANCEL_FD","ALLY_DIAG_STATUS_FD",
        "ALLY_DIAG_RESULT_FD","ALLY_DIAG_RECEIPT_FD")]
else:
    deadline,generation,*fds=map(int,sys.argv[2:-1] if mode=="independent_report" else sys.argv[2:])
assert len(fds)==7
# Confirm exact inherited private fd set after exec before imports.
for name in os.listdir("/proc/self/fd"):
    fd=int(name)
    if fd<3 or fd in fds:
        continue
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError("unexpected inherited fd")
for fd in (0,1,2):
    assert os.readlink(f"/proc/self/fd/{fd}")=="/dev/null"
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"npu-model-port"))
import supervisor_control as sc
import rife_verified_stream as r

# Initialize the neutral fixture dependency before advertising ADMITTED.
# The first real protocol PAIR still validates all bytes and uses its
# original deadline; do not charge lazy NumPy import to the fixture run.
import numpy
report={"report_sha256":"a"*64,"counts":{"all":1,"NPU":1}}
if mode=="independent_report":
    # Neutral fixture only: create a fresh independent local report record,
    # not a model or vendor compiler execution. Controller reads the file,
    # never the wire hash as its expected report.
    raw=b'{"deviceStat":[{"name":"all","nodeNum":1},{"name":"NPU","nodeNum":1}]}\n'
    fd=os.open(sys.argv[-1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC,0o600)
    with os.fdopen(fd,"wb") as out:out.write(raw)
    report["report_sha256"]=hashlib.sha256(raw).hexdigest()
profile={"name":"rife_1_1_mock.json","sha256":"b"*64}
actual_status=sc._status
def status(fd,header,rep,prof,field,deadline,cancel):
    op=int.from_bytes(header[6:8],"little")
    if mode=="status_mismatch" and op==sc.PUBLISHED:
        prof=bytes([0xcc])*32
    if mode=="status_truncate" and op==sc.PUBLISHED:
        os.write(fd,header)
        return
    actual_status(fd,header,rep,prof,field,deadline,cancel)
    if mode=="status_trailing" and op==sc.DONE:
        os.write(fd,b"x")

# Deliberate test-only violation: complete RS01 and authentic-looking
# PUBLISHED status but no RA01. Controller must not authorize it.
def no_receipt(gate,key,_header,_profile):
    with gate.lock:
        gate.last_pair=key.pair
        gate.last_second=key.second
        gate.last_b_pts=key.b_pts
        gate.geometry=(key.width,key.height)
        gate.count+=1
        gate.active=None

actual_read=sc._read
def slow_read(fd,size,deadline,cancel):
    if mode=="delay_request" and size==sc.REQUEST.size:
        time.sleep(.5)
    return actual_read(fd,size,deadline,cancel)

with patch.object(sc.admission,"pinned_model",return_value=b"neutral-test-only"), \
     patch.object(sc.admission,"report_summary",return_value=report), \
     patch.object(sc.native,"profile_record",return_value=profile), \
     patch.object(sc,"_status",status), \
     patch.object(sc,"_read",slow_read):
    if mode=="no_receipt":
        with patch.object(r.PrivateResultStream,"_commit_receipt",no_receipt):
            sc.serve_inherited(Path("/neutral-cache"),Path("neutral-model"),30,generation,deadline,*fds)
    elif mode=="crash_before_receipt":
        with patch.object(r.PrivateResultStream,"_commit_receipt",lambda *_:os._exit(17)):
            sc.serve_inherited(Path("/neutral-cache"),Path("neutral-model"),30,generation,deadline,*fds)
    else:
        sc.serve_inherited(Path("/neutral-cache"),Path("neutral-model"),30,generation,deadline,*fds)
        if mode=="terminal_fail":
            os._exit(17)
