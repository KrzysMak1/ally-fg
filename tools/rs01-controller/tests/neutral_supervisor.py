"""Actual private SC01/RS01/RA01 Python seam; synthetic evidence test only."""
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"npu-model-port"))
import supervisor_control as sc
import rife_verified_stream as r

mode=sys.argv[1]
deadline,generation,*fds=map(int,sys.argv[2:])
assert len(fds)==7
report={"report_sha256":"a"*64,"counts":{"all":1,"NPU":1}}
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
    else:
        sc.serve_inherited(Path("/neutral-cache"),Path("neutral-model"),30,generation,deadline,*fds)
