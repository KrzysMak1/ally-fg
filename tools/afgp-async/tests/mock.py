"""Test-only protocol peer, no inference."""
import sys,struct,time
h=struct.Struct("<4sHHIQQQ")
mode=sys.argv[1]
anchor=None
while True:
    raw=sys.stdin.buffer.read(36)
    if not raw: break
    magic,v,k,n,g,i,z=h.unpack(raw)
    assert (magic,v,k,n,z)==(b"AFGP",1,1,393216,0)
    assert len(sys.stdin.buffer.read(n))==n
    if mode=="stall": time.sleep(10)
    if mode=="slow" or (mode=="fatal" and i==2): time.sleep(.12)
    if mode=="fatal" and i==2:
        sys.stdout.buffer.write(h.pack(b"AFGP",1,7,0,0,0,0));sys.stdout.buffer.flush();sys.exit(1)
    if anchor is None or anchor[0]!=g:
        k,a,data=2,i,b""
        anchor=(g,i)
    elif i==2:
        k,a,data=3,anchor[1],b""
    else:
        k,a,data=6,anchor[1],bytes(589824)
        anchor=(g,i)
    sys.stdout.buffer.write(h.pack(b"AFGP",1,k,len(data),g,a,i)+data)
    sys.stdout.buffer.flush()
