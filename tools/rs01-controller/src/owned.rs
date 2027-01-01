//! Neutral end-to-end controller plus exact dual-process owner.
//! Neither this wrapper nor its statuses authorize hardware/presentation.
use super::*;
use ally_rs01_owner::dual::{DualExit, DualOwner, LaunchFailure};
use std::path::Path;
use std::time::Duration;

#[derive(Debug)]
pub struct SessionError {
    pub transport: Option<Error>,
    pub process: Option<io::Error>,
    pub retired: Option<DualExit>,
    pub cleanup: Option<io::Error>,
}
pub struct OwnedNeutralSession {
    controller: Controller,
    owner: DualOwner,
    complete: bool,
}
impl OwnedNeutralSession {
    /// Trusted neutral fixture paths only. No real admission/vendor launch
    /// path and no control of arbitrary existing group IDs.
    pub fn spawn(
        interpreter: &Path,
        native_fixture: &Path,
        supervisor_fixture: &Path,
        native_args: &[&str],
        supervisor_args: &[&str],
        generation: u64,
        expected_report: Hash,
        admission_deadline: u64,
    ) -> std::result::Result<Self, LaunchFailure> {
        let (owner, controller) = DualOwner::spawn_neutral_control(
            interpreter,
            native_fixture,
            supervisor_fixture,
            native_args,
            supervisor_args,
            generation,
            admission_deadline,
            |channels, native| {
                Controller::new(
                    channels.request,
                    channels.cancel,
                    channels.status,
                    channels.result,
                    channels.receipt,
                    native,
                    generation,
                    expected_report,
                    admission_deadline,
                )
                .map_err(|error| io::Error::other(format!("controller preflight: {error:?}")))
            },
        )?;
        Ok(Self {
            controller,
            owner,
            complete: false,
        })
    }
    fn failure(&mut self, transport: Option<Error>, process: Option<io::Error>) -> SessionError {
        self.controller.cancel();
        let cleanup = self.owner.retire(Duration::from_secs(2));
        let (retired, cleanup) = match cleanup {
            Ok(status) => (Some(status), None),
            Err(error) => (None, Some(error)),
        };
        SessionError {
            transport,
            process,
            retired,
            cleanup,
        }
    }
    fn operate<R>(
        &mut self,
        f: impl FnOnce(&mut Controller) -> Result<R>,
    ) -> std::result::Result<R, SessionError> {
        if self.complete {
            return Err(SessionError {
                transport: Some(Error::Busy),
                process: None,
                retired: None,
                cleanup: None,
            });
        }
        match catch_unwind(AssertUnwindSafe(|| f(&mut self.controller))) {
            Ok(Ok(out)) => Ok(out),
            Ok(Err(error)) => Err(self.failure(Some(error), None)),
            Err(panic) => {
                let _ = self.failure(None, None);
                resume_unwind(panic)
            }
        }
    }
    pub fn admit(&mut self, current: impl Fn() -> bool) -> std::result::Result<(), SessionError> {
        self.operate(|c| c.admit(current))
    }
    pub fn exchange(
        &mut self,
        retained: Arc<RetainedPair>,
        reduced_a: &[u8],
        reduced_b: &[u8],
        current: impl Fn(&RetainedPair) -> bool + Sync,
    ) -> std::result::Result<EvidenceDigests, SessionError> {
        self.operate(|c| c.exchange(retained, reduced_a, reduced_b, current))
    }
    pub fn consume<R>(
        &mut self,
        retained: &Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
        use_fields: impl for<'a> FnOnce(RifeInputs<'a>, FrameExtent) -> R,
    ) -> std::result::Result<R, SessionError> {
        self.operate(|c| c.consume(retained, current, use_fields))
    }
    /// Exact transport finish plus both independent leader exits (WNOWAIT)
    /// and retire-before-reap, under the same successful terminal deadline.
    /// This is only neutral process completion, not actual report/hardware
    /// qualification. On any failure still attempt both-group cleanup.
    pub fn finish(
        &mut self,
        deadline: u64,
        current: impl Fn() -> bool,
    ) -> std::result::Result<DualExit, SessionError> {
        self.operate(|c| c.finish(deadline, &current))?;
        let terminal = catch_unwind(AssertUnwindSafe(|| {
            loop {
                let remain = live(deadline, MAX_PAIR_NS, &current)
                    .map_err(|e| io::Error::other(format!("terminal current/deadline: {e:?}")))?;
                match self
                    .owner
                    .wait_success_unreaped(Duration::from_nanos(remain.min(50_000_000)))
                {
                    Ok(()) => break,
                    Err(e) if e.kind() == io::ErrorKind::TimedOut => continue,
                    Err(e) => return Err(e),
                }
            }
            let remain = live(deadline, MAX_PAIR_NS, &current)
                .map_err(|e| io::Error::other(format!("terminal current/deadline: {e:?}")))?;
            let statuses = self.owner.retire(Duration::from_nanos(remain))?;
            if !statuses.native.is_some_and(|s| s.success())
                || !statuses.supervisor.is_some_and(|s| s.success())
            {
                return Err(io::Error::other("neutral group status failed"));
            }
            live(deadline, MAX_PAIR_NS, &current)
                .map_err(|e| io::Error::other(format!("terminal current/deadline: {e:?}")))?;
            Ok(statuses)
        }));
        match terminal {
            Ok(Ok(statuses)) => {
                self.complete = true;
                Ok(statuses)
            }
            Ok(Err(error)) => Err(self.failure(None, Some(error))),
            Err(panic) => {
                let _ = self.failure(None, None);
                resume_unwind(panic)
            }
        }
    }
    /// Invalidate controller first then retire both exact groups. A timeout
    /// retains leases in this session for explicit retry; no detached work.
    pub fn cancel(&mut self, timeout: Duration) -> io::Result<DualExit> {
        if !self.complete {
            self.controller.cancel();
        }
        self.owner.retire(timeout)
    }
    pub fn is_complete(&self) -> bool {
        self.complete
    }
}
impl Drop for OwnedNeutralSession {
    fn drop(&mut self) {
        if !self.complete {
            let _ = self.cancel(Duration::from_millis(500));
        }
    }
}

#[cfg(test)]
mod tests;
