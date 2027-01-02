"""Private AXO1 receiver diagnostic. No title/capture permission or reply."""
from dataclasses import dataclass
import os
import socket
import stat
import struct
import time

import original_client_lineage as lineage
from launch_owner import (Candidate,LaunchOwner,CRED,INT,MAX_U64,bounded_read,metadata)

WIRE=struct.Struct('<4sHHQ')
MAGIC=b'AXO1'
VERSION=1
SO_PASSPIDFD=getattr(socket,'SO_PASSPIDFD',76)  # Linux asm-generic/socket.h
SCM_PIDFD=getattr(socket,'SCM_PIDFD',4)
# Linux SCM_MAX_FD=253. Unexpected SCM_PIDFD is never accepted, but if
# delivered (e.g. unexpected kernel option state) it too owns an FD.
ANC_BYTES=socket.CMSG_SPACE(253*INT.size)+socket.CMSG_SPACE(CRED.size)+socket.CMSG_SPACE(INT.size)
ALLOWED_FLAGS=getattr(socket,'MSG_EOR',0)|socket.MSG_CMSG_CLOEXEC


@dataclass(frozen=True)
class Observation:
    status: str
    reason: str
    sequence: int | None=None
    depth: int | None=None
    terminal: bool=False
    source_authority: bool=False
    current_socket_holder_verified: bool=False
    exclusive_title_verified: bool=False


def gid_snapshot(pid,gid):
    found=[]
    for line in bounded_read(f'/proc/{pid}/status',65536).splitlines():
        key,sep,value=line.partition(b':')
        if sep and key==b'Gid':
            found.append(tuple(int(v) for v in value.split()))
    if found!=[(gid,)*4]:
        raise lineage.Hold('sender_credentials_mismatch')


def channel_snapshot(channel,uid):
    # The channel's socketpair creator credentials are not sender credentials.
    # PASSCRED must have been enabled by its owner before any packet was sent.
    stamp=lineage.socket_state(channel,socket.SOCK_SEQPACKET,uid)
    if (channel.getsockname() not in ('',b'') or channel.getpeername() not in ('',b'') or
            os.get_inheritable(channel.fileno()) or
            channel.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)!=1 or
            channel.getsockopt(socket.SOL_SOCKET,SO_PASSPIDFD)!=0):
        raise lineage.Hold('invalid_private_channel')
    return stamp


def ancillary(anc):
    # Walk the *entire* ancillary list before deciding validity, even after
    # a duplicate/unknown/truncated record. Collect all complete installed
    # FD numbers for single-close cleanup; the kernel closes undelivered
    # descriptors if cmsg truncation occurs.
    acquired=set();rights=[];credentials=[];valid=True;rights_messages=0
    for level,kind,raw in anc:
        if level==socket.SOL_SOCKET and kind in (socket.SCM_RIGHTS,SCM_PIDFD):
            size=len(raw)//INT.size*INT.size
            fds=struct.unpack(f'={size//INT.size}i',raw[:size])
            if size!=len(raw) or not fds:
                valid=False
            for fd in fds:
                if fd<0 or fd in acquired:
                    valid=False
                else:
                    acquired.add(fd)
            if kind==socket.SCM_RIGHTS:
                rights.extend(fds);rights_messages+=1
            else:
                valid=False
        elif level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS:
            if len(raw)==CRED.size:
                credentials.append(CRED.unpack(raw))
            else:
                valid=False
        else:
            valid=False
    return acquired,rights,credentials,valid and rights_messages==1 and len(rights)==1 and len(credentials)==1


def close_acquired(acquired):
    ok=True
    for fd in acquired:
        try:os.close(fd)
        except OSError:ok=False  # no retry/reuse of an uncertain descriptor
    return ok


