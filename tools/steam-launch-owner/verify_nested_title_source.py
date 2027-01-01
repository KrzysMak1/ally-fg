"""Exact pinned source topology audit; no host registry or runtime claim."""
import hashlib
import os
from pathlib import Path
FILES={
 'README.md':'1a31bf052f336565305e0b178fbc1fac4a45dc16547d10e4d735cdad9b7b713f',
 'src/main.cpp':'cf5d03dfb19ba702dd8ce1b765fb0bbaff99bc7a1b3ae9479500349ba70ebfc3',
 'src/wlserver.cpp':'490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944',
 'src/steamcompmgr.cpp':'932b0d2250f84c06940ac6c795fab4b270a6de421cababa0d4d7a38a7a865e03',
 'src/Utils/Process.cpp':'ac070ad50d48f71b486a3cec16ceb5f4f56e0da6b34286105ee67294d3d043d7',
 'src/Backends/WaylandBackend.cpp':'6e75ec904ed47d30b251828e735945a84d2220bb7fe19906be386c375c3fcfd6',
 'src/Apps/gamescopereaper.cpp':'3a6754e2cefda503b742901b10c3180929b7516c012bd8dc9275e2c4189f550d',
}

def check(ok,label):
    if not ok: raise SystemExit('HOLD: '+label)
root=os.environ.get('GAMESCOPE_SOURCE_DIR')
if not root:raise SystemExit('HOLD: exact unpatched pinned source required')
x={}
for name,sha in FILES.items():
    raw=(Path(root)/name).read_bytes();check(hashlib.sha256(raw).hexdigest()==sha,name);x[name]=raw.decode()
r=x['README.md'];m=x['src/main.cpp'];w=x['src/wlserver.cpp'];s=x['src/steamcompmgr.cpp'];p=x['src/Utils/Process.cpp'];b=x['src/Backends/WaylandBackend.cpp'];g=x['src/Apps/gamescopereaper.cpp']
checks=[('official per-title syntax',r,'gamescope -r 30 -- %command%'),('explicit backend',m,'strcmp(str, "wayland") == 0'),('backend startup override',m,'backendOverride = parse_backend_name'),('single Xwayland default',m,'int g_nXWaylandCount = 1;'),('Xwayland count option',m,'strcmp(opt_name, "xwayland-count")'),('native exposure opt-in',m,'bool g_bExposeWayland = false;'),('parent Wayland unset',m,'unsetenv("WAYLAND_DISPLAY");'),('inner X11 display',m,'setenv("DISPLAY", base_server->get_nested_display_name(), 1);'),('inner Wayland name',m,'setenv("GAMESCOPE_WAYLAND_DISPLAY", wlserver_get_wl_display_name(), 1);'),('inner Wayland socket',w,'wl_display_add_socket( wlserver.display, wlserver.wl_display_name );'),('Xwayland factory',w,'wlr_xwayland_server_create(display, &xwayland_options);'),('per-instance Xwayland server',w,'std::make_unique<gamescope_xwayland_server_t>(wlserver.display, i)'),('ordinary XID not AppID',s,'w->appID = w->xwayland().id;'),('primary watchdog',s,'SpawnProcessInWatchdog( ppPrimaryChildArgv, false )'),('primary termination',s,'if ( cv_shutdown_on_primary_child_death )'),('reaper command',p,'args.push_back( (char *)"gamescopereaper" );'),('reaper child ownership intent',g,'Process::BecomeSubreaper();'),('reaper parent death',g,'Process::SetDeathSignal( SIGTERM );'),('actual host connection',b,'m_pDisplay = wl_display_connect( nullptr )'),('mandatory host viewporter',b,'!m_pLinuxDmabuf || !m_pViewporter || !m_pPresentation'),('ready option opens path',s,'readyPipeFD = open( optarg, O_WRONLY | O_CLOEXEC );'),('readiness names only',s,'dprintf( readyPipeFD, "%s %s\\n",'),('outer presentation global',w,'create_presentation_time();'),('outer XDG',w,'wlr_xdg_shell_create(wlserver.display, 3)')]
for label,source,fragment in checks:check(fragment in source,label)
check('wlr_viewporter_create' not in w and 'wp_viewporter' not in w,'outer source viewporter status changed; re-audit')
print(f'Pinned dedicated nested-title source: {len(checks)+1}/{len(checks)+1}; outer viewporter registration absent in wlserver source; actual host registry HOLD')
