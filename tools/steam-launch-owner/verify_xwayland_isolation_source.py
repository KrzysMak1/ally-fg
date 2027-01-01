"""Pinned private Xwayland ingress prerequisite audit, no X server access."""
import hashlib
import os
from pathlib import Path

def require(ok,label):
    if not ok: raise SystemExit('HOLD: '+label)

def read(root,path,sha,git=False):
    raw=(Path(root)/path).read_bytes()
    actual=hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest() if git else hashlib.sha256(raw).hexdigest()
    require(actual==sha,'exact source mismatch: '+path)
    return raw.decode()

gs=os.environ.get('GAMESCOPE_SOURCE_DIR');wl=os.environ.get('WLR_SOURCE_DIR')
require(gs and wl,'exact unpatched Gamescope and wlroots gitlink source required')
h=read(wl,'include/wlr/xwayland/server.h','b699b8f4fad4596ea61522c785a67430d136b9c1',True)
s=read(wl,'xwayland/server.c','8401c9e6199bdda555c85241c73c8495dac8fd9d',True)
x=read(wl,'xwayland/sockets.c','364fbc4773d482c85c69baa5eed45cca27b6d42e',True)
w=read(gs,'src/wlserver.cpp','490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944')
m=read(gs,'src/main.cpp','cf5d03dfb19ba702dd8ce1b765fb0bbaff99bc7a1b3ae9479500349ba70ebfc3')
options=h.split('struct wlr_xwayland_server_options {',1)[1].split('};',1)[0]
require(' '.join(options.split())=='bool lazy; bool enable_wm; bool no_touch_pointer_emulation; bool force_xrandr_emulation; int terminate_delay; // in seconds, 0 to terminate immediately','exact server options')
execbody=s.split('noreturn static void exec_xwayland',1)[1].split('static void server_finish_process',1)[0]
checks=[('two listener descriptors',execbody,'argv[i++] = listenfd0;'),('second listener descriptor',execbody,'argv[i++] = listenfd1;'),('listenfd option',execbody,'argv[i++] = "-listenfd";'),('alternate listen option',execbody,'argv[i++] = "-listen";'),('inherited Wayland socket',execbody,'setenv("WAYLAND_SOCKET", wayland_socket_str, true);'),('executable override',execbody,'getenv("WLR_XWAYLAND")'),('actual exec argv',execbody,'execvp(xwayland_path, argv);'),('global lock namespace',x,'"/tmp/.X%d-lock"'),('global pathname',x,'"/tmp/.X11-unix/X%d"'),('Linux abstract prefix',x,'addr.sun_path[0] = 0;'),('pathname listener',x,'socks[1] = open_socket(&addr, path_size);'),('global numeric reservation',x,'for (display = 0; display <= 32; display++)'),('stale lock probe',x,'kill((pid_t)read_pid, 0)'),('numeric cleanup',s,'unlink_display_sockets(server->display);'),('stock display allocation',s,'server->display = open_display_sockets(server->x_fd);'),('creator-owned Wayland socketpair',s,'socketpair(AF_UNIX, SOCK_STREAM, 0, server->wl_fd)'),('stock client created before fork',s,'wl_client_create(server->wl_display, server->wl_fd[0]);'),('intermediate fork',s,'server->pid = fork();'),('grandchild Xwayland',s,'pid_t pid = fork();'),('intermediate wait',s,'waitpid(server->pid, NULL, 0)'),('automatic restart',s,'Restarting Xwayland'),('Gamescope factory',w,'wlr_xwayland_server_create(display, &xwayland_options);'),('ordinary WM connection',w,'dpy = XOpenDisplay( get_nested_display_name() );'),('stock title display env',m,'setenv("DISPLAY", base_server->get_nested_display_name(), 1);')]
for label,source,fragment in checks: require(fragment in source,label)
require('"-auth"' not in execbody and '"-nolisten"' not in execbody,'auth/listen args changed: re-audit')
require('XAUTHORITY' not in w and 'XAUTHORITY' not in m,'Gamescope auth path changed: re-audit')
print(f'Pinned Xwayland listener/auth source: {len(checks)+3}/{len(checks)+3} exact checks; private title ingress remains HOLD')
