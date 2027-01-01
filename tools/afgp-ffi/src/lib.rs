use ally_afgp_async::{Dispatcher, Frame, Poll, SubmitError};
use ally_afgp_client::{Reply, FRAME_BYTES, TEXTURE_BYTES};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::PathBuf;
use std::process::Command;
use std::time::{Duration, Instant};
const OK: i32 = 0;
const EMPTY: i32 = 1;
const BUSY: i32 = 2;
const INVALID: i32 = -1;
const EXPIRED: i32 = -2;
const CLOSED: i32 = -3;
const FAILED: i32 = -4;
const PANIC: i32 = -5;
pub struct Handle {
    dispatcher: Dispatcher,
}
#[repr(C)]
pub struct ResultInfo {
    pub generation: u64,
    pub first_id: u64,
    pub second_id: u64,
    pub remaining_ns: u64,
    pub kind: u32,
    pub texture_bytes: u32,
}
fn boundary(f: impl FnOnce() -> i32) -> i32 {
    catch_unwind(AssertUnwindSafe(f)).unwrap_or(PANIC)
}
fn valid<T>(p: *const T, n: usize) -> bool {
    !p.is_null()
        && (p as usize) % std::mem::align_of::<T>() == 0
        && n.checked_mul(std::mem::size_of::<T>())
            .is_some_and(|bytes| {
                bytes <= isize::MAX as usize && (p as usize).checked_add(bytes).is_some()
            })
}
fn overlap(a: *const u8, an: usize, b: *const u8, bn: usize) -> bool {
    (a as usize) < (b as usize).saturating_add(bn) && (b as usize) < (a as usize).saturating_add(an)
}
unsafe fn path(p: *const u8, n: usize) -> Option<PathBuf> {
    if n == 0 || n > 4096 || !valid(p, n) {
        return None;
    }
    let bytes = std::slice::from_raw_parts(p, n);
    if bytes.contains(&0) {
        return None;
    }
    let path = PathBuf::from(std::str::from_utf8(bytes).ok()?);
    path.is_absolute().then_some(path)
}
fn deadline(ns: u64) -> Option<Instant> {
    let before = Instant::now();
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut time) } != 0 {
        return None;
    }
    let now = u64::try_from(time.tv_sec)
        .ok()?
        .checked_mul(1_000_000_000)?
        .checked_add(u64::try_from(time.tv_nsec).ok()?)?;
    let remaining = ns.checked_sub(now)?;
    if remaining == 0 || remaining > 300_000_000_000 {
        return None;
    }
    before.checked_add(Duration::from_nanos(remaining))
}
#[no_mangle]
pub extern "C" fn ally_afgp_api_version() -> u32 {
    1
}
/// # Safety
/// Caller provides valid memory for each bounded input and a distinct output slot.
#[no_mangle]
pub unsafe extern "C" fn ally_afgp_create(
    p: *const u8,
    pn: usize,
    w: *const u8,
    wn: usize,
    m: *const u8,
    mn: usize,
    trust: u32,
    timeout_ms: u32,
    out: *mut *mut Handle,
) -> i32 {
    boundary(|| {
        if !valid(out, 1) || trust != 1 || !(1..=300_000).contains(&timeout_ms) {
            return INVALID;
        }
        let (Some(python), Some(worker), Some(models)) = (path(p, pn), path(w, wn), path(m, mn))
        else {
            return INVALID;
        };
        if !python.is_file()
            || !worker.is_file()
            || worker.file_name().and_then(|s| s.to_str()) != Some("dualpyr_worker.py")
            || !models.is_dir()
        {
            return INVALID;
        }
        let mut command = Command::new(python);
        command
            .arg("-B")
            .arg(worker)
            .arg("--models")
            .arg(models)
            .arg("--run-trusted-linux-contexts");
        match Dispatcher::spawn(command, Duration::from_millis(timeout_ms.into())) {
            Ok(dispatcher) => {
                out.write(Box::into_raw(Box::new(Handle { dispatcher })));
                OK
            }
            Err(_) => FAILED,
        }
    })
}
/// # Safety
/// Handle is live and frame points to exactly frame_len readable bytes.
#[no_mangle]
pub unsafe extern "C" fn ally_afgp_submit(
    h: *const Handle,
    generation: u64,
    id: u64,
    deadline_ns: u64,
    frame: *const u8,
    n: usize,
) -> i32 {
    boundary(|| {
        if !valid(h, 1) || n != FRAME_BYTES || !valid(frame, n) {
            return INVALID;
        }
        let Some(deadline) = deadline(deadline_ns) else {
            return EXPIRED;
        };
        let pixels = std::slice::from_raw_parts(frame, n).to_vec();
        match (*h).dispatcher.try_submit(Frame {
            generation,
            id,
            deadline,
            pixels,
        }) {
            Ok(_) => OK,
            Err((e, _)) => match e {
                SubmitError::Busy => BUSY,
                SubmitError::Closed => CLOSED,
                SubmitError::Invalid => INVALID,
                SubmitError::Expired => EXPIRED,
            },
        }
    })
}
/// # Safety
/// Handle live; output and texture buffer valid and mutually nonoverlapping.
#[no_mangle]
pub unsafe extern "C" fn ally_afgp_poll(
    h: *const Handle,
    out: *mut ResultInfo,
    textures: *mut u8,
    n: usize,
) -> i32 {
    boundary(|| {
        if !valid(h, 1)
            || !valid(out, 1)
            || n != TEXTURE_BYTES
            || !valid(textures, n)
            || overlap(out.cast(), std::mem::size_of::<ResultInfo>(), textures, n)
        {
            return INVALID;
        }
        match (*h).dispatcher.poll() {
            Poll::Empty => EMPTY,
            Poll::Busy => BUSY,
            Poll::Closed => CLOSED,
            Poll::Failed(_) => FAILED,
            Poll::Completed(c) => {
                let Some(remaining) = c.deadline.checked_duration_since(Instant::now()) else {
                    return EXPIRED;
                };
                if remaining.is_zero() {
                    return EXPIRED;
                }
                let (kind, generation, first_id, second_id, pack) = match c.reply {
                    Reply::Primed {
                        generation,
                        current,
                    } => (2, generation, current, current, None),
                    Reply::Static {
                        generation,
                        previous,
                        current,
                    } => (3, generation, previous, current, None),
                    Reply::Cut {
                        generation,
                        previous,
                        current,
                    } => (4, generation, previous, current, None),
                    Reply::Stale {
                        generation,
                        current,
                    } => (5, generation, current, current, None),
                    Reply::Ready {
                        generation,
                        previous,
                        current,
                        textures,
                    } => (6, generation, previous, current, Some(textures)),
                };
                if generation != c.ticket.generation || second_id != c.ticket.id {
                    return FAILED;
                }
                let texture_bytes = if let Some(pack) = pack {
                    std::ptr::copy_nonoverlapping(
                        pack.as_bytes().as_ptr(),
                        textures,
                        TEXTURE_BYTES,
                    );
                    TEXTURE_BYTES as u32
                } else {
                    0
                };
                out.write(ResultInfo {
                    generation,
                    first_id,
                    second_id,
                    remaining_ns: remaining.as_nanos().min(u64::MAX as u128) as u64,
                    kind,
                    texture_bytes,
                });
                OK
            }
        }
    })
}
/// # Safety
/// Exclusive ownership of live handle; no concurrent calls; consumes it.
#[no_mangle]
pub unsafe extern "C" fn ally_afgp_stop(h: *mut Handle) -> i32 {
    boundary(|| {
        if !valid(h, 1) {
            return INVALID;
        }
        let Handle { dispatcher } = *Box::from_raw(h);
        match dispatcher.shutdown() {
            Ok(()) => OK,
            Err(_) => FAILED,
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn now_ns() -> u64 {
        let mut t = libc::timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        assert_eq!(
            unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) },
            0
        );
        t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64
    }
    #[test]
    fn actual_dispatcher_mock_abi_transfer() {
        let mut command = Command::new("python3");
        command.args([
            "-B",
            concat!(env!("CARGO_MANIFEST_DIR"), "/../afgp-async/tests/mock.py"),
            "normal",
        ]);
        let h = Box::into_raw(Box::new(Handle {
            dispatcher: Dispatcher::spawn(command, Duration::from_secs(2)).unwrap(),
        }));
        let input = vec![0u8; FRAME_BYTES];
        let mut texture = vec![0xaau8; TEXTURE_BYTES];
        let mut info = ResultInfo {
            generation: 0,
            first_id: 0,
            second_id: 0,
            remaining_ns: 0,
            kind: 0,
            texture_bytes: 0,
        };
        assert_eq!(
            unsafe { ally_afgp_submit(h, 1, 1, 0, input.as_ptr(), input.len()) },
            EXPIRED
        );
        assert_eq!(
            unsafe { ally_afgp_poll(h, &mut info, texture.as_mut_ptr(), 1) },
            INVALID
        );
        for id in 1..=3 {
            let end = now_ns() + 2_000_000_000;
            loop {
                let s = unsafe { ally_afgp_submit(h, 1, id, end, input.as_ptr(), input.len()) };
                if s == OK {
                    break;
                }
                assert_eq!(s, BUSY);
                assert!(now_ns() < end);
            }
            loop {
                let s =
                    unsafe { ally_afgp_poll(h, &mut info, texture.as_mut_ptr(), texture.len()) };
                if s == OK {
                    break;
                }
                assert!(s == BUSY || s == EMPTY);
                assert!(now_ns() < end);
                std::thread::sleep(Duration::from_millis(1));
            }
            assert_eq!(info.generation, 1);
            assert_eq!(info.second_id, id);
            assert_eq!(info.first_id, 1);
            assert!(info.remaining_ns > 0);
            assert_eq!(info.kind, [2, 3, 6][id as usize - 1]);
            assert_eq!(
                info.texture_bytes,
                if id == 3 { TEXTURE_BYTES as u32 } else { 0 }
            );
            assert!(texture.iter().all(|&x| x == if id == 3 { 0 } else { 0xaa }));
        }
        assert_eq!(unsafe { ally_afgp_stop(h) }, OK);
    }
}

#[cfg(all(test, target_os = "linux"))]
#[path = "../tests/host_bridge/mod.rs"]
mod host_bridge;
