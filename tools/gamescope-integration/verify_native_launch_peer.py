"""Verify exact pinned stock metadata origin, not real compositor authority."""
import hashlib
import os
from pathlib import Path

FILES = {
    'src/wlserver.cpp': '490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944',
    'src/steamcompmgr.cpp': '932b0d2250f84c06940ac6c795fab4b270a6de421cababa0d4d7a38a7a865e03',
    'src/Utils/Process.cpp': 'ac070ad50d48f71b486a3cec16ceb5f4f56e0da6b34286105ee67294d3d043d7',
}

def check(condition, label):
    if not condition: raise SystemExit('HOLD: '+label)

root = os.environ.get('GAMESCOPE_SOURCE_DIR')
if not root: raise SystemExit('HOLD: exact unpatched pinned Gamescope source required')
source = {}
for name, digest in FILES.items():
    raw = (Path(root)/name).read_bytes()
    check(hashlib.sha256(raw).hexdigest()==digest, 'pinned source mismatch: '+name)
    source[name]=raw.decode('utf-8')
w=source['src/wlserver.cpp'];s=source['src/steamcompmgr.cpp'];p=source['src/Utils/Process.cpp']
for label, text, fragment in [
    ('native numeric credentials',w,'wl_client_get_credentials( client, &nPid, nullptr, nullptr );'),
    ('native app id derived',w,'window->appID = gamescope::Process::GetAppIdFromPid( nPid );'),
    ('actual XDG toplevel client and surface',w,'waylandy_type_surface_new(xdg_surface->client->client, xdg_surface->surface);'),
    ('layer path distinct',w,'waylandy_type_surface_new(nullptr, layer_surface->surface);'),
    ('Xwayland shared client',w,'wl_client_get_object( xwayland_server->client, id )'),
    ('XRes numeric PID',s,'pid = XResGetClientPid(&client_ids[i]);'),
    ('mutable app property',s,'w->steamAppID = appID;'),
    ('mutable app assignment',s,'w->appID = appID;'),
    ('commit copies stock app id',s,'commit->appID = w->appID;'),
    ('cgroup app hint',p,'appid = GetAppIdFromCgroup( cgroup_file );'),
    ('reaper app hint',p,'appid = GetAppIdFromReaper( pid );'),
    ('shared Wayland endpoint',w,'wl_display_add_socket( wlserver.display, wlserver.wl_display_name );'),
]: check(fragment in text,label)
print('Pinned stock native/Xwayland app-ID and connection origin: 12/12; no launch/source authority proved')
