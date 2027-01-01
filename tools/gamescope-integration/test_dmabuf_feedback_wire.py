"""Neutral private Wayland socket peer for the v4 diagnostic; no desktop."""
import argparse
import array
import json
import os
from pathlib import Path
import socket
import struct
import subprocess

HDR=struct.Struct("=II")
U32=struct.Struct("=I")


def pad(data):
    return data+b"\0"*((-len(data))%4)


def string(value):
    raw=value.encode("ascii")+b"\0"
    return U32.pack(len(raw))+pad(raw)


def wl_array(data):
    return U32.pack(len(data))+pad(data)


def message(obj,opcode,data=b""):
    if len(data)%4:
        raise ValueError("Wire alignment")
    return HDR.pack(obj,((len(data)+8)<<16)|opcode)+data


def exact(sock,n):
    out=bytearray()
    while len(out)<n:
        chunk=sock.recv(n-len(out))
        if not chunk:
            raise ValueError("Peer short read")
        out.extend(chunk)
    return bytes(out)


def receive(sock):
    ident,word=HDR.unpack(exact(sock,8))
    size=word>>16
    if not 8<=size<=4096 or size%4:
        raise ValueError("Invalid request")
    return ident,word&0xffff,exact(sock,size-8)


def send_fd(sock,wire,fd):
    sent=sock.sendmsg([wire],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[fd]))])
    if not sent:
        raise OSError("FD event failed")
    sock.sendall(wire[sent:])


def run_peer(binary,version=4,malformed=False):
    peer,child_socket=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
    peer.settimeout(3)
    child=subprocess.Popen([str(binary),"--collect-trusted-wayland-fd",str(child_socket.fileno())],
                           pass_fds=(child_socket.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    child_socket.close()
    try:
        display,opcode,payload=receive(peer)
        assert (display,opcode,len(payload))==(1,1,4) # get_registry
        registry=U32.unpack(payload)[0]
        display,opcode,payload=receive(peer)
        assert (display,opcode,len(payload))==(1,0,4) # sync
        callback=U32.unpack(payload)[0]
        peer.sendall(message(registry,0,U32.pack(77)+string("zwp_linux_dmabuf_v1")+U32.pack(version))
                     +message(callback,0,U32.pack(1))+message(1,1,U32.pack(callback)))
        if version>=4:
            obj,opcode,data=receive(peer)
            assert (obj,opcode)==(registry,0)
            name,size=struct.unpack_from("=II",data)
            assert name==77
            assert data[8:8+size]==b"zwp_linux_dmabuf_v1\0"
            actual_version,dmabuf=struct.unpack_from("=II",data,8+((size+3)&~3))
            assert actual_version==4
            obj,opcode,data=receive(peer)
            assert (obj,opcode,len(data))==(dmabuf,2,4) # get_default_feedback
            feedback=U32.unpack(data)[0]
            table=os.memfd_create("neutral-dmabuf-feedback",os.MFD_CLOEXEC)
            try:
                # Duplicate entry in table is legal; use index only once.
                fields=[(0x34325241,0),(0x34325241,0x0203040506070809),(0x34325241,0)]
                blob=b"".join(struct.pack("=I4xQ",a,b) for a,b in fields)
                assert os.write(table,blob)==len(blob)
                send_fd(peer,message(feedback,1,U32.pack(len(blob))),table)
            finally:
                os.close(table)
            main=struct.pack("=Q",os.makedev(511,123)) # deliberately not a DRM node
            other=struct.pack("=Q",os.makedev(511,124))
            peer.sendall(message(feedback,2,wl_array(main))
                         +message(feedback,4,wl_array(other))
                         +message(feedback,6,U32.pack(1))
                         +message(feedback,5,wl_array(struct.pack("=H",999 if malformed else 1)))
                         +message(feedback,3)
                         +message(feedback,4,wl_array(main))
                         +message(feedback,6,U32.pack(0))
                         +message(feedback,5,wl_array(struct.pack("=H",2)))
                         +message(feedback,3)+message(feedback,0))
        out,err=child.communicate(timeout=10)
        assert child.returncode==1,(child.returncode,out,err)
        if version<4 or malformed:
            assert not out and b"HOLD" in err,(out,err)
        else:
            report=json.loads(out)
            assert report["protocol_version"]==4 and report["feedback_collected"]
            assert not report["local_device_identity_resolved"]
            assert not report["peer_namespace_equivalence_verified"]
            assert not report["device_identity_verified"]
            assert not report["allocator_qualified"] and not report["import_verified"]
            assert report["main_device"]==dict(major=511,minor=123,resolved=False)
            first,second=report["tranches"]
            assert first["target"]["minor"]==124 and first["flags"]==1
            assert first["formats"]==[dict(fourcc="0x34325241",modifier="0x203040506070809")]
            assert second["target"]["minor"]==123 and second["flags"]==0
            assert second["formats"]==[dict(fourcc="0x34325241",modifier="0x0")]
    finally:
        peer.close()
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=3)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True,type=Path)
    args=parser.parse_args()
    if not args.binary.is_absolute():
        parser.error("trusted absolute collector binary required")
    run_peer(args.binary,version=5)  # client must cap actual bind at 4
    run_peer(args.binary,version=3)
    run_peer(args.binary,version=4,malformed=True)
    print("PASS: v4 feedback wire, SCM_RIGHTS table, v3 and malformed refusal; fake device not qualified")


if __name__=="__main__":
    main()
