"""Inert dedicated nested-title topology planner. No process or capture authority."""
from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
import re

MAX_U64=(1<<64)-1
MAX_U32=(1<<32)-1
MAX_ARGS=128
MAX_ARG_BYTES=65536
MAX_ENV_NAMES=512
_BASE_UNSET=frozenset({'WAYLAND_SOCKET','DISPLAY','XAUTHORITY','GAMESCOPE_WAYLAND_DISPLAY','STEAM_GAME_DISPLAY_0',
    'ALLYFG_SNAPSHOT_APPID','ALLYFG_DOWNSCALE_APPID','ALLYFG_RIFE_INPUT_APPID','ALLYFG_RAW_IMAGE_CAPABILITY'})


def uint(value, limit=MAX_U64):
    return type(value) is int and 0 < value < limit


@dataclass(frozen=True)
class LaunchKey:
    steam_session: int
    launch_epoch: int
    appid: int

    def valid(self):
        return (uint(self.steam_session) and uint(self.launch_epoch) and
                type(self.appid) is int and 1 <= self.appid <= MAX_U32 and self.appid != 769)


def canonical_absolute(value, max_bytes):
    if (type(value) is not str or '\0' in value or not value.startswith('/') or
            any(part in ('','.','..') for part in value.split('/')[1:]) or
            len(value.encode('utf-8','surrogateescape'))>max_bytes):
        raise ValueError('canonical absolute path required')
    return value


def extent(w,h):
    return type(w) is int and type(h) is int and 2 <= w <= 1920 and 2 <= h <= 1080


@dataclass(frozen=True, repr=False)
class TitlePlan:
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
        return f'TitlePlan(appid={self.launch.appid}, extent={self.width}x{self.height}, HOLD)'


def plan_title(launch, executable, outer_wayland_socket, private_runtime, command,
               width, height, inherited_env_names=()):
    """Return data only. Do not execute it: actual scope/IPC proof is missing."""
    if type(launch) is not LaunchKey or not launch.valid() or not extent(width,height):
        raise ValueError('explicit launch and selected profile extent required')
    executable=canonical_absolute(executable,4096)
    outer_wayland_socket=canonical_absolute(outer_wayland_socket,107)
    private_runtime=canonical_absolute(private_runtime,80)
    if outer_wayland_socket==private_runtime or outer_wayland_socket.startswith(private_runtime+'/'):
        raise ValueError('outer host socket cannot be in per-title runtime directory')
    if (type(command) is not tuple or not 1<=len(command)<=MAX_ARGS or
            any(type(a) is not str or '\0' in a for a in command) or not command[0]):
        raise ValueError('exact bounded command argv required')
    if sum(len(a.encode('utf-8','surrogateescape'))+1 for a in command)>MAX_ARG_BYTES:
        raise ValueError('command byte bound exceeded')
    if (type(inherited_env_names) is not tuple or len(inherited_env_names)>MAX_ENV_NAMES or
            any(type(k) is not str or len(k)>128 or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',k)
                for k in inherited_env_names)):
        raise ValueError('bounded inherited environment key names required')
    # Pinned stock options only. Do not engage Steam-controlled global
    # integration, keep-alive, exposed native Wayland, overlay, HDR or FG.
    argv=(executable,'--backend','wayland','--xwayland-count','1',
          '-w',str(width),'-h',str(height),'-W',str(width),'-H',str(height),'--',*command)
    set_env=(('WAYLAND_DISPLAY',outer_wayland_socket),('XDG_RUNTIME_DIR',private_runtime))
    unset=set(_BASE_UNSET)
    unset.update(k for k in inherited_env_names if k.startswith(('STEAM_GAME_DISPLAY_','ALLYFG_')))
    unset_env=tuple(sorted(unset))
    # Private plan fingerprint binds exact command/environment options and
    # launch provenance. Do not print argv or environment values in logs.
    blob=json.dumps((launch.steam_session,launch.launch_epoch,launch.appid,
                     argv,set_env,unset_env),ensure_ascii=True,separators=(',',':')).encode('ascii')
    return TitlePlan(launch,hashlib.sha256(blob).digest(),width,height,argv,set_env,unset_env)


@dataclass(frozen=True)
class FileIdentity:
    device: int
    inode: int
    def valid(self): return uint(self.device) and uint(self.inode)


class Ingress(Enum):
    PUBLIC_OR_UNKNOWN=0
    PRIVATE_NAMESPACE=1
    VERIFIED_EXCLUSIVE_AUTH=2


@dataclass(frozen=True)
class NestedScopeEvidence:
    # All fields below are externally verified owner observations, never a
    # client/UI claim, argv result, XRes PID or mutable STEAM_GAME property.
    launch: LaunchKey
    plan_digest: bytes
    outer_peer: int
    nested_process: int
    primary_group: int
    runtime_epoch: int
    server_epoch: int
    owner_revision: int
    runtime_directory: FileIdentity
    outer_wayland: FileIdentity
    inner_wayland: FileIdentity
    xwayland_listener: FileIdentity
    xwayland_index: int
    xwayland_count: int
    ingress: Ingress
    outer_peer_verified: bool
    host_protocols_verified: bool
    actual_wayland_backend: bool
    primary_ipc_contract_verified: bool
    nested_process_live: bool
    runtime_private: bool
    wayland_socket_private: bool
    primary_group_live: bool
    xwayland_server_live: bool
    exclusive_title_ingress_verified: bool
    all_display_clients_attributed: bool


