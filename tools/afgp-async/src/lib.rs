//! Single-worker, bounded asynchronous AFGP bridge. No model fallback.
//! Render thread calls try_submit/poll only; spawn/shutdown/drop off-thread.
use ally_afgp_client::{Reply, WorkerClient, FRAME_BYTES};
use std::process::Command;
use std::sync::{Arc, Condvar, Mutex, TryLockError};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

pub struct Frame {
    pub generation: u64,
    pub id: u64,
    pub deadline: Instant,
    pub pixels: Vec<u8>,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Ticket {
    pub generation: u64,
    pub id: u64,
}
#[derive(Debug)]
pub struct Completion {
    pub ticket: Ticket,
    pub deadline: Instant,
    pub reply: Reply,
}
#[derive(Debug, Eq, PartialEq)]
pub enum SubmitError {
    Busy,
    Closed,
    Invalid,
    Expired,
}
#[derive(Debug)]
pub enum Poll {
    Busy,
    Empty,
    Completed(Completion),
    Failed(Arc<str>),
    Closed,
}

#[derive(Default)]
struct State {
    pending: Option<Frame>,
    completed: Option<Completion>,
    last: Option<Ticket>,
    stop: bool,
    failed: Option<Arc<str>>,
}
struct Shared {
    state: Mutex<State>,
    wake: Condvar,
}
pub struct Dispatcher {
    shared: Arc<Shared>,
    thread: Option<JoinHandle<Result<(), String>>>,
}
impl Dispatcher {
    /// Command and context paths must be trusted by the application owner.
    /// Worker admission occurs on the dedicated thread, not the caller.
    pub fn spawn(mut command: Command, timeout: Duration) -> Result<Self, String> {
        if timeout.is_zero() || timeout > Duration::from_secs(300) {
            return Err("timeout must be in (0,300s]".into());
        }
        let shared = Arc::new(Shared {
            state: Mutex::new(State::default()),
            wake: Condvar::new(),
        });
        let worker_shared = Arc::clone(&shared);
        let thread = thread::Builder::new()
            .name("afgp-dispatch".into())
            .spawn(move || {
                let result = WorkerClient::spawn(&mut command, timeout)
                    .map_err(|e| e.to_string())
                    .and_then(|client| run(&worker_shared, client));
                if let Err(e) = &result {
                    let mut s = worker_shared.state.lock().unwrap();
                    s.failed = Some(Arc::from(e.as_str()));
                    s.pending = None;
                    s.completed = None;
                    s.stop = true;
                }
                result
            })
            .map_err(|e| e.to_string())?;
        Ok(Self {
            shared,
            thread: Some(thread),
        })
    }
    /// At most one pending frame; a successful newer submission replaces it.
    /// Caller supplies owned fixed-size buffer and strictly increasing ID
    /// within a monotonically increasing generation. On rejection ownership
    /// returns to caller. No I/O, waiting or copying pixels on the caller.
    pub fn try_submit(&self, f: Frame) -> Result<Ticket, (SubmitError, Frame)> {
        if f.pixels.len() != FRAME_BYTES || f.pixels.capacity() > FRAME_BYTES {
            return Err((SubmitError::Invalid, f));
        }
        if Instant::now() >= f.deadline {
            return Err((SubmitError::Expired, f));
        }
        let mut s = match self.shared.state.try_lock() {
            Ok(s) => s,
            Err(TryLockError::WouldBlock) => return Err((SubmitError::Busy, f)),
            Err(TryLockError::Poisoned(_)) => return Err((SubmitError::Closed, f)),
        };
        if s.stop {
            return Err((SubmitError::Closed, f));
        }
        let t = Ticket {
            generation: f.generation,
            id: f.id,
        };
        if let Some(last) = s.last {
            if t.generation < last.generation
                || (t.generation == last.generation && t.id <= last.id)
            {
                return Err((SubmitError::Invalid, f));
            }
        }
        let old_output = if s.last.is_some_and(|last| last.generation != t.generation) {
            s.completed.take()
        } else {
            None
        };
        s.last = Some(t);
        let old = s.pending.replace(f);
        drop(s);
        self.shared.wake.notify_one();
        drop(old);
        drop(old_output);
        Ok(t)
    }
    /// Nonblocking single completion mailbox. Completion may precede the
    /// newest queued frame but is never from an already-changed generation.
    /// Caller must match the returned ticket and actual Reply pair to retained
    /// compositor frames and recheck deadline at use; no inferred adjacency.
    pub fn poll(&self) -> Poll {
        let mut s = match self.shared.state.try_lock() {
            Ok(s) => s,
            Err(TryLockError::WouldBlock) => return Poll::Busy,
            Err(TryLockError::Poisoned(_)) => return Poll::Closed,
        };
        if let Some(e) = &s.failed {
            return Poll::Failed(Arc::clone(e));
        }
        if s.stop {
            return Poll::Closed;
        }
        let c = s.completed.take();
        drop(s);
        match c {
            Some(c) if Instant::now() < c.deadline => Poll::Completed(c),
            _ => Poll::Empty,
        }
    }
    /// Off render thread only. Drops pending/results, lets at most one
    /// in-flight bounded request finish, closes EOF and joins the worker.
    pub fn shutdown(mut self) -> Result<(), String> {
        self.stop()
    }
    fn stop(&mut self) -> Result<(), String> {
        {
            let mut s = self.shared.state.lock().unwrap();
            s.stop = true;
            s.pending = None;
            s.completed = None;
        }
        self.shared.wake.notify_one();
        self.thread
            .take()
            .map(|t| {
                t.join()
                    .map_err(|_| "worker thread panic".to_owned())
                    .and_then(|r| r)
            })
            .unwrap_or(Ok(()))
    }
}
impl Drop for Dispatcher {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}
fn run(shared: &Shared, mut client: WorkerClient) -> Result<(), String> {
    loop {
        let f = {
            let mut s = shared.state.lock().unwrap();
            while !s.stop && s.pending.is_none() {
                s = shared.wake.wait(s).unwrap();
            }
            if s.stop {
                break;
            }
            s.pending.take().unwrap()
        };
        if Instant::now() >= f.deadline {
            continue;
        }
        let ticket = Ticket {
            generation: f.generation,
            id: f.id,
        };
        // The WorkerClient validates generation, exact request/current and
        // cached anchor pair, finite FP16 and fixed sizes before committing.
        // Even a late response advances its real worker anchor as appropriate.
        let reply = client
            .request(f.generation, f.id, &f.pixels)
            .map_err(|e| e.to_string())?;
        let mut s = shared.state.lock().unwrap();
        if !s.stop
            && Instant::now() < f.deadline
            && s.last.is_some_and(|last| last.generation == f.generation)
        {
            let old = s.completed.replace(Completion {
                ticket,
                deadline: f.deadline,
                reply,
            });
            drop(s);
            drop(old);
        }
    }
    client.finish().map_err(|e| e.to_string())
}
