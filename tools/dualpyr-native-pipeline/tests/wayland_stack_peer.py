"""Private fake Wayland wire peer for the test-only complete AF02 stack.

stdin is inherited by the real receive binary: no replay/rewriting of AF02.
Only SHM pixel CRCs and protocol status are returned, never raw pixels.
"""
import array
import os
import socket
import struct
import subprocess
import sys
import zlib


def words(*values):
    return struct.pack(f"={len(values)}I", *values)


def string(name):
    value = name.encode() + b"\0"
    return words(len(value)) + value + bytes(-len(value) % 4)


def exercise(receiver, count, width, height, commits, mode):
    fail = mode == "fail"
    direct = mode == "direct"
    server, child = socket.socketpair()
    server.settimeout(7)
    env = os.environ.copy()
    for name in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR"):
        env.pop(name, None)
    env["WAYLAND_SOCKET"] = str(child.fileno())
    # The Rust producer writes a real FIFO connected directly to receive's
    # stdin. Close our copy so EOF/EPIPE reflect the receiver, not this peer.
    with child:
        proc = subprocess.Popen([receiver, "--window", str(count)], stdin=0,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                env=env, pass_fds=(child.fileno(),))
    os.close(0)
    pending = b""
    fds = []
    objects = {1: "display"}
    interfaces = ["wl_compositor", "wl_shm", "xdg_wm_base", "wp_presentation"]
    offsets = {}
    busy = {}
    expected_bytes = width * height * 4
    callback = feedback = attached = role = top = None
    configured = False
    index = 0

    def send(obj, op, body=b""):
        server.sendall(words(obj, ((len(body) + 8) << 16) | op) + body)

    def take(n):
        nonlocal pending
        while len(pending) < n:
            block, ancillary, _, _ = server.recvmsg(4096, socket.CMSG_SPACE(16))
            assert block, "receiver disconnected before expected commit"
            pending += block
            for level, kind, raw in ancillary:
                assert (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS)
                for fd in array.array("i", raw):
                    fds.append(fd)
        result, pending = pending[:n], pending[n:]
        return result

    def crc(buffer):
        assert len(fds) == 1
        pixels = os.pread(fds[0], expected_bytes, offsets[buffer])
        assert len(pixels) == expected_bytes
        return zlib.crc32(pixels)

    try:
        while index < commits:
            obj, header = struct.unpack("=II", take(8))
            op = header & 65535
            body_size = (header >> 16) - 8
            assert body_size >= 0 and body_size % 4 == 0
            args = struct.unpack(f"={body_size//4}I", take(body_size))
            iface = objects[obj]
            if iface == "display" and op == 1:
                objects[args[0]] = "registry"
                for number, name in enumerate(interfaces, 1):
                    send(args[0], 0, words(number) + string(name) + words(1))
            elif iface == "display" and op == 0:
                send(args[0], 0, words(1))
            elif iface == "registry":
                objects[args[-1]] = interfaces[args[0] - 1]
                if objects[args[-1]] == "wp_presentation":
                    send(args[-1], 0, words(1))
            elif iface == "wl_compositor" and op == 0:
                objects[args[0]] = "surface"
            elif iface == "xdg_wm_base" and op == 2:
                role = args[0]
                objects[role] = "role"
            elif iface == "role" and op == 1:
                top = args[0]
                objects[top] = "top"
            elif iface == "role" and op == 4:
                assert args == (77,)
                configured = True
            elif iface == "top":
                assert op == 2  # title
            elif iface == "wl_shm" and op == 0:
                objects[args[0]] = "pool"
                assert args[1] == 2 * expected_bytes
            elif iface == "pool" and op == 0:
                buffer_id, offset, w, h, stride, fmt = args
                assert (w, h, stride, fmt) == (width, height, width * 4, 1)
                objects[buffer_id] = "buffer"
                offsets[buffer_id] = offset
            elif iface == "surface" and op == 1:
                assert configured
                attached = args[0]
            elif iface == "surface" and op == 3:
                callback = args[0]
            elif iface == "wp_presentation" and op == 1:
                feedback = args[1]
            elif iface == "surface" and op == 6:
                if not configured:
                    assert attached is None and role and top
                    send(top, 0, words(0, 0, 0))
                    send(role, 0, words(77))
                    continue
                assert attached in offsets and callback and feedback
                assert attached not in busy, "reused unreleased buffer"
                assert offsets[attached] == (index % 2) * expected_bytes
                # Previously attached memory must remain immutable until
                # actual release, including through the next buffer commit.
                for old, checksum in busy.items():
                    assert crc(old) == checksum, "unreleased buffer overwritten"
                checksum = crc(attached)
                print(f"commit={index} offset={offsets[attached]} crc32={checksum:08x}", flush=True)
                if not fail:
                    for old in list(busy):
                        send(old, 0)
                        del busy[old]
                    busy[attached] = checksum
                    send(callback, 0, words(index))
                    send(feedback, 1, words(1, 2, index, 16666667, 0, index, 1))
                    # The final buffer is also released before teardown.
                    if index + 1 == commits:
                        send(attached, 0)
                        del busy[attached]
                callback = feedback = attached = None
                index += 1
            elif iface == "pool" and op == 1:
                if direct:
                    break
                # A receiver teardown before the expected commits can be a
                # pacing drop. Keep its actual status/log in the failure.
                _, err = proc.communicate(timeout=5)
                raise AssertionError(f"receiver ended after {index}/{commits} commits: {err.decode(errors='replace')}")
            elif (iface, op) not in (("surface", 2), ("buffer", 0)):
                raise AssertionError((iface, op))

        _, err = proc.communicate(timeout=8)
        text = err.decode(errors="replace")
        if fail:
            assert proc.returncode == 1 and "AF02:" in text, text
        else:
            assert proc.returncode == 0, text
            expected = index if direct else commits
            assert 0 < expected <= commits
            assert f"real={count} submitted={expected} late={commits - expected}" in text, text
            assert f"callbacks={expected} feedback=yes presented={expected} discarded=0" in text, text
            if direct:
                print(f"direct_submitted={expected} direct_late={commits - expected}", flush=True)
        print(f"receiver_exit={proc.returncode} receiver_feedback_checked={not fail}", flush=True)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stderr.close()
        for fd in fds:
            os.close(fd)
        server.close()


if __name__ == "__main__":
    path, count, width, height, commits, mode = sys.argv[1:]
    exercise(path, int(count), int(width), int(height), int(commits), mode)