@dataclass(frozen=True)
class InnerSource:
    # The independent actual nested compositor owner must bind this selected
    # X11 main surface and real commit to its verified title domain. Stock
    # non-Steam mode appID is an XID: no appID heuristic exists here.
    nested_process: int
    server_epoch: int
    owner_revision: int
    xwayland_index: int
    xwindow: int
    window_seq: int
    source_resource: int
    commit_id: int
    ready_ns: int
    surface_epoch: int
    geometry_epoch: int
    display_epoch: int
    width: int
    height: int
    same_server: bool
    owner_title_lineage: bool
    real_main_base: bool
    exact_current_focus: bool
    explicit_acquire_release: bool
    raw_sdr_admitted: bool
    overlay_or_desktop: bool
    override_or_repeat: bool
    screenshot_or_generated: bool


@dataclass(frozen=True)
class ScopeMatch:
    # Correlation of externally supplied evidence only. Not a grant, source
    # lease issuer, hardware/host qualification or scheduler activation.
    plan_digest: bytes
    evidence: NestedScopeEvidence
    source: InnerSource
    capture_allowed: bool = field(default=False,init=False)


def _exact_plan(plan):
    # Frozen dataclasses can still be replaced. Do not trust a cached digest
    # or accept arbitrary argv/env fields with an old plan fingerprint.
    if (type(plan) is not TitlePlan or type(plan.digest) is not bytes or len(plan.digest)!=32 or
            plan.launch_ready is not False or plan.capture_allowed is not False or
            type(plan.argv) is not tuple or not 15<=len(plan.argv)<=14+MAX_ARGS or
            any(type(a) is not str for a in plan.argv) or type(plan.set_env) is not tuple or
            len(plan.set_env)!=2 or any(type(pair) is not tuple or len(pair)!=2 or
                any(type(v) is not str for v in pair) for pair in plan.set_env) or
            plan.set_env[0][0]!='WAYLAND_DISPLAY' or plan.set_env[1][0]!='XDG_RUNTIME_DIR' or
            type(plan.unset_env) is not tuple or len(plan.unset_env)>MAX_ENV_NAMES+len(_BASE_UNSET) or
            any(type(k) is not str for k in plan.unset_env)):
        return False
    try:
        inherited=tuple(k for k in plan.unset_env if k not in _BASE_UNSET)
        canonical=plan_title(plan.launch,plan.argv[0],plan.set_env[0][1],plan.set_env[1][1],
                             plan.argv[14:],plan.width,plan.height,inherited)
    except (ValueError,TypeError,IndexError):
        return False
    return canonical==plan


def correlate_scope(plan, evidence, source):
    if not _exact_plan(plan) or type(evidence) is not NestedScopeEvidence or type(source) is not InnerSource:
        return None
    if (type(evidence.launch) is not LaunchKey or not evidence.launch.valid() or evidence.launch!=plan.launch or
            type(evidence.plan_digest) is not bytes or len(evidence.plan_digest)!=32 or evidence.plan_digest!=plan.digest or
            any(not uint(n) for n in (evidence.outer_peer,evidence.nested_process,evidence.primary_group,
                                      evidence.runtime_epoch,evidence.server_epoch,evidence.owner_revision))):
        return None
    identities=(evidence.runtime_directory,evidence.outer_wayland,evidence.inner_wayland,evidence.xwayland_listener)
    if (any(type(i) is not FileIdentity or not i.valid() for i in identities) or len(set(identities))!=4 or
            type(evidence.xwayland_index) is not int or evidence.xwayland_index!=0 or
            type(evidence.xwayland_count) is not int or evidence.xwayland_count!=1 or
            type(evidence.ingress) is not Ingress or evidence.ingress is Ingress.PUBLIC_OR_UNKNOWN):
        return None
    if any(v is not True for v in (evidence.outer_peer_verified,evidence.host_protocols_verified,evidence.actual_wayland_backend,
            evidence.primary_ipc_contract_verified,evidence.nested_process_live,evidence.runtime_private,
            evidence.wayland_socket_private,evidence.primary_group_live,evidence.xwayland_server_live,
            evidence.exclusive_title_ingress_verified,evidence.all_display_clients_attributed)):
        return None
    if (any(not uint(n) for n in (source.nested_process,source.server_epoch,source.owner_revision,
                                  source.xwindow,source.window_seq,source.source_resource,source.commit_id,source.ready_ns,source.surface_epoch,
                                  source.geometry_epoch,source.display_epoch)) or source.xwindow>MAX_U32 or
            (source.nested_process,source.server_epoch,source.owner_revision)!=(evidence.nested_process,evidence.server_epoch,evidence.owner_revision) or
            type(source.xwayland_index) is not int or source.xwayland_index!=evidence.xwayland_index or
            not extent(source.width,source.height) or (source.width,source.height)!=(plan.width,plan.height)):
        return None
    if (any(v is not True for v in (source.same_server,source.owner_title_lineage,source.real_main_base,
            source.exact_current_focus,source.explicit_acquire_release,source.raw_sdr_admitted)) or
            any(v is not False for v in (source.overlay_or_desktop,source.override_or_repeat,source.screenshot_or_generated))):
        return None
    return ScopeMatch(plan.digest,evidence,source)


def current_scope(old, plan, evidence, source):
    return type(old) is ScopeMatch and correlate_scope(plan,evidence,source)==old