class ObservationReceiver:
    """Immutable candidate, trusted sender and caller-owned borrowed channel.

    Call only on the exact original LaunchOwner thread. The caller retains
    channel/sender pidfd ownership and must close the channel on terminal
    HOLD to discard queued kernel rights that were never received here.
    """
    def __init__(self,owner,candidate,channel,sender_pidfd,sender_birth):
        if (type(owner) is not LaunchOwner or not owner.owns_current_thread() or
                type(candidate) is not Candidate or type(sender_pidfd) is not int or sender_pidfd<3 or
                type(sender_birth) is not tuple or len(sender_birth)!=2 or
                any(type(x) is not int or not 0<x<=MAX_U64 for x in sender_birth) or sender_birth[0]>0x7fffffff):
            raise ValueError('exact owner and retained sender required')
        self.owner=owner;self._owner=owner._owner;self.candidate=candidate;self.channel=channel
        self.sender_pidfd=sender_pidfd;self.sender_birth=sender_birth
        self.uid=os.getuid();self.gid=os.getgid();self.me=os.getpid()
        if (self.uid==0 or os.geteuid()!=self.uid or os.getegid()!=self.gid or
                sender_birth[0]==self.me or metadata('/proc/self/status').get(b'Pid')!=(self.me,)):
            raise ValueError('normal distinct trusted sender required')
        self.namespaces=lineage.namespace_identity(self.me)
        self.anchor=lineage.anchor(owner,candidate)
        self.channel_stamp=channel_snapshot(channel,self.uid)
        self.sender_stamp=self.snapshot_sender()
        self.sender_fd_identity=lineage.fd_identity(sender_pidfd)
        self.check_current()
        self.next_sequence=1;self.terminal_reason=None

    def owns_current_thread(self):
        return self.owner._owner is self._owner and self._owner.current()

    def snapshot_sender(self):
        if not self.owns_current_thread():
            raise lineage.Hold('wrong_owner')
        pid,start=self.sender_birth
        gid_snapshot(pid,self.gid)
        stamp=lineage.process_snapshot(self.sender_pidfd,pid,self.uid,self.namespaces)
        gid_snapshot(pid,self.gid)
        if stamp.start_ticks!=start:
            raise lineage.Hold('sender_identity_changed')
        return stamp

    def check_current(self):
        if not self.owns_current_thread():
            raise lineage.Hold('wrong_owner')
        lease,birth,retained=lineage.anchor(self.owner,self.candidate)
        if lease is not self.anchor[0] or birth!=self.anchor[1] or retained!=self.anchor[2]:
            raise lineage.Hold('stale_launch')
        if (lineage.namespace_identity(self.me)!=self.namespaces or os.getuid()!=self.uid or
                os.geteuid()!=self.uid or os.getgid()!=self.gid or os.getegid()!=self.gid):
            raise lineage.Hold('sender_identity_changed')
        if self.snapshot_sender()!=self.sender_stamp or lineage.fd_identity(self.sender_pidfd)!=self.sender_fd_identity:
            raise lineage.Hold('sender_identity_changed')
        if channel_snapshot(self.channel,self.uid)!=self.channel_stamp:
            raise lineage.Hold('invalid_private_channel')
        # Fail closed on ambiguous stat aliases across distinct retained tasks.
        held={}
        lineage.retain_observation(held,lease[2],birth[0],retained[1])
        lineage.retain_observation(held,lease[3],retained[0],retained[2])
        lineage.retain_observation(held,self.sender_pidfd,self.sender_birth[0],self.sender_fd_identity)

    def _terminal(self,reason):
        if not self.owns_current_thread():
            return Observation('hold','wrong_owner')
        self.terminal_reason=reason
        return Observation('hold',reason,terminal=True)

    def receive(self):
        # Wrong-thread calls never mutate receiver state or consume a packet.
        if not self.owns_current_thread():
            return Observation('hold','wrong_owner')
        if self.terminal_reason is not None:
            return Observation('hold',self.terminal_reason,terminal=True)
        deadline=time.monotonic_ns()+lineage.MAX_NS
        try:
            self.check_current()
            try:
                raw,anc,flags,_=self.channel.recvmsg(WIRE.size,ANC_BYTES,socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
            except BlockingIOError:
                return Observation('no_observation','would_block')
        except lineage.Hold as exc:
            return self._terminal(exc.args[0])
        except (OSError,ValueError,TypeError,RuntimeError,struct.error):
            return self._terminal('observation_unavailable')
        acquired,rights,credentials,valid=ancillary(anc)
        failure=None;result=None;seq=None
        try:
            if (not valid or len(raw)!=WIRE.size or flags&~ALLOWED_FLAGS or
                    not all(not os.get_inheritable(fd) for fd in acquired)):
                raise lineage.Hold('malformed_observation')
            magic,version,reserved,seq=WIRE.unpack(raw)
            if (magic,version,reserved)!=(MAGIC,VERSION,0) or not seq:
                raise lineage.Hold('malformed_observation')
            if seq!=self.next_sequence:
                raise lineage.Hold('sequence_mismatch')
            if credentials!=[(self.sender_birth[0],self.uid,self.gid)]:
                raise lineage.Hold('sender_credentials_mismatch')
            self.check_current()
            # This exact received FD is owned by this invocation alone;
            # wrap without duplicating and detach before single-close cleanup.
            fd=rights[0]
            if not stat.S_ISSOCK(os.fstat(fd).st_mode):
                raise lineage.Hold('invalid_accepted_socket')
            try:accepted=socket.socket(fileno=fd)
            except OSError:raise lineage.Hold('invalid_accepted_socket') from None
            try:
                try:lineage.socket_state(accepted,socket.SOCK_STREAM,self.uid)
                except (lineage.Hold,OSError,ValueError):raise lineage.Hold('invalid_accepted_socket') from None
                lineage.elapsed(deadline)
                result=lineage.corroborate(self.owner,self.candidate,accepted)
                if (type(result) is not lineage.Result or result.status not in ('hold','corroborated_live_parent_chain') or
                        result.source_authority or result.current_socket_holder_verified or result.exclusive_title_verified or
                        (result.status=='hold' and result.depth is not None) or
                        (result.status=='corroborated_live_parent_chain' and
                         (type(result.depth) is not int or not 0<=result.depth<=lineage.MAX_DEPTH))):
                    raise lineage.Hold('invalid_lineage_result')
            finally:
                accepted.detach()
        except lineage.Hold as exc:
            failure=exc.args[0]
        except (OSError,ValueError,TypeError,RuntimeError,struct.error):
            failure='observation_unavailable'
        finally:
            if not close_acquired(acquired):failure='descriptor_cleanup_uncertain'
        if failure is not None:
            return self._terminal(failure)
        try:
            self.check_current();lineage.elapsed(deadline)
        except lineage.Hold as exc:
            return self._terminal(exc.args[0])
        except (OSError,ValueError,TypeError,RuntimeError,struct.error):
            return self._terminal('observation_unavailable')
        # Consume exactly one valid sequence even when lineage remains HOLD.
        # Nothing is written to the observation channel, including on success.
        self.next_sequence+=1
        if seq==MAX_U64:self.terminal_reason='sequence_exhausted'
        return Observation(result.status,result.reason,seq,result.depth,self.terminal_reason is not None)
