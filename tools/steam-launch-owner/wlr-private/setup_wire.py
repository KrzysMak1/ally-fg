"""Inactive neutral X11 Setup codec. No DISPLAY, path connect or real credentials."""
import array
import enum
import fcntl
import os
import secrets
import select
import socket
import stat
import struct
import sys
import time

NAME=b"MIT-MAGIC-COOKIE-1"
MAX_BODY=65535*4  # protocol CARD16 length in 4-byte words
UCRED=struct.Struct("=iII")
# Bounded ancillary buffer. Linux closes excess SCM_RIGHTS on truncation;
# close every descriptor actually delivered and still reject that message.
ANCILLARY=socket.CMSG_SPACE(UCRED.size)+socket.CMSG_SPACE(16*array.array("i").itemsize)
# Linux UAPI linux/fcntl.h + asm-generic/fcntl.h; some Python builds
# omit these constants despite the running kernel supporting memfd seals.
F_ADD_SEALS=1033
F_GET_SEALS=1034
REQUIRED_SEALS=0x0001|0x0002|0x0004|0x0008 # SEAL, SHRINK, GROW, WRITE


class Credential(enum.Enum):
    CORRECT=1
    WRONG=2
    NONE=3


class SetupOutcome(enum.Enum):
    SUCCESS=1  # only syntactically complete SetupSuccess
    FAILED=2   # only syntactically complete SetupFailed
    HOLD=3     # all transport, malformed, unsupported/timeout cases


def _pad(n):
    return (n+3)&~3


