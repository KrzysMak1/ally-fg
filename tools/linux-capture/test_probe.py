import os
import unittest
from unittest.mock import Mock, patch

import probe

try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = None


class Frames(unittest.TestCase):
    def test_padding_and_offset(self):
        data = b"x" + bytes(range(8)) + b"!" + bytes(range(8, 16))
        frame = probe.describe(data, 2, 2, 9, "RGBA", 0, 1)
        self.assertEqual(frame["rgba_crc32"], "cecee288")
        self.assertEqual(frame["pts_ns"], 0)

    def test_invalid(self):
        for args in [(2, 2, 12, "RGBA", 1), (2, 2, 7, "RGBA", 1),
                     (2, 2, 8, "BGRA", 1), (2, 2, 8, "RGBA", 2**64 - 1),
                     (0, 2, 8, "RGBA", 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                probe.describe(bytes(16), *args)


@unittest.skipUnless(Gio, "requires PyGObject")
class Portal(unittest.TestCase):
    def run_capture(self, denied, serial_type=None):
        v = GLib.Variant
        calls = []
        session = probe.PATH + "/session/1_2/test"

        def reply(name, path, interface, method, params, *rest):
            calls.append(method)
            if method == "Close":
                self.assertEqual(path, session)
                return
            args = params.unpack()
            handle = probe.PATH + "/request/1_2/" + args[-1]["handle_token"]
            self.assertEqual(bus.signal_subscribe.call_args.args[3], handle)
            values = {}
            if method == "CreateSession":
                values["session_handle"] = v("s", session)
            elif method == "SelectSources":
                self.assertEqual(args[-1]["types"], 1)
            else:
                props = {"pipewire-serial": v(serial_type, 123)} if serial_type else {}
                values["streams"] = v("a(ua{sv})", [(42, props)])
            status = int(denied and method == "Start")
            callback = bus.signal_subscribe.call_args.args[-1]
            GLib.idle_add(callback, None, name, handle, interface, "Response",
                          v("(ua{sv})", (status, values)))
            return v("(o)", (handle,))

        with patch.object(Gio, "bus_get_sync") as connect, open(os.devnull) as file:
            bus = connect.return_value
            bus.get_unique_name.return_value = ":1.2"
            bus.call_sync.side_effect = reply
            fds = Gio.UnixFDList.new()
            index = fds.append(file.fileno())
            remote = bus.call_with_unix_fd_list_sync
            remote.return_value = (v("(h)", (index,)), fds)
            if denied:
                with self.assertRaisesRegex(RuntimeError, "cancelled"):
                    probe.capture(self.fail)
                remote.assert_not_called()
            elif serial_type == "u":
                with self.assertRaisesRegex(ValueError, "serial type"):
                    probe.capture(self.fail)
                remote.assert_not_called()
            else:
                fd, node = probe.capture(lambda fd, node: (fd, node))
                self.assertEqual(node, ("target-object", "123") if serial_type else ("path", "42"))
                with self.assertRaises(OSError):
                    os.fstat(fd)
            self.assertEqual(calls, ["CreateSession", "SelectSources", "Start", "Close"])

    def test_success(self):
        self.run_capture(False)

    def test_wire_serial(self):
        self.run_capture(False, "t")
        self.run_capture(False, "u")

    def test_denial(self):
        self.run_capture(True)

    def test_pending_cleanup(self):
        for case in ("timeout", "unexpected", "interrupt"):
            with self.subTest(case=case), patch.object(Gio, "bus_get_sync") as connect, \
                    patch.object(GLib, "timeout_source_new_seconds",
                                 return_value=GLib.timeout_source_new(1)) as timer:
                bus = connect.return_value
                bus.get_unique_name.return_value = ":1.2"
                expected = []

                def call(name, path, interface, method, params, *rest):
                    if method == "Close":
                        raise RuntimeError("already gone")
                    opts, = params.unpack()
                    handle = probe.PATH + "/request/1_2/" + opts["handle_token"]
                    if case == "unexpected":
                        handle += "_other"
                    expected.extend([handle, probe.PATH + "/session/1_2/" +
                                     opts["session_handle_token"]])
                    if case == "interrupt":
                        raise KeyboardInterrupt("abort")
                    return GLib.Variant("(o)", (handle,))

                bus.call_sync.side_effect = call
                reason = dict(timeout="timed out", unexpected="handle_token", interrupt="abort")
                with self.assertRaisesRegex(KeyboardInterrupt if case == "interrupt"
                                            else RuntimeError, reason[case]):
                    probe.capture(self.fail)
                self.assertEqual([c.args[1] for c in bus.call_sync.call_args_list[1:]], expected)
                bus.signal_unsubscribe.assert_called_once()
                self.assertTrue(timer.return_value.is_destroyed())

    def setup_remote(self, index, fds):
        bus = Mock()
        bus.get_unique_name.return_value = ":1.2"
        bus.call_with_unix_fd_list_sync.return_value = GLib.Variant("(h)", (index,)), fds
        for p in (patch.object(Gio, "bus_get_sync", return_value=bus),
                  patch.object(probe, "request", side_effect=[
                      {"session_handle": "/test"}, {}, {"streams": [(42, {})]}])):
            p.start()
            self.addCleanup(p.stop)
        return bus

    def test_invalid_fds(self):
        for index, fds in [(0, None), (-1, Mock()), (1, Mock())]:
            with self.subTest(index=index):
                if fds is not None:
                    fds.get_length.return_value = 1
                bus = self.setup_remote(index, fds)
                with self.assertRaisesRegex(RuntimeError, "descriptor"):
                    probe.capture(self.fail)
                if fds is not None:
                    fds.get.assert_not_called()
                self.assertEqual(bus.call_sync.call_args.args[3], "Close")

    def test_consumer_error(self):
        fds = Gio.UnixFDList.new()
        with open(os.devnull) as file:
            bus = self.setup_remote(fds.append(file.fileno()), fds)
            consume = Mock(side_effect=ValueError("consumer"))
            with self.assertRaisesRegex(ValueError, "consumer"):
                probe.capture(consume)
            with self.assertRaises(OSError):
                os.fstat(consume.call_args.args[0])
            self.assertEqual(bus.call_sync.call_args.args[3], "Close")


class Target(unittest.TestCase):
    def test_serial_precedence(self):
        self.assertEqual(probe.target(0xffffffff, {"pipewire-serial": 2**50}),
                         ("target-object", str(2**50)))

    def test_legacy(self):
        self.assertEqual(probe.target(42, {}), ("path", "42"))

    def test_invalid(self):
        for value in (None, True, "42", -1, 2**64):
            with self.assertRaises(ValueError):
                probe.target(42, {"pipewire-serial": value})
        for node in (-1, 2**31, 0xffffffff, False):
            with self.assertRaises(ValueError):
                probe.target(node, {})
