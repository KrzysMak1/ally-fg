"""Inactive single control-owner bridge: live launch + locked preference + external source."""
from dataclasses import dataclass
import select
from launch_owner import LaunchOwner, Candidate
from owner_preferences import CurrentLaunch, OwnerPreferenceReader

MAX_U64 = (1 << 64) - 1


@dataclass(frozen=True)
class SourceStamp:
    # Returned ONLY by the independent compositor-side source owner, after
    # actual SteamGameCapturePolicy selection. This adapter cannot mint it.
    launch: CurrentLaunch
    preference_event: int
    revocation: int
    source_lease: int
    appid: int
    window: int
    surface_epoch: int
    geometry_epoch: int
    display_epoch: int
    width: int
    height: int
    sdr_bgra8: int

    def matches(self, launch, event):
        ids = (self.preference_event,self.revocation,self.source_lease,self.window,
               self.surface_epoch,self.geometry_epoch,self.display_epoch)
        return (type(self.launch) is CurrentLaunch and self.launch == launch and
                self.preference_event == event and self.appid == launch.appid and
                all(type(n) is int and 0 < n < MAX_U64 for n in ids) and
                type(self.appid) is int and type(self.width) is int and type(self.height) is int and
                2 <= self.width <= 1920 and 2 <= self.height <= 1080 and
                type(self.sdr_bgra8) is int and self.sdr_bgra8 == 1)


@dataclass(frozen=True)
class BoundaryStamp:
    candidate: Candidate
    settings_revision: int
    selection: SourceStamp


