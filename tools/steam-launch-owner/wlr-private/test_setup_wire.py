"""Private neutral synthetic X11 Setup protocol only; no real display."""
import ctypes
import array
import fcntl
import hmac
import os
import socket
import struct
import threading
import time
import unittest
import tempfile
from pathlib import Path
from contextlib import ExitStack

from setup_wire import SyntheticChallenge, SetupOutcome, Credential, MAX_BODY, F_GET_SEALS, REQUIRED_SEALS


def prefix(order, status, reason, body, major=11, minor=0):
    return struct.pack(order+"BBHHH", status, reason, major, minor, len(body)//4)+body


def failed(order):
    return prefix(order,0,3,b"no!\0")


def success(order):
    # Independently constructed X11 SetupSuccess: 32-byte fixed information,
    # one format, one root with one depth and one visual, padded vendor.
    fixed=struct.pack(order+"IIIIHH8B4x",1,0x100000,0xfffff,0,3,4096,1,1,0,0,32,32,8,255)
    pix=struct.pack("BBB5x",24,32,32)
    screen=struct.pack(order+"IIIIIHHHHHHIBBBB",1,2,0xffffff,0,0,320,240,100,75,1,1,3,0,0,24,1)
    depth=struct.pack(order+"BBH4x",24,0,1)
    visual=struct.pack(order+"IBBHIII4x",3,4,8,256,0xff0000,0xff00,0xff)
    assert len(fixed)==32 and len(screen)==40 and len(depth)==8 and len(visual)==24
    return prefix(order,1,0,fixed+b"abc\0"+pix+screen+depth+visual)


class SetupWire(unittest.TestCase):
    def peer(self, challenge, kind, order, response=None, fragment=False, stall=False):
        a,b=socket.socketpair()
        flags=(a.getblocking(),a.get_inheritable(),a.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED))
        errors=[]
        def run():
            try:
                b.settimeout(1)
                def exact(n):
                    out=bytearray()
                    while len(out)<n:
                        part=b.recv(n-len(out))
                        if not part:raise RuntimeError("neutral request ended")
                        out.extend(part)
                    return bytes(out)
                req=exact(12)
                endian="<" if req[0]==ord("l") else ">"
                self.assertEqual(endian,order)
                _,pad,major,minor,n,d,unused=struct.unpack(order+"BBHHHHH",req)
                self.assertEqual((pad,major,minor,unused),(0,11,0,0))
                name=exact((n+3)&~3);value=exact((d+3)&~3)
                # Compare generated test values as booleans; never log raw
                # synthetic cookie or any reply payload on assertion.
                if kind==Credential.NONE:
                    self.assertTrue(n==d==0)
                else:
                    self.assertTrue(n==18 and d==16 and name==b"MIT-MAGIC-COOKIE-1\0\0")
                    self.assertEqual(hmac.compare_digest(value,challenge._synthetic_cookie),
                                     kind==Credential.CORRECT)
                if stall:
                    time.sleep(.15);return
                reply=(success(order) if kind==Credential.CORRECT else failed(order)) if response is None else response
                if fragment:
                    for i in range(0,len(reply),3):b.sendall(reply[i:i+3])
                else:b.sendall(reply)
            except BaseException as exc:
                errors.append(type(exc).__name__)
            finally:b.close()
        thread=threading.Thread(target=run)
        thread.start()
        with a:
            result=challenge.exchange_neutral(a,kind,order,timeout_ms=40 if stall else 1000)
            self.assertEqual((a.getblocking(),a.get_inheritable(),a.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)),flags)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        return result

    def test_exact_correct_wrong_missing_both_endians(self):
        challenge=SyntheticChallenge()
        for order in ("<",">"):
            for kind in Credential:
                with self.subTest(order=order,kind=kind):
                    self.assertEqual(self.peer(challenge,kind,order,fragment=True),
                                     SetupOutcome.SUCCESS if kind==Credential.CORRECT else SetupOutcome.FAILED)

    def test_wrong_credential_success_is_not_rewritten_as_failure(self):
        challenge=SyntheticChallenge()
        self.assertEqual(self.peer(challenge,Credential.WRONG,"<",success("<")),SetupOutcome.SUCCESS)
        self.assertEqual(self.peer(challenge,Credential.NONE,"<",success("<")),SetupOutcome.SUCCESS)

    def test_partial_eof_invalid_version_and_authenticate_hold(self):
        challenge=SyntheticChallenge()
        for reply in (b"",b"\x01",success("<")[:-1],prefix("<",0,3,b"no!\0",major=12),
                      prefix("<",2,0,b"wait"),prefix("<",7,0,b""),
                      prefix("<",0,8,b"no!\0")):
            with self.subTest(size=len(reply)):
                self.assertEqual(self.peer(challenge,Credential.CORRECT,"<",reply),SetupOutcome.HOLD)

    def test_success_structure_and_declared_lengths_fail_closed(self):
        challenge=SyntheticChallenge()
        good=success("<")
        for reply in (prefix("<",1,0,b"\0"*32),
                      prefix("<",1,0,good[8:]+b"\0"*4),
                      good[:8+20]+b"\0"+good[8+21:], # zero roots
                      good[:8+32+4+8+39]+b"\xff"+good[8+32+4+8+40:], # impossible depth count
                      struct.pack("<BBHHH",1,0,11,0,MAX_BODY//4)+b"\0"*32):
            with self.subTest(size=len(reply)):
                self.assertEqual(self.peer(challenge,Credential.CORRECT,"<",reply),SetupOutcome.HOLD)

    def test_timeout_not_denial(self):
        before=time.monotonic()
        self.assertEqual(self.peer(SyntheticChallenge(),Credential.NONE,"<",stall=True),SetupOutcome.HOLD)
        self.assertLess(time.monotonic()-before,1.0)

    def test_synthetic_authority_fd_matches_request_and_is_sealed_read_only(self):
        challenge=SyntheticChallenge()
        fd=challenge.sealed_authority(42)
        try:
            st=os.fstat(fd)
            self.assertEqual(st.st_nlink,0)
            self.assertEqual(st.st_mode&0o7777,0o600)
            self.assertFalse(os.get_inheritable(fd))
            self.assertEqual(fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE,os.O_RDONLY)
            self.assertEqual(fcntl.fcntl(fd,F_GET_SEALS)&REQUIRED_SEALS,REQUIRED_SEALS)
            # Exact header expected by the pinned C auth_shape function.
            fields=(os.fsencode(socket.gethostname()),b"42",b"MIT-MAGIC-COOKIE-1")
            header=struct.pack(">H",256)+b"".join(struct.pack(">H",len(f))+f for f in fields)+struct.pack(">H",16)
            self.assertTrue(os.pread(fd,len(header),0)==header)
            self.assertEqual(st.st_size,len(header)+16)
            # Only our freshly generated synthetic bytes, no user auth data.
            tail=os.pread(fd,16,st.st_size-16)
            self.assertTrue(hmac.compare_digest(tail,challenge._synthetic_cookie))
            with self.assertRaises(OSError):os.write(fd,b"x")
            reopened=os.open(f"/proc/self/fd/{fd}",os.O_RDWR|os.O_CLOEXEC)
            try:
                with self.assertRaises(OSError):os.write(reopened,b"x")
                with self.assertRaises(OSError):os.ftruncate(reopened,0)
            finally:os.close(reopened)
        finally:os.close(fd)
        for display in (0,-1,65536,True,"42"):
            with self.assertRaises(ValueError):challenge.sealed_authority(display)

    @unittest.skipUnless(os.getenv("WLR_SOURCE_DIR"), "exact pinned wlroots source required for C framing cross-check")
    def test_exact_pinned_c_formatter_accepts_only_matching_generated_auth(self):
        # Actual C plan parser, not a reconstruction; its public constructor
        # must still reject the unnamed dummy listener. No Xserver process.
        from test_plan import build
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            lib=build(Path(tmp))
            listen,peer=socket.socketpair()
            wl,wl_peer=socket.socketpair()
            wm,wm_peer=socket.socketpair()
            for sock in (listen,peer,wl,wl_peer,wm,wm_peer):
                stack.callback(sock.close)
            listen.setblocking(False)
            rd,wr=os.pipe2(os.O_CLOEXEC)
            directory=os.open(tmp,os.O_DIRECTORY|os.O_CLOEXEC)
            node=os.memfd_create("neutral-node",os.MFD_CLOEXEC)
            auth=SyntheticChallenge().sealed_authority(42)
            for fd in (rd,wr,directory,node,auth):
                stack.callback(os.close,fd)
            fds=(ctypes.c_int*7)(listen.fileno(),auth,wl.fileno(),wm.fileno(),wr,directory,node)
            self.assertEqual(lib.inspect_plan(fds,42,10),1)
            self.assertEqual(lib.inspect_plan(fds,43,10),0)

    def test_fork_inherited_peer_response_cannot_masquerade_as_parent(self):
        # SO_PEERCRED is a creation-time snapshot on a socketpair. The child
        # actually inherits the other endpoint; its successful-looking bytes
        # must not be attributed to this parent process.
        challenge=SyntheticChallenge()
        a,b=socket.socketpair()
        pid=os.fork()
        if pid==0:
            try:
                a.close();b.settimeout(1)
                data=bytearray()
                while len(data)<48:
                    part=b.recv(48-len(data))
                    if not part:os._exit(2)
                    data.extend(part)
                b.sendall(success("<"))
                b.close()
                os._exit(0)
            except BaseException:
                os._exit(3)
        b.close()
        try:
            with a:
                result=challenge.exchange_neutral(a,Credential.CORRECT,"<",timeout_ms=500)
        finally:
            got,status=os.waitpid(pid,0)
        self.assertEqual((got,status),(pid,0))
        self.assertEqual(result,SetupOutcome.HOLD)

    def test_mixed_parent_header_and_inherited_child_body_refused(self):
        challenge=SyntheticChallenge()
        a,b=socket.socketpair();r,w=os.pipe2(os.O_CLOEXEC)
        b.settimeout(1)
        reply=success("<")
        pid=os.fork()
        if pid==0:
            try:
                a.close();os.close(w)
                if os.read(r,1)!=b"x":os._exit(2)
                b.sendall(reply[8:])
                os.close(r);b.close();os._exit(0)
            except BaseException:os._exit(3)
        os.close(r);errors=[]
        def header():
            try:
                data=bytearray()
                while len(data)<48:
                    part=b.recv(48-len(data))
                    if not part:raise RuntimeError("neutral request ended")
                    data.extend(part)
                b.sendall(reply[:8]);os.write(w,b"x")
            except BaseException as exc:errors.append(type(exc).__name__)
            finally:os.close(w);b.close()
        thread=threading.Thread(target=header);thread.start()
        try:
            with a:
                result=challenge.exchange_neutral(a,Credential.CORRECT,"<",timeout_ms=500)
        finally:
            thread.join(2)
            got,status=os.waitpid(pid,0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertEqual((got,status),(pid,0))
        self.assertEqual(result,SetupOutcome.HOLD)

    def test_unexpected_and_truncated_scm_rights_closed_and_refused(self):
        for count in (1,32):
            with self.subTest(count=count):
                challenge=SyntheticChallenge()
                a,b=socket.socketpair()
                fd=os.memfd_create("neutral-right",os.MFD_CLOEXEC)
                # Existing passcred enabled must remain enabled.
                a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
                before=set(os.listdir("/proc/self/fd"));errors=[]
                def reply():
                    try:
                        b.settimeout(1);data=bytearray()
                        while len(data)<48:
                            part=b.recv(48-len(data))
                            if not part:raise RuntimeError("neutral request ended")
                            data.extend(part)
                        b.sendmsg([success("<")],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[fd]*count))])
                    except BaseException as exc:errors.append(type(exc).__name__)
                thread=threading.Thread(target=reply);thread.start()
                try:
                    self.assertEqual(challenge.exchange_neutral(a,Credential.CORRECT,"<"),SetupOutcome.HOLD)
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
                    self.assertFalse(errors)
                    self.assertEqual(set(os.listdir("/proc/self/fd")),before)
                    self.assertEqual(a.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED),1)
                finally:a.close();b.close();os.close(fd)

    def test_wrong_argument_refused_before_any_send(self):
        challenge=SyntheticChallenge()
        a,b=socket.socketpair()
        with a,b:
            self.assertEqual(challenge.exchange_neutral(a,Credential.NONE,"?",timeout_ms=100),SetupOutcome.HOLD)
            self.assertEqual(challenge.exchange_neutral(a,Credential.NONE,"<",timeout_ms=0),SetupOutcome.HOLD)
            self.assertEqual(challenge.exchange_neutral(a,"none","<"),SetupOutcome.HOLD)
            b.setblocking(False)
            with self.assertRaises(BlockingIOError):b.recv(1)


if __name__=="__main__":
    unittest.main()
