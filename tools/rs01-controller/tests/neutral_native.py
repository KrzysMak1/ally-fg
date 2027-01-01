"""Private neutral RFS1/RFR1 wire peer, never model/vendor execution."""
import os
import signal
import struct
import sys
import time

for name in os.listdir("/proc/self/fd"):
    fd=int(name)
    if fd<3:
        continue
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError("unexpected inherited fd")
mode=sys.argv[1] if len(sys.argv)>1 else "normal"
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
        if mode=="terminal_fail":
            sys.exit(19)
        break
    token=HEADER.unpack(first+exact(HEADER.size-1))
    assert token[0]==b"RFS1" and token[1]==INPUT_BYTES
    assert exact(INPUT_BYTES)==bytes(INPUT_BYTES)
    if mode in ("stall","stall_descendant"):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        if mode=="stall_descendant":
            child=os.fork()
            if child:
                os._exit(0)
        if len(sys.argv)>2:
            fd=os.open(sys.argv[2],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.write(fd,f"{os.getpid()} {os.getpgrp()}\n".encode())
            os.close(fd)
        time.sleep(20)
        raise TimeoutError("neutral fixture should be retired")
    write(HEADER.pack(b"RFR1",OUTPUT_BYTES,*token[2:]))
    write(fields)
    assert exact(1)==b"A"
