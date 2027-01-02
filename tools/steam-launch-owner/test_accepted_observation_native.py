"""Actual neutral C AXO1 sender -> Python receiver; no game or Xserver."""
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import unittest

from launch_owner import LaunchOwner, child_birth
import accepted_observation as obs
import test_original_client_lineage as fixture


class NativeObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="ally-axo-native-")
        cls.addClassCleanup(temp.cleanup)
        cls.binary = Path(temp.name) / "neutral-sender"
        source = Path(__file__).resolve().parent / "xserver-private" / "observation_integration.c"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        str(source), "-o", str(cls.binary)], check=True, timeout=30)

    def setUp(self):
        self.owner = LaunchOwner(None, session=34)
        self.addCleanup(self.owner.close)
        _, _, self.accepted = fixture.LineageTests.start(self)
        self.channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.channel.close)
        self.addCleanup(child.close)
        self.channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        child.setblocking(False)
        self.sender = subprocess.Popen(
            [str(self.binary), str(child.fileno()), str(self.accepted.fileno())],
            pass_fds=(child.fileno(), self.accepted.fileno()),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        child.close()
        self.addCleanup(self.cleanup_sender)
        self.marker(b"R")
        self.senderfd = os.pidfd_open(self.sender.pid)
        self.addCleanup(os.close, self.senderfd)
        self.candidate = self.owner.current_candidate()
        self.receiver = obs.ObservationReceiver(
            self.owner, self.candidate, self.channel, self.senderfd, child_birth(self.sender.pid))

    def cleanup_sender(self):
        self.sender.stdin.close()
        try:
            self.sender.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.sender.kill()
            self.sender.wait(timeout=2)
        finally:
            self.sender.stdout.close()

    def marker(self, expected):
        self.assertTrue(select.select([self.sender.stdout], [], [], 2)[0])
        self.assertEqual(os.read(self.sender.stdout.fileno(), 1), expected)

    def send(self, command=b"S"):
        self.sender.stdin.write(command)
        self.sender.stdin.flush()
        self.marker(b"S")

    def read(self):
        before = set(os.listdir("/proc/self/fd"))
        retained = (self.owner.lease, self.owner.revision, self.owner.master,
                    self.owner._lease_birth, self.owner._lease_pidfds)
        result = self.receiver.receive()
        self.assertEqual(set(os.listdir("/proc/self/fd")), before)
        self.assertEqual(retained, (self.owner.lease, self.owner.revision, self.owner.master,
                                   self.owner._lease_birth, self.owner._lease_pidfds))
        self.assertFalse(result.source_authority)
        self.assertFalse(result.current_socket_holder_verified)
        self.assertFalse(result.exclusive_title_verified)
        os.fstat(self.senderfd)
        self.assertGreaterEqual(self.channel.fileno(), 0)
        return result

    def finish(self):
        self.sender.stdin.write(b"Q")
        self.sender.stdin.flush()
        self.assertEqual(self.sender.wait(timeout=2), 0)
        self.assertEqual(self.sender.stdout.read(1), b"")
        self.accepted.settimeout(1)
        # Actual original stream byte remained untouched by both implementations.
        self.assertEqual(self.accepted.recv(1), b"X")

    def test_exact_native_sequences_and_retained_pending_data(self):
        self.assertEqual(self.read().status, "no_observation")
        for seq in (1, 2):
            self.send()
            result = self.read()
            self.assertEqual((result.status, result.sequence, result.depth),
                             ("corroborated_live_parent_chain", seq, 0))
            self.assertFalse(result.terminal)
        self.assertEqual(self.read().status, "no_observation")
        self.finish()

    def test_native_wire_replay_sticky_terminal(self):
        self.send()
        self.assertEqual(self.read().status, "corroborated_live_parent_chain")
        self.send(b"E")
        result = self.read()
        self.assertTrue(result.terminal)
        self.assertEqual(result.reason, "sequence_mismatch")
        self.send()
        self.assertEqual(self.read(), result)  # genuine queued seq2 cannot revive receiver
        self.channel.close()  # caller retires the unreceived kernel rights
        self.finish()