def _wait(sock, mask, deadline):
    p=select.poll()
    p.register(sock,mask)
    while True:
        remaining=deadline-time.monotonic_ns()
        if remaining<=0:
            return False
        events=p.poll((remaining+999_999)//1_000_000)
        if time.monotonic_ns()>=deadline:
            return False
        if events:
            return bool(events[0][1]&(mask|select.POLLERR|select.POLLHUP))


def _send(sock, data, deadline):
    view=memoryview(data)
    while view:
        if not _wait(sock,select.POLLOUT,deadline):
            return False
        try:
            n=sock.send(view,socket.MSG_DONTWAIT|socket.MSG_NOSIGNAL)
        except BlockingIOError:
            continue
        if n<=0:
            return False
        view=view[n:]
    return time.monotonic_ns()<deadline


def _checked_credentials(ancillary, flags, expected):
    valid=not (flags&(socket.MSG_CTRUNC|socket.MSG_TRUNC))
    credentials=[]
    for level,kind,data in ancillary:
        if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
            valid=False
            fds=array.array("i")
            usable=len(data)-len(data)%fds.itemsize
            fds.frombytes(data[:usable])
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass # already terminal HOLD; never retry numeric close
        elif level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS and len(data)==UCRED.size:
            credentials.append(UCRED.unpack(data))
        else:
            valid=False
    return valid and credentials==[expected]


def _read(sock, size, deadline, expected):
    if not 0<=size<=MAX_BODY:
        return None
    data=bytearray(size)
    view=memoryview(data)
    while view:
        if not _wait(sock,select.POLLIN,deadline):
            return None
        try:
            n,ancillary,flags,_=sock.recvmsg_into([view],ANCILLARY,
                    socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
        except BlockingIOError:
            continue
        # Process ancillary data even for a short/zero receive, so no
        # unexpected transferred descriptor can escape a HOLD path.
        if not _checked_credentials(ancillary,flags,expected) or n<=0:
            return None
        view=view[n:]
    return bytes(data) if time.monotonic_ns()<deadline else None


def _success(body, order):
    """Bounded structural parse, not full X11 semantic/server validation."""
    fixed=struct.Struct(order+"IIIIHH8B4x")
    screen=struct.Struct(order+"IIIIIHHHHHHIBBBB")
    depth=struct.Struct(order+"BBH4x")
    visual=struct.Struct(order+"IBBHIII4x")
    if len(body)<fixed.size:
        return False
    (_,base,mask,_,vendor,maxreq,roots,formats,image_order,bit_order,
     scanunit,scanpad,min_key,max_key)=fixed.unpack_from(body)
    if (base&mask or not maxreq or not roots or not formats or
            image_order not in (0,1) or bit_order not in (0,1) or
            scanunit not in (8,16,32) or scanpad not in (8,16,32) or
            not 8<=min_key<=max_key):
        return False
    pos=fixed.size+_pad(vendor)
    if pos+8*formats>len(body):
        return False
    for _ in range(formats):
        dep,bpp,pad=body[pos:pos+3]
        if not 1<=dep<=32 or bpp not in (1,4,8,16,24,32) or pad not in (8,16,32):
            return False
        pos+=8
    for _ in range(roots):
        if pos+screen.size>len(body):
            return False
        (root,colormap,_,_,_,width,height,_,_,min_maps,max_maps,
         root_visual,backing,save_under,root_depth,depths)=screen.unpack_from(body,pos)
        pos+=screen.size
        if (not root or not colormap or not root_visual or not width or not height or
                min_maps>max_maps or backing>2 or save_under>1 or not 1<=root_depth<=32 or not depths):
            return False
        root_seen=False
        for _ in range(depths):
            if pos+depth.size>len(body):
                return False
            dep,_,count=depth.unpack_from(body,pos)
            pos+=depth.size
            if not 1<=dep<=32 or pos+visual.size*count>len(body):
                return False
            for _ in range(count):
                vid,cls,_,_,_,_,_=visual.unpack_from(body,pos)
                if not vid or cls>5:
                    return False
                root_seen|=dep==root_depth and vid==root_visual
                pos+=visual.size
        if not root_seen:
            return False
    return pos==len(body)


class SyntheticChallenge:
    """Fixture-generated credentials only. Never accepts user cookie bytes."""

    def __init__(self):
        self._synthetic_cookie=secrets.token_bytes(16)

    def sealed_authority(self, display):
        """Return owned read-only CLOEXEC anonymous synthetic Xauthority FD."""
        if sys.platform!="linux" or type(display) is not int or not 1<=display<=65535:
            raise ValueError("invalid synthetic display number")
        host=os.fsencode(socket.gethostname())
        if not host or len(host)>255 or b"\0" in host:
            raise ValueError("invalid local hostname framing")
        fields=(host,str(display).encode("ascii"),NAME)
        record=struct.pack(">H",256)+b"".join(struct.pack(">H",len(f))+f for f in fields)
        record+=struct.pack(">H",16)+self._synthetic_cookie
        rw=os.memfd_create("ally-neutral-auth",os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
        rd=-1
        try:
            os.fchmod(rw,0o600)
            view=memoryview(record)
            while view:
                n=os.write(rw,view)
                if n<=0:
                    raise OSError("synthetic authority write refused")
                view=view[n:]
            fcntl.fcntl(rw,F_ADD_SEALS,REQUIRED_SEALS)
            rd=os.open(f"/proc/self/fd/{rw}",os.O_RDONLY|os.O_CLOEXEC)
            a,b=os.fstat(rw),os.fstat(rd)
            if ((a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino) or not stat.S_ISREG(b.st_mode) or
                    stat.S_IMODE(b.st_mode)!=0o600 or b.st_nlink!=0 or b.st_uid!=os.geteuid() or
                    b.st_size!=len(record) or os.get_inheritable(rd) or
                    (fcntl.fcntl(rd,fcntl.F_GETFL)&os.O_ACCMODE)!=os.O_RDONLY or
                    (fcntl.fcntl(rd,F_GET_SEALS)&REQUIRED_SEALS)!=REQUIRED_SEALS):
                raise OSError("synthetic authority identity refused")
            # Dispose the writable descriptor before returning the read-only
            # one. Do not retry a close on a potentially recycled integer.
            held_rw,rw=rw,-1
            os.close(held_rw)
            out,rd=rd,-1
            return out
        finally:
            if rd>=0:
                os.close(rd)
            if rw>=0:
                os.close(rw)

    def _request(self,credential,order):
        if credential==Credential.NONE:
            name,value=b"",b""
        else:
            name=NAME
            value=self._synthetic_cookie if credential==Credential.CORRECT else bytes(
                [self._synthetic_cookie[0]^1])+self._synthetic_cookie[1:]
        head=struct.pack(order+"BBHHHHH",ord("l" if order=="<" else "B"),0,11,0,len(name),len(value),0)
        return head+name+b"\0"*(_pad(len(name))-len(name))+value+b"\0"*(_pad(len(value))-len(value))

    def _exchange_checked(self,sock,credential,order,timeout_ms,expected):
        deadline=time.monotonic_ns()+timeout_ms*1_000_000
        if not _send(sock,self._request(credential,order),deadline):
            return SetupOutcome.HOLD
        head=_read(sock,8,deadline,expected)
        if head is None:
            return SetupOutcome.HOLD
        status,reason,major,minor,words=struct.unpack(order+"BBHHH",head)
        if status not in (0,1) or (major,minor)!=(11,0):
            return SetupOutcome.HOLD # Authenticate is not a denied connection
        size=words*4
        if (status==0 and size!=_pad(reason)) or (status==1 and size<32):
            return SetupOutcome.HOLD
        body=_read(sock,size,deadline,expected)
        if body is None:
            return SetupOutcome.HOLD
        parsed=status==0 or _success(body,order)
        if not parsed or time.monotonic_ns()>=deadline:
            return SetupOutcome.HOLD
        return SetupOutcome.FAILED if status==0 else SetupOutcome.SUCCESS

    def exchange_neutral(self,sock,credential,order="<",timeout_ms=500):
        """One exchange on an existing unnamed neutral socketpair.

        SO_PEERCRED is a creation-time filter only. Temporarily enable
        SO_PASSCRED and check kernel credentials on *every* received chunk.
        No other ancillary data (including FD transfers) is permitted.
        This diagnoses response bytes, not exclusive peer/holder identity
        or authority. Restore the original socket option before returning.
        """
        if (sys.platform!="linux" or os.geteuid()==0 or os.getuid()!=os.geteuid() or os.getgid()!=os.getegid() or
                type(credential) is not Credential or order not in ("<",">") or
                type(timeout_ms) is not int or not 1<=timeout_ms<=1000 or
                type(sock) is not socket.socket):
            return SetupOutcome.HOLD
        expected=(os.getpid(),os.geteuid(),os.getegid())
        result=SetupOutcome.HOLD
        restore=False
        try:
            if (sock.family!=socket.AF_UNIX or sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)!=socket.SOCK_STREAM or
                    sock.getsockname()!="" or sock.getpeername()!="" or
                    UCRED.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,UCRED.size))!=expected):
                return SetupOutcome.HOLD
            previous=sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)
            if previous not in (0,1):
                return SetupOutcome.HOLD
            if previous==0:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
                restore=True
            # Already-connected unnamed socketpairs only. Never autobind.
            if sock.getsockname()=="" and sock.getpeername()=="" and sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)==1:
                result=self._exchange_checked(sock,credential,order,timeout_ms,expected)
        except (OSError,ValueError,struct.error):
            result=SetupOutcome.HOLD
        finally:
            if restore:
                try:
                    sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,0)
                    if sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)!=0:
                        result=SetupOutcome.HOLD
                except OSError:
                    result=SetupOutcome.HOLD
        return result
