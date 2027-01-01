"""Hash-pinned SDL route source audit; no host/device/process qualification."""
import hashlib
import os
from pathlib import Path

FILES={
 'src/main.cpp':'cf5d03dfb19ba702dd8ce1b765fb0bbaff99bc7a1b3ae9479500349ba70ebfc3',
 'src/Backends/SDLBackend.cpp':'31f4b435e9b7ace96ddadeda53ea8037d281ee6c6ef891b83487c1455479db55',
 'src/Backends/HeadlessBackend.cpp':'824593a98acb17f66796a16fca52146b437b0284def4ecd8bbac08b5b8e54032',
 'src/meson.build':'000fb5b138028a6077315d020b7303f6017c451999b0cab5f8c31a3c187a9696',
 'src/wlserver.cpp':'490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944',
}
def check(ok,label):
    if not ok: raise SystemExit('HOLD: '+label)

root=os.environ.get('GAMESCOPE_SOURCE_DIR')
check(bool(root),'exact pinned source root required')
x={}
for name,sha in FILES.items():
    raw=(Path(root)/name).read_bytes()
    check(hashlib.sha256(raw).hexdigest()==sha,name)
    x[name]=raw.decode()
m=x['src/main.cpp'];s=x['src/Backends/SDLBackend.cpp'];h=x['src/Backends/HeadlessBackend.cpp']
b=x['src/meson.build'];w=x['src/wlserver.cpp']
checks=[
 ('explicit SDL option',m,'strcmp(str, "sdl") == 0'),
 ('startup override',m,'backendOverride = parse_backend_name'),
 ('outer Wayland probe gated',m,'if ( g_pOriginalWaylandDisplay != NULL )'),
 ('outer Wayland probe',m,'if (CheckWaylandPresentationTime())'),
 ('outer Wayland probe can modify SDL driver',m,'setenv("SDL_VIDEODRIVER", "x11", 1)'),
 ('explicit SDL compile gated',m,'#if HAVE_SDL2\n\t\tcase gamescope::GamescopeBackend::SDL:'),
 ('SDL selection no fallback',m,'case gamescope::GamescopeBackend::SDL:\n\t\t\tgamescope::IBackend::Set<gamescope::CSDLBackend>();\n\t\t\tbreak;'),
 ('Wayland fallback is separate',m,'case gamescope::GamescopeBackend::Wayland:\n\t\t\tgamescope::IBackend::Set<gamescope::CWaylandBackend>();\n#if HAVE_SDL2\n\t\t\tif ( !GetBackend() )'),
 ('failed backend aborts',m,'if ( !GetBackend() )\n\t{\n\t\tfprintf( stderr, "Failed to create backend.'),
 ('inner display rewrite',m,'setenv("DISPLAY", base_server->get_nested_display_name(), 1);'),
 ('outer Wayland unset',m,'unsetenv("WAYLAND_DISPLAY");'),
 ('inner Xwayland server',w,'wlr_xwayland_server_create(display, &xwayland_options);'),
 ('SDL build conditional',b,"sdl2_dep = dependency('SDL2', required: get_option('sdl2_backend'))"),
 ('SDL compilation flag',b,"gamescope_cpp_args += '-DHAVE_SDL2=@0@'.format(sdl2_dep.found().to_int())"),
 ('outer window',s,'m_pWindow = SDL_CreateWindow('),
 ('outer window Vulkan surface',s,'SDL_Vulkan_CreateSurface( m_pWindow, vulkan_get_instance(), &m_pVkSurface )'),
 ('hidden Present success not display',s,'if ( !uShowSerial )\n\t\t\treturn 0;'),
 ('window present attempt',s,'vulkan_present_to_window();'),
 ('no presentation feedback',s,'TODO: Hook up PresentationFeedback.'),
 ('VRR not supported',s,'bool CSDLConnector::SupportsVRR() const\n\t{\n\t\treturn false;'),
 ('headless no presentation',h,'virtual int Present( const FrameInfo_t *pFrameInfo, bool bAsync ) override\n\t\t{\n            return 0;'),
]
for label,source,fragment in checks:check(fragment in source,label)
check('XAUTHORITY' not in m,'child XAUTHORITY handling changed; re-audit')
print(f'Pinned SDL/X11 source: {len(checks)+1}/{len(checks)+1}; actual outer X11 peer, child environment, IPC and pacing HOLD')
