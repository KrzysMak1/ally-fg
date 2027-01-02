"""Private AXP1 historic observation against independent retained launch identities."""
from dataclasses import dataclass
import os
from pathlib import Path
import socket
import sys
import time

import original_client_lineage as lineage
from accepted_observation import ObservationReceiver, ANC_BYTES, gid_snapshot
from launch_owner import MAX_U64
# Reuse the exact hosted-qualified wire parser, not a second schema/parser.
# Only definitions are imported; the private hosted launcher is never run.
sys.path.insert(0,str(Path(__file__).resolve().parent/'xserver-private'))
from post_auth_runtime import WIRE, decode


@dataclass(frozen=True)
class MetadataObservation:
    status:str
    reason:str
    sequence:int|None=None
    accept_serial:int|None=None
    original_role:str|None=None
    terminal:bool=False
    source_authority:bool=False
    current_socket_holder_verified:bool=False
    exclusive_title_verified:bool=False


class PostAuthReceiver(ObservationReceiver):
    """One exact candidate, private sender/channel, independently selected epoch.

    Reuses the existing retained owner/sender checks, never its AXO1 receive
    protocol. No caller/record can introduce a new PID or open a new pidfd.
    Caller owns borrowed channel and pidfds; close channel on terminal HOLD
    to retire unreceived kernel rights. No public activation or output fields.
    """
    def __init__(self,owner,candidate,channel,sender_pidfd,sender_birth,*,listener_epoch):
        if type(listener_epoch) is not int or not 1<=listener_epoch<=MAX_U64:
            raise ValueError('exact independent listener epoch required')
        super().__init__(owner,candidate,channel,sender_pidfd,sender_birth)
        self.listener_epoch=listener_epoch
        self.last_accept_serial=0
        self.root_stamp,self.wrapper_stamp=self._retained_stamps()
        self._check_exact()

    def _retained_stamps(self):
        lease,birth,retained=lineage.anchor(self.owner,self.candidate)
        if lease is not self.anchor[0] or birth!=self.anchor[1] or retained!=self.anchor[2]:
            raise lineage.Hold('stale_launch')
        root_pid=birth[0];wrapper_pid=retained[0]
        if root_pid==wrapper_pid or self.sender_birth[0] in (root_pid,wrapper_pid):
            raise lineage.Hold('ambiguous_role_identity')
        gid_snapshot(root_pid,self.gid);gid_snapshot(wrapper_pid,self.gid)
        root=lineage.process_snapshot(lease[2],root_pid,self.uid,self.namespaces)
        wrapper=lineage.process_snapshot(lease[3],wrapper_pid,self.uid,self.namespaces)
        gid_snapshot(root_pid,self.gid);gid_snapshot(wrapper_pid,self.gid)
        if (root.start_ticks!=birth[1] or root.parent!=wrapper.pid or
                lineage.fd_identity(lease[2])!=retained[1] or lineage.fd_identity(lease[3])!=retained[2]):
            raise lineage.Hold('stale_launch')
        return root,wrapper

    def _check_exact(self):
        self.check_current()
        if self._retained_stamps()!=(self.root_stamp,self.wrapper_stamp):
            raise lineage.Hold('stale_launch')
        self.check_current()

    def _hold(self,reason,terminal=False):
        if not self.owns_current_thread():return MetadataObservation('hold','wrong_owner')
        if terminal:self.terminal_reason=reason
        return MetadataObservation('hold',reason,terminal=terminal)

    def receive(self):
        if not self.owns_current_thread():return MetadataObservation('hold','wrong_owner')
        if self.terminal_reason is not None:return self._hold(self.terminal_reason,True)
        deadline=time.monotonic_ns()+lineage.MAX_NS
        try:
            self._check_exact();lineage.elapsed(deadline)
            try:raw,anc,flags,_=self.channel.recvmsg(WIRE.size,ANC_BYTES,socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
            except BlockingIOError:return MetadataObservation('no_observation','would_block')
            # Decode ALWAYS handles every delivered descriptor before another
            # identity/deadline check can fail. Kernel-closed truncated rights
            # aren't retried. No received descriptor ever becomes authority.
            rec=decode(raw,anc,flags,(self.sender_birth[0],self.uid,self.gid))
            self._check_exact();lineage.elapsed(deadline)
            if rec.sequence!=self.next_sequence or rec.epoch!=self.listener_epoch or rec.serial<=self.last_accept_serial:
                return self._hold('axp_sequence_epoch_or_serial_mismatch',True)
            if rec.uid!=self.uid or rec.gid!=self.gid:
                return self._hold('axp_origin_credentials_mismatch',True)
            _lease,_birth,retained=self.anchor
            peer=(rec.peer_dev,rec.peer_ino)
            known=((self.root_stamp.pid,retained[1],'launch_root'),
                   (self.wrapper_stamp.pid,retained[2],'registration_wrapper'))
            role=None
            for pid,identity,name in known:
                if (rec.pid==pid)!=(peer==identity):
                    return self._hold('axp_retained_peer_identity_mismatch',True)
                if rec.pid==pid:role=name
            if rec.pid==self.sender_birth[0] or peer==self.sender_fd_identity:
                return self._hold('axp_sender_origin_alias',True)
            # Unknown origin is not inspected (no proc access, pidfd_open,
            # arbitrary chain walk or process scan). Valid packet is spent.
            self._check_exact();lineage.elapsed(deadline)
            self.last_accept_serial=rec.serial
            if self.next_sequence==MAX_U64:self.terminal_reason='sequence_exhausted'
            else:self.next_sequence+=1
            return MetadataObservation('corroborated_retained_original_peer' if role else 'hold',
                'historical_original_peer_only' if role else 'origin_not_independently_retained',
                rec.sequence,rec.serial,role,self.terminal_reason is not None)
        except lineage.Hold as exc:return self._hold(exc.args[0],True)
        except Exception:return self._hold('axp_observation_unavailable',True)
