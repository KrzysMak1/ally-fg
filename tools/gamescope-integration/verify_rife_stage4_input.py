"""Neutral byte parity against the genuine Python RIFE preprocessing/SC01 parser.
Run explicitly with project's NumPy/ORT dependencies. No Session or model Run.
"""
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"npu-model-port"))
import midpoint
import supervisor_control as sc
import native_rife_stream as native


def pixels(seed):
    i=np.arange(384*256,dtype=np.uint32)
    bgra=np.stack(((3*i+seed*11+19)%256,(7*i+seed*13+2)%256,
                   (11*i+seed*17+201)%256,(i+seed)%256),axis=-1).astype(np.uint8)
    return bgra[:,[2,1,0,3]].tobytes()  # actual midpoint Python AF01 takes RGBA


def main():
    with tempfile.TemporaryDirectory() as work:
        exe=Path(work)/"fixture"
        packet=Path(work)/"sc01.bin"
        subprocess.run(["g++","-std=c++23","-pthread","-fno-exceptions","-ffast-math",
                        "-Wall","-Wextra","-Werror","-pedantic",str(HERE/"test_rife_stage4_adapter.cpp"),
                        "-o",str(exe)],check=True)
        subprocess.run([str(exe),str(packet)],check=True,timeout=10)
        raw=packet.read_bytes()
        assert len(raw)==sc.REQUEST.size+native.INPUT_BYTES
        op,key=sc._parse(raw[:sc.REQUEST.size],7,None)
        assert op==sc.PAIR and (key.pair,key.first,key.second,key.width,key.height)==(1,10,11,1280,720)
        assert key.a_pts<key.midpoint<key.b_pts<key.deadline and key.deadline>time.monotonic_ns()
        assert raw[:sc.REQUEST.size]==sc._header(b"SC01",sc.PAIR,native.INPUT_BYTES,key)
        # Compare *already reduced* pixels at native ingress size. Four-tap
        # Stage4 resize is not the align_corners resize for other extents.
        stream=io.BytesIO(b"".join(midpoint.HEADER.pack(b"AF01RGBA",384,256,384*4,384*256*4,pts)+pixels(seed)
                                  for pts,seed in ((key.a_pts,1),(key.b_pts,2))))
        arrays,geometry=midpoint.prepare(stream)
        assert geometry==(384,256,key.a_pts,key.b_pts)
        expected=native.input_bytes(arrays["a"],arrays["b"])
        payload=raw[sc.REQUEST.size:]
        assert payload==expected, np.max(np.abs(np.frombuffer(payload,"<f4")-np.frombuffer(expected,"<f4")))
        a,b=sc._arrays(payload)
        assert np.array_equal(a,arrays["a"]) and np.array_equal(b,arrays["b"])
        print("PASS strict C++ ownership fixture, actual SC01 parser, exact Python NCHW parity for 589824 float32 values")

if __name__=="__main__":
    main()
