"""Private neutral RFS1/RFR1 wire peer, never model/vendor execution."""
import os
import struct
import sys
import time

HEADER=struct.Struct("<4sIQQQQQ")
INPUT_BYTES=6*256*384*4
OUTPUT_BYTES=5*256*384*4
MODEL=b"neutral-test-only"

def exact(n):
    data=bytearray()
    while len(data)<n:
        part=os.read(0,min(n-len(data),65536))
        if not part: raise EOFError("native fixture EOF")
        data.extend(part)
    return bytes(data)

def write(data):
    view=memoryview(data)
    while view:
        count=os.write(1,view[:65536])
        if count<=0: raise OSError("no progress")
        view=view[count:]

write(b"READY\n")
assert struct.unpack("<Q",exact(8))[0]==len(MODEL)
assert exact(len(MODEL))==MODEL
write(b"ADMITTED\n")
assert exact(3)==b"GO\n"
fields=b"".join(struct.pack("<f",x)*(256*384) for x in (1.,-2.,3.,-4.,.25))
while True:
    first=os.read(0,1)
    if not first:
        write(b"DONE\n")
        break
    token=HEADER.unpack(first+exact(HEADER.size-1))
    assert token[0]==b"RFS1" and token[1]==INPUT_BYTES
    assert exact(INPUT_BYTES)==bytes(INPUT_BYTES)
    write(HEADER.pack(b"RFR1",OUTPUT_BYTES,*token[2:]))
    write(fields)
    assert exact(1)==b"A"