class SelectionBoundary:
    """Single owner, not a render thread, no production ABI or presentation.

    `port` is an independently trusted compositor control owner. Its
    revoke(reason) must synchronously invalidate source/pending work and
    cancel the prior Stage10 generation before returning True. bind(launch)
    and apply_preference(snapshot) use its own common monotonic C++ event
    sequencer; the latter returns the actual applied event ID, not the
    filesystem revision. Its selection() returns an exact immutable copy
    of the current C++ policy stamp, or None. No implementation here issues
    a verified source lease or sets launch_ownership_verified.
    """
    def __init__(self, launcher, preferences, port):
        if (type(launcher) is not LaunchOwner or type(preferences) is not OwnerPreferenceReader
                or not launcher.owns_current_thread()):
            raise ValueError('exact owner interfaces required')
        self.launcher, self.reader, self.port = launcher, preferences, port
        self._owner = launcher._owner
        self.launch = None
        self.applied = None
        self.preference_event = self.event_watermark = 0
        self.issued = None
        self.busy = self.poisoned = self.closed = False

    def owns_current_thread(self):
        # Join the exact original launch owner; no new token or transfer.
        return self.launcher._owner is self._owner and self._owner.current()

    def _revoke(self, reason):
        if not self.owns_current_thread(): return False
        # Clear local authority before any external cancellation, even if it
        # fails. A failed cancellation never allows replacement work.
        self.issued = self.applied = None
        self.preference_event = 0
        self.launcher.set_master(False)
        try: ok = self.port.revoke(reason) is True
        except Exception: ok = False
        if not ok: self.poisoned = True
        return ok

    def _bind(self, launch):
        if not self.owns_current_thread(): return False
        if launch == self.launch: return True
        if not self._revoke('launch_change'): return False
        self.reader.clear_launch()
        self.launch = None
        try:
            if self.port.bind(launch) is not True: raise ValueError('external launch refused')
            if launch is not None and not self.reader.bind_launch(launch): raise ValueError('reader launch refused')
            self.launch = launch
            return True
        except Exception:
            self._revoke('launch_bind_refused'); self.poisoned = True; return False

    def _registration_pending(self):
        if not self.owns_current_thread(): return True
        # The owner loop must explicitly dispatch/accept candidates before
        # granting further work. A queued connection is a possible switch;
        # do not use old authority until that bounded registration is resolved.
        listener = self.launcher.listener
        if listener is None: return False  # explicit preconnected neutral seam
        p = select.poll()
        p.register(listener, select.POLLIN | select.POLLERR | select.POLLHUP | select.POLLNVAL)
        return bool(p.poll(0))

    def _launch_now(self):
        live = self.launcher.current_launch()
        if live is None: return None
        return CurrentLaunch(live.steam_session,live.launch_epoch,live.app_id)

    def _eligible_preference(self, snapshot):
        return (snapshot.master_enabled is True and snapshot.app_enabled is True and
                snapshot.multiplier == 2 and snapshot.model == 'rife')

    def _refresh(self, lease):
        if not self.owns_current_thread(): return False
        snapshot = lease.snapshot
        if snapshot.launch != self.launch or self._launch_now() != self.launch:
            self._bind(self._launch_now()); return False
        if self.applied == snapshot and not lease.changed: return True
        if not self._revoke('preference_revision'): return False
        try:
            event = self.port.apply_preference(snapshot)
            if type(event) is not int or not self.event_watermark < event < MAX_U64:
                raise ValueError('external preference event refused')
            self.event_watermark = self.preference_event = event
            self.applied = snapshot
            self.launcher.set_master(snapshot.master_enabled)
            if self._launch_now() != self.launch:
                self._bind(self._launch_now()); return False
        except Exception:
            self._revoke('preference_apply_refused'); self.poisoned = True
        # Never use on the same boundary that applied changed preferences.
        # A fresh independent source observation/stamp must follow.
        return False

    def _selection(self):
        if not self.owns_current_thread(): return None
        candidate = self.launcher.current_candidate()
        if candidate is None or self.applied is None or not self._eligible_preference(self.applied):
            return None
        if CurrentLaunch(candidate.launch.steam_session,candidate.launch.launch_epoch,candidate.launch.app_id) != self.launch:
            return None
        token = self.port.selection()
        if type(token) is not SourceStamp or not token.matches(self.launch,self.preference_event): return None
        return BoundaryStamp(candidate,self.applied.revision,token)

    def _boundary(self, expected, action):
        if (self.closed or self.poisoned or self.busy or not self.owns_current_thread()): return None
        self.busy = True
        try:
            if self._registration_pending():
                if self.applied is not None or self.issued is not None: self._revoke('registration_pending')
                return None
            launch = self._launch_now()
            if not self._bind(launch) or launch is None: return None
            with self.reader.lease(launch) as lease:
                if lease is None:
                    if self.applied is not None or self.issued is not None: self._revoke('preference_unavailable')
                    return None
                if not self._refresh(lease): return None
                now = self._selection()
                if self.issued is not None and self.issued != now:
                    self._revoke('source_or_launch_changed'); return None
                if now is None: return None
                if action is None:
                    if self.issued is None: self.issued = now
                    return self.issued
                # An exact issued object is required; external source stamp
                # cannot be presented by an arbitrary caller to mint a grant.
                if expected is not self.issued or expected != now: return None
                if (self._registration_pending() or self._launch_now() != launch or
                        not self.launcher.is_current(now.candidate)):
                    self._revoke('launch_lost_before_use'); return None
                ok = action() is True
                if not self.owns_current_thread(): return None
                # Lock remains held here. No callback result is accepted if
                # exact launch/source was lost during the callback. This is
                # not an undo guarantee, so action must not actually present.
                if (not ok or self._registration_pending() or self._launch_now() != launch or
                        now != self._selection()):
                    self._revoke('boundary_use_invalidated'); return None
                return True
        except Exception:
            if self.owns_current_thread():
                self._revoke('boundary_failed'); self.poisoned = True
            return None
        finally:
            if self.owns_current_thread(): self.busy = False

    def snapshot(self):
        return self._boundary(None,None)

    def use(self, stamp, action):
        if type(stamp) is not BoundaryStamp or not callable(action): return False
        return self._boundary(stamp,action) is True

    def close(self):
        if self.closed or self.busy or not self.owns_current_thread(): return False
        self.closed = True
        ok = self._revoke('owner_close')
        self.reader.clear_launch()
        try: return self.port.bind(None) is True and ok
        except Exception: return False
