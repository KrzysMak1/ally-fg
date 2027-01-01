"""One-frame ScreenCast probe. No desktop access in fixture mode."""
import argparse
from contextlib import suppress
import json
import os
import time
import uuid
import zlib

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
CAST = "org.freedesktop.portal.ScreenCast"


def describe(data, width, height, stride, fmt, pts_ns, offset=0):
    row = width * 4
    if fmt != "RGBA" or min(width, height) <= 0 or stride < row or offset < 0:
        raise ValueError("expected positive dimensions and forward RGBA rows")
    if pts_ns is None or not 0 <= pts_ns < (1 << 64) - 1:
        raise ValueError("missing or invalid PTS")
    if offset + (height - 1) * stride + row > len(data):
        raise ValueError("short pixel buffer")
    crc = 0
    for y in range(height):
        start = offset + y * stride
        crc = zlib.crc32(data[start:start + row], crc)
    return dict(width=width, height=height, stride_bytes=stride, offset_bytes=offset,
                format=fmt, pts_ns=pts_ns, rgba_crc32=f"{crc:08x}")


def close_portal(bus, path, kind):
    # The backend may have removed the object before Close arrives.
    with suppress(Exception):
        bus.call_sync(PORTAL, path, "org.freedesktop.portal." + kind,
                      "Close", None, None, 0, 3000, None)


def target(node, properties):
    if "pipewire-serial" in properties:
        serial = properties["pipewire-serial"]
        if type(serial) is not int or not 0 <= serial < 2**64:
            raise ValueError("invalid PipeWire serial")
        return "target-object", str(serial)
    # Legacy pipewiresrc parses path with atoi. Never select PW_ID_ANY.
    if type(node) is not int or not 0 <= node < 2**31:
        raise ValueError("invalid legacy PipeWire node")
    return "path", str(node)


def request(bus, method, signature, *args, **options):
    from gi.repository import Gio, GLib
    token = "ally" + uuid.uuid4().hex
    options["handle_token"] = GLib.Variant("s", token)
    sender = bus.get_unique_name()[1:].replace(".", "_")
    path = f"{PATH}/request/{sender}/{token}"
    loop = GLib.MainLoop()
    result = []

    def response(conn, name, obj, interface, signal, params):
        result.append(params)
        loop.quit()

    handle = path
    timer = GLib.timeout_source_new_seconds(90)
    sub = bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response",
                               path, None, Gio.DBusSignalFlags.NONE, response)
    try:
        handle, = bus.call_sync(PORTAL, PATH, CAST, method,
                                GLib.Variant(signature, (*args, options)),
                                GLib.VariantType.new("(o)"), 0, 10000, None).unpack()
        if handle != path:
            raise RuntimeError("portal did not honor handle_token")
        timer.set_callback(lambda *_: loop.quit())
        timer.attach(None)
        loop.run()
        if not result:
            raise RuntimeError(f"{method} timed out")
        code, values = result[0].unpack()
        if code:
            raise RuntimeError(f"{method} cancelled or rejected ({code})")
        if method == "Start":
            # unpack() erases integer widths. Check the wire type first.
            streams = result[0].get_child_value(1).lookup_value("streams", None)
            if streams is None or streams.get_type_string() != "a(ua{sv})":
                raise ValueError("invalid portal streams")
            for i in range(streams.n_children()):
                props = streams.get_child_value(i).get_child_value(1)
                serial = props.lookup_value("pipewire-serial", None)
                if serial is not None and serial.get_type_string() != "t":
                    raise ValueError("invalid PipeWire serial type")
        return values
    finally:
        with suppress(Exception):
            timer.destroy()
        with suppress(Exception):
            bus.signal_unsubscribe(sub)
        if not result:
            close_portal(bus, handle, "Request")


def capture(consume):
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    v = GLib.Variant
    token = "ally" + uuid.uuid4().hex
    sender = bus.get_unique_name()[1:].replace(".", "_")
    session = f"{PATH}/session/{sender}/{token}"
    try:
        created = request(bus, "CreateSession", "(a{sv})",
                          session_handle_token=v("s", token))
        if not GLib.Variant.is_object_path(created["session_handle"]):
            raise ValueError("invalid portal session")
        session = created["session_handle"]
        request(bus, "SelectSources", "(oa{sv})", session, types=v("u", 1),
                multiple=v("b", False))
        streams = request(bus, "Start", "(osa{sv})", session, "")["streams"]
        if len(streams) != 1:
            raise RuntimeError("expected one monitor")
        destination = target(*streams[0])
        reply, fds = bus.call_with_unix_fd_list_sync(
            PORTAL, PATH, CAST, "OpenPipeWireRemote", v("(oa{sv})", (session, {})),
            GLib.VariantType.new("(h)"), 0, 10000, None, None)
        index, = reply.unpack()
        if fds is None or not 0 <= index < fds.get_length():
            raise RuntimeError("invalid PipeWire file descriptor index")
        fd = fds.get(index)
        try:
            return consume(fd, destination)
        finally:
            os.close(fd)
    finally:
        close_portal(bus, session, "Session")


def live(start=None, count=1, seconds=10):
    if not 1 <= count <= 120 or not 1 <= seconds <= 30:
        raise ValueError("invalid capture limits")
    import gi
    for namespace in ("Gst", "GstApp", "GstVideo"):
        gi.require_version(namespace, "1.0")
    from gi.repository import Gst, GstApp, GstVideo
    Gst.init(None)
    pipeline = Gst.parse_launch(
        "pipewiresrc name=source ! videoconvert ! video/x-raw,format=RGBA ! "
        "appsink name=sink max-buffers=1 drop=true sync=false")

    def read(fd, destination):
        source = pipeline.get_by_name("source")
        source.set_property("fd", fd)
        source.set_property(*destination)
        try:
            deadline = time.monotonic() + seconds
            consume = describe if start is None else start(deadline)
            pipeline.set_state(Gst.State.PLAYING)
            sink = pipeline.get_by_name("sink")
            for _ in range(count):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("capture deadline exceeded")
                sample = sink.emit("try-pull-sample", int(left * Gst.SECOND))
                if sample is None:
                    error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
                    raise RuntimeError(error.parse_error()[0] if error else "frame unavailable before deadline")
                info = GstVideo.VideoInfo.new_from_caps(sample.get_caps())
                buf = sample.get_buffer()
                layout = GstVideo.buffer_get_video_meta(buf) or info
                ok, mapped = buf.map(Gst.MapFlags.READ)
                if not ok:
                    raise RuntimeError("cannot map frame for CPU read")
                try:
                    result = consume(memoryview(mapped.data), info.width, info.height,
                                    layout.stride[0], info.finfo.name, buf.pts, layout.offset[0])
                finally:
                    buf.unmap(mapped)
            return result
        finally:
            pipeline.set_state(Gst.State.NULL)

    return capture(read)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["fixture", "portal"])
    mode = parser.parse_args().source
    try:
        if mode == "fixture":
            pixels = bytes(range(8)) + b"PAD!" + bytes(range(8, 16))
            frame = describe(pixels, 2, 2, 12, "RGBA", 16666667)
        else:
            frame = live()
        print(json.dumps(dict(source=mode, **frame)))
    except Exception as error:
        parser.exit(1, f"{mode}: {error}\n")
