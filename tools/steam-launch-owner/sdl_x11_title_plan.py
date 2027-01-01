"""Separate opt-in SDL/X11 title topology diagnostic. No launch or capture."""
from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
import re
from nested_title_plan import (LaunchKey, FileIdentity, canonical_absolute, extent,
                               uint, MAX_ARGS, MAX_ARG_BYTES, MAX_ENV_NAMES,
                               MAX_U32, _BASE_UNSET)

class Route(Enum):
    SDL_X11_EXPLICIT_HOLD='SDL_X11_EXPLICIT_HOLD'

_SET_NAMES=('DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','SDL_VIDEODRIVER')
_UNSET=(_BASE_UNSET-set(_SET_NAMES))|{'WAYLAND_DISPLAY','WAYLAND_SOCKET',
                                       'SDL_VIDEO_X11_DISPLAY','vk_khr_present_wait'}

@dataclass(frozen=True, repr=False)
class SdlTitlePlan:
    route: Route
    launch: LaunchKey
    digest: bytes
    width: int
    height: int
    argv: tuple = field(repr=False)
    set_env: tuple = field(repr=False)
    unset_env: tuple = field(repr=False)
    launch_ready: bool = field(default=False,init=False)
    capture_allowed: bool = field(default=False,init=False)

    def __repr__(self):
        return f'SdlTitlePlan(appid={self.launch.appid}, extent={self.width}x{self.height}, HOLD)'

def plan_sdl_x11_title(route,launch,executable,display,authority,private_runtime,
                       command,width,height,inherited_env_names=()):
    if route is not Route.SDL_X11_EXPLICIT_HOLD:
        raise ValueError('explicit SDL/X11 opt-in required')
    if type(launch) is not LaunchKey or not launch.valid() or not extent(width,height):
        raise ValueError('explicit launch and selected extent required')
    executable=canonical_absolute(executable,4096)
    # Strict local X11 display only. Reject host, transport, screen suffix,
    # ambiguous zero padding and non-ASCII numbers.
    if (type(display) is not str or not re.fullmatch(r':(?:0|[1-9][0-9]{0,4})',display)
            or int(display[1:])>65535):
        raise ValueError('exact local X11 display required')
    authority=canonical_absolute(authority,4096)
    private_runtime=canonical_absolute(private_runtime,80)
    if authority==private_runtime or authority.startswith(private_runtime+'/') or authority==executable:
        raise ValueError('outer authority must be separate from inner runtime/binary')
    if (type(command) is not tuple or not 1<=len(command)<=MAX_ARGS or
            any(type(a) is not str or '\0' in a for a in command) or not command[0]):
        raise ValueError('exact bounded command argv required')
    if sum(len(a.encode('utf-8','surrogateescape'))+1 for a in command)>MAX_ARG_BYTES:
        raise ValueError('command byte bound exceeded')
    if (type(inherited_env_names) is not tuple or len(inherited_env_names)>MAX_ENV_NAMES or
            any(type(k) is not str or len(k)>128 or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',k)
                for k in inherited_env_names)):
        raise ValueError('bounded inherited environment key names required')
    argv=(executable,'--backend','sdl','--xwayland-count','1','-w',str(width),
          '-h',str(height),'-W',str(width),'-H',str(height),'--',*command)
    set_env=tuple(zip(_SET_NAMES,(display,authority,private_runtime,'x11')))
    unset=set(_UNSET)
    unset.update(k for k in inherited_env_names if k not in _SET_NAMES and
                 k.startswith(('SDL_','STEAM_GAME_DISPLAY_','ALLYFG_')))
    unset_env=tuple(sorted(unset))
    blob=json.dumps((route.value,launch.steam_session,launch.launch_epoch,launch.appid,
                     argv,set_env,unset_env),ensure_ascii=True,separators=(',',':')).encode('ascii')
    return SdlTitlePlan(route,launch,hashlib.sha256(blob).digest(),width,height,
                        argv,set_env,unset_env)

