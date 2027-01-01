use ally_afgp_async::*;
use ally_afgp_client::{Reply, FRAME_BYTES};
use std::process::Command;
use std::thread;
use std::time::{Duration, Instant};
fn start(mode: &str) -> Dispatcher {
    let mut c = Command::new("python3");
    c.args([
        "-B",
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/mock.py"),
        mode,
    ]);
    Dispatcher::spawn(c, Duration::from_secs(2)).unwrap()
}
fn submit(d: &Dispatcher, g: u64, i: u64, ms: u64) -> Ticket {
    let mut frame = Frame {
        generation: g,
        id: i,
        deadline: Instant::now() + Duration::from_millis(ms),
        pixels: vec![0; FRAME_BYTES],
    };
    let end = Instant::now() + Duration::from_secs(1);
    loop {
        match d.try_submit(frame) {
            Ok(t) => return t,
            Err((SubmitError::Busy, f)) => {
                frame = f;
                assert!(Instant::now() < end);
                thread::yield_now();
            }
            Err((e, _)) => panic!("{e:?}"),
        }
    }
}
fn result(d: &Dispatcher) -> Completion {
    let end = Instant::now() + Duration::from_secs(3);
    loop {
        match d.poll() {
            Poll::Completed(c) => return c,
            Poll::Empty | Poll::Busy => {
                assert!(Instant::now() < end);
                thread::sleep(Duration::from_millis(2));
            }
            other => panic!("{other:?}"),
        }
    }
}
#[test]
fn anchor_static_and_ready_exact_ticket() {
    let d = start("normal");
    let t = submit(&d, 1, 1, 1000);
    let r = result(&d);
    assert_eq!(r.ticket, t);
    assert!(matches!(r.reply, Reply::Primed { .. }));
    let t = submit(&d, 1, 2, 1000);
    let r = result(&d);
    assert_eq!(r.ticket, t);
    assert!(matches!(
        r.reply,
        Reply::Static {
            previous: 1,
            current: 2,
            ..
        }
    ));
    let t = submit(&d, 1, 3, 1000);
    let r = result(&d);
    assert_eq!(r.ticket, t);
    assert!(matches!(
        r.reply,
        Reply::Ready {
            previous: 1,
            current: 3,
            ..
        }
    ));
    d.shutdown().unwrap();
}
#[test]
fn late_and_old_generation_are_discarded() {
    let d = start("slow");
    submit(&d, 1, 1, 30);
    thread::sleep(Duration::from_millis(50));
    let t = submit(&d, 2, 1, 1000);
    let r = result(&d);
    assert_eq!(r.ticket, t);
    assert!(matches!(r.reply, Reply::Primed { generation: 2, .. }));
    d.shutdown().unwrap();
}
#[test]
fn latest_pending_replaces_older_pending() {
    let d = start("slow");
    submit(&d, 1, 1, 1000);
    thread::sleep(Duration::from_millis(30));
    submit(&d, 1, 2, 1000);
    let t = submit(&d, 1, 3, 1000);
    let r = result(&d);
    let r = if r.ticket == t { r } else { result(&d) };
    assert_eq!(r.ticket, t);
    assert!(matches!(
        r.reply,
        Reply::Ready {
            previous: 1,
            current: 3,
            ..
        }
    ));
    d.shutdown().unwrap();
}
#[test]
fn fatal_invalidates_pending() {
    let d = start("fatal");
    submit(&d, 1, 1, 1000);
    result(&d);
    submit(&d, 1, 2, 1000);
    thread::sleep(Duration::from_millis(30));
    submit(&d, 1, 3, 1000);
    let end = Instant::now() + Duration::from_secs(3);
    loop {
        match d.poll() {
            Poll::Failed(_) => break,
            Poll::Empty | Poll::Busy => {
                assert!(Instant::now() < end);
                thread::sleep(Duration::from_millis(2));
            }
            x => panic!("{x:?}"),
        }
    }
    assert!(d.shutdown().is_err());
}

#[test]
fn rejects_bad_and_nonmonotonic_frames_and_expired_ticket() {
    let d = start("normal");
    let t = submit(&d, 2, 1, 1000);
    assert_eq!(result(&d).ticket, t);
    for (generation, id) in [(2, 1), (1, 10)] {
        let f = Frame {
            generation,
            id,
            deadline: Instant::now() + Duration::from_secs(1),
            pixels: vec![0; FRAME_BYTES],
        };
        assert!(matches!(d.try_submit(f), Err((SubmitError::Invalid, _))));
    }
    let f = Frame {
        generation: 2,
        id: 2,
        deadline: Instant::now(),
        pixels: vec![0; FRAME_BYTES],
    };
    assert!(matches!(d.try_submit(f), Err((SubmitError::Expired, _))));
    d.shutdown().unwrap();
}

#[test]
fn shutdown_during_bounded_request_does_not_wait_for_stalled_child() {
    let mut c = Command::new("python3");
    c.args([
        "-B",
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/mock.py"),
        "stall",
    ]);
    let d = Dispatcher::spawn(c, Duration::from_millis(200)).unwrap();
    submit(&d, 1, 1, 1000);
    thread::sleep(Duration::from_millis(50));
    let before = Instant::now();
    assert!(d.shutdown().is_err());
    assert!(before.elapsed() < Duration::from_secs(2));
}
