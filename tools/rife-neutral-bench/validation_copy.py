"""Paired microbenchmark of eliminated discarded input serialization, no model."""
import statistics
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"npu-model-port"))
import native_rife_stream as native
import supervisor_control as sc
import numpy as np

payload=bytes(2*sc.FRAME_BYTES)
def old():
    values=np.frombuffer(payload,dtype="<f4")
    a=values[:sc.FRAME_BYTES//4].reshape(1,3,native.H,native.W)
    b=values[sc.FRAME_BYTES//4:].reshape(1,3,native.H,native.W)
    native.input_bytes(a,b)
    return a,b

def new():
    return sc._arrays(payload)

stats={"old":[],"new":[]}
for _ in range(5):old();new()
for i in range(64):
    functions=(("old",old),("new",new))
    if i%2:functions=functions[::-1]
    for name,fn in functions:
        start=time.monotonic_ns()
        a,b=fn()
        stats[name].append((time.monotonic_ns()-start)/1e6)
        assert not a.flags.writeable and not b.flags.writeable
for name,values in stats.items():
    values.sort()
    print(name,len(values),f"min={values[0]:.3f} median={statistics.median(values):.3f} p95={values[(len(values)*95+99)//100-1]:.3f} ms")