def _exact_plan(p):
    if (type(p) is not SdlTitlePlan or type(p.digest) is not bytes or len(p.digest)!=32 or
            p.launch_ready is not False or p.capture_allowed is not False or
            type(p.argv) is not tuple or not 15<=len(p.argv)<=14+MAX_ARGS or
            any(type(a) is not str for a in p.argv) or type(p.set_env) is not tuple or
            len(p.set_env)!=4 or any(type(pair) is not tuple or len(pair)!=2 or
                                    any(type(v) is not str for v in pair) for pair in p.set_env) or
            tuple(k for k,v in p.set_env)!=_SET_NAMES or
            type(p.unset_env) is not tuple or len(p.unset_env)>MAX_ENV_NAMES+len(_UNSET) or
            any(type(k) is not str for k in p.unset_env)):
        return False
    try:
        canonical=plan_sdl_x11_title(p.route,p.launch,p.argv[0],p.set_env[0][1],
                                     p.set_env[1][1],p.set_env[2][1],p.argv[14:],
                                     p.width,p.height,tuple(k for k in p.unset_env if k not in _UNSET))
    except (ValueError,TypeError,IndexError):
        return False
    return canonical==p

@dataclass(frozen=True, repr=False)
class SdlEvidence:
    # Externally verified observations only; caller cannot mint authority here.
    launch: LaunchKey
    plan_digest: bytes
    backend: str
    video_driver: str
    outer_listener: FileIdentity
    outer_authority: FileIdentity
    runtime_directory: FileIdentity
    inner_wayland: FileIdentity
    inner_xwayland: FileIdentity
    outer_peer: int
    outer_window: int
    nested_process: int
    primary_group: int
    launch_revision: int
    outer_surface_epoch: int
    actual_backend_verified: bool
    outer_peer_auth_verified: bool
    outer_surface_verified: bool
    private_runtime_verified: bool
    exclusive_inner_ingress_verified: bool
    launch_group_live_verified: bool
    inner_source_verified: bool
    child_env_separated_verified: bool
    title_ipc_verified: bool
    input_overlay_verified: bool
    presentation_pacing_verified: bool

_PROOFS=('actual_backend_verified','outer_peer_auth_verified','outer_surface_verified',
         'private_runtime_verified','exclusive_inner_ingress_verified',
         'launch_group_live_verified','inner_source_verified',
         'child_env_separated_verified','title_ipc_verified',
         'input_overlay_verified','presentation_pacing_verified')

def missing_proofs(plan,evidence):
    """Diagnostic missing labels only. Even () never enables launch/capture."""
    if not _exact_plan(plan):
        return ('invalid_plan',)
    if type(evidence) is not SdlEvidence:
        return ('missing_external_evidence',)
    if (type(evidence.launch) is not LaunchKey or not evidence.launch.valid() or
            evidence.launch!=plan.launch or type(evidence.plan_digest) is not bytes or
            evidence.plan_digest!=plan.digest or type(evidence.backend) is not str or
            evidence.backend!='sdl' or type(evidence.video_driver) is not str or
            evidence.video_driver!='x11'):
        return ('plan_or_actual_backend_mismatch',)
    identities=(evidence.outer_listener,evidence.outer_authority,evidence.runtime_directory,
                evidence.inner_wayland,evidence.inner_xwayland)
    if (any(type(i) is not FileIdentity or not i.valid() for i in identities) or
            len(set(identities))!=len(identities) or
            any(not uint(n) for n in (evidence.outer_peer,evidence.outer_window,
                                      evidence.nested_process,evidence.primary_group,
                                      evidence.launch_revision,evidence.outer_surface_epoch)) or
            evidence.outer_window>MAX_U32):
        return ('invalid_external_identity',)
    return tuple(name for name in _PROOFS if getattr(evidence,name) is not True)
