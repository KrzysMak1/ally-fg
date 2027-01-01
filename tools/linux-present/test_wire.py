"""Minimal Wayland peer for the probe. No compositor or desktop required."""
import array
import os
import socket
import struct
import subprocess
import unittest


def words(*values):
    return struct.pack(f"={len(values)}I", *values)


def string(name):
    value = name.encode() + b"\0"
    return words(len(value)) + value + bytes(-len(value) % 4)


class Peer(unittest.TestCase):
    def exercise(self, mode):
        server, child = socket.socketpair()
        server.settimeout(7)
        self.addCleanup(server.close)
        with child:
            proc = subprocess.Popen(
                [".build/present", "--window"], stdout=subprocess.PIPE,
                env={"WAYLAND_SOCKET": str(child.fileno())},
                pass_fds=(child.fileno(),), text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        if mode == "stall":
            self.assertEqual(proc.wait(timeout=7), 124)
            return

        def send(obj, opcode, body):
            server.sendall(words(obj, (len(body) + 8) << 16 | opcode) + body)

        pending = b""
        fds = []

        def take(n):
            nonlocal pending
            while len(pending) < n:
                chunk, ancillary, _, _ = server.recvmsg(4096, socket.CMSG_SPACE(4))
                self.assertTrue(chunk, "unexpected disconnect")
                pending += chunk
                for level, kind, raw in ancillary:
                    self.assertEqual((level, kind), (socket.SOL_SOCKET, socket.SCM_RIGHTS))
                    for fd in array.array("i", raw):
                        fds.append(fd)
                        self.addCleanup(os.close, fd)
            data, pending = pending[:n], pending[n:]
            return data

        interfaces = ["wl_compositor", "wl_shm", "xdg_wm_base"]
        if mode != "fallback":
            interfaces.append("wp_presentation")
        objects = {1: "display"}
        colors = [0xffba4860, 0xff36aa83, 0xff4285ce]
        index = 0
        acknowledged = False
        callback = feedback = attached = None
        while index < 3:
            obj, header = struct.unpack("=II", take(8))
            op = header & 65535
            body = take((header >> 16) - 8)
            args = struct.unpack(f"={len(body)//4}I", body)
            iface = objects[obj]
            if iface == "display" and op == 1:
                objects[args[0]] = "registry"
                for number, name in enumerate(interfaces, 1):
                    send(args[0], 0, words(number) + string(name) + words(1))
            elif iface == "display" and op == 0:
                send(args[0], 0, words(1))
            elif iface == "registry":
                objects[args[-1]] = interfaces[args[0]-1]
                if objects[args[-1]] == "wp_presentation":
                    send(args[-1], 0, words(1))
            elif iface == "wl_compositor":
                objects[args[0]] = "surface"
            elif iface == "xdg_wm_base" and op == 2:
                role = args[0]
                objects[role] = "role"
            elif iface == "role" and op == 1:
                top = args[0]
                objects[top] = "top"
            elif iface == "role" and op == 4:
                self.assertEqual(args, (77,))
                acknowledged = True
            elif iface == "top":
                self.assertEqual(op, 2)  # title only
            elif iface == "surface" and op == 6:
                if not acknowledged:
                    self.assertIsNone(attached)
                    send(top, 0, words(0, 0, 0))
                    send(role, 0, words(77))
                    continue
                self.assertEqual(attached, buffer_id)
                self.assertIsNotNone(callback)
                send(callback, 0, words(index))
                if mode != "fallback":
                    self.assertIsNotNone(feedback)
                    if mode == "discard" and index == 1:
                        send(feedback, 2, b"")
                    else:
                        send(feedback, 1, words(1, 2, index, 16666667, 0, index, 1))
                callback = feedback = attached = None
                index += 1
            elif iface == "wl_shm":
                objects[args[0]] = "pool"
                self.assertEqual(args[1], 3 * 320 * 180 * 4)
            elif iface == "pool":
                buffer_id, offset, w, h, stride, fmt = args
                objects[buffer_id] = "buffer"
                self.assertEqual((w, h, stride, fmt), (320, 180, 1280, 1))
                self.assertTrue(os.pread(fds[0], stride*h, offset) == words(colors[index]) * (w*h))
            elif iface == "surface" and op == 1:
                self.assertTrue(acknowledged)
                attached = args[0]
            elif iface == "surface" and op == 3:
                callback = args[0]
            elif iface == "wp_presentation" and op == 1:
                feedback = args[1]
            elif (iface, op) not in (("surface", 2), ("buffer", 0)):
                self.fail((iface, op))
        output, _ = proc.communicate(timeout=3)
        self.assertEqual(proc.returncode, int(mode == "discard"))
        self.assertIn("callbacks=3", output)
        if mode == "fallback":
            self.assertIn("feedback=no presented=0 discarded=0", output)
        elif mode == "discard":
            self.assertIn("presented=2 discarded=1", output)
        else:
            self.assertIn("presented=3 discarded=0", output)
            self.assertIn("presented=4294967298.000000002", output)

    def test_feedback(self):
        self.exercise("feedback")

    def test_fallback(self):
        self.exercise("fallback")

    def test_discard(self):
        self.exercise("discard")

    def test_stall(self):
        self.exercise("stall")


if __name__ == "__main__":
    unittest.main(verbosity=2)
