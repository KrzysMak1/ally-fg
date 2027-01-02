use super::*;
use std::os::fd::{AsFd, FromRawFd};
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

fn pipe() -> (OwnedFd, OwnedFd) {
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe2(fds.as_mut_ptr(), libc::O_CLOEXEC) }, 0);
    unsafe { (OwnedFd::from_raw_fd(fds[0]), OwnedFd::from_raw_fd(fds[1])) }
}
struct FixtureChild(Child);
impl Drop for FixtureChild {
    fn drop(&mut self) {
        if !matches!(self.0.try_wait(), Ok(Some(_))) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}
impl FixtureChild {
    fn success(&mut self) {
        let until = Instant::now() + Duration::from_secs(2);
        loop {
            if let Some(status) = self.0.try_wait().unwrap() {
                assert!(status.success(), "{status}");
                return;
            }
            assert!(Instant::now() < until, "fixture child deadline");
            std::thread::sleep(Duration::from_millis(5));
        }
    }
}
fn fixture_path(name: &str) -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join(name)
}
fn python() -> Command {
    Command::new(std::env::var_os("ALLY_TEST_PYTHON").unwrap_or_else(|| "python3".into()))
}
fn spawn(mode: &str) -> (Controller, FixtureChild, FixtureChild) {
    spawn_mode(mode, false, None)
}
fn spawn_mode(
    mode: &str,
    deferred: bool,
    report_file: Option<&Path>,
) -> (Controller, FixtureChild, FixtureChild) {
    let (nin_r, nin_w) = pipe();
    let (nout_r, nout_w) = pipe();
    let (req_r, req_w) = pipe();
    let (cancel_r, cancel_w) = pipe();
    let (status_r, status_w) = pipe();
    let (rs_r, rs_w) = pipe();
    let (ra_r, ra_w) = pipe();
    let deadline = now().unwrap() + 5_000_000_000;
    let controller = if deferred {
        Controller::new_awaiting_report(
            req_w,
            cancel_w,
            status_r,
            rs_r,
            ra_r,
            [nin_w.as_fd(), nout_r.as_fd()],
            1,
            deadline,
        )
    } else {
        Controller::new(
            req_w,
            cancel_w,
            status_r,
            rs_r,
            ra_r,
            [nin_w.as_fd(), nout_r.as_fd()],
            1,
            [0xaa; 32],
            deadline,
        )
    }
    .unwrap();
    let mut cmd = python();
    cmd.arg(fixture_path("neutral_native.py"))
        .stdin(Stdio::from(nin_r))
        .stdout(Stdio::from(nout_w))
        .stderr(Stdio::null());
    // Native fixture has only private stdin/stdout and null stderr.
    // CI runners may keep unrelated descriptors inheritable; close them
    // on exec in the child only, preserving Rust's exec-error pipe.
    unsafe {
        cmd.pre_exec(|| {
            if libc::syscall(
                libc::SYS_close_range,
                3u32,
                u32::MAX,
                libc::CLOSE_RANGE_CLOEXEC,
            ) != 0
            {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let native = FixtureChild(cmd.spawn().unwrap());
    drop(cmd);
    let inherited = [
        nin_w.as_raw_fd(),
        nout_r.as_raw_fd(),
        req_r.as_raw_fd(),
        cancel_r.as_raw_fd(),
        status_w.as_raw_fd(),
        rs_w.as_raw_fd(),
        ra_w.as_raw_fd(),
    ];
    let mut cmd = python();
    cmd.arg(fixture_path("neutral_supervisor.py"))
        .arg(mode)
        .arg(deadline.to_string())
        .arg("1")
        .args(inherited.iter().map(|fd| fd.to_string()));
    if let Some(path) = report_file {
        cmd.arg(path);
    }
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // Test-only direct child: no descendant or process-group claim. Exact
    // inherited endpoints, no flags changed in the Rust parent.
    unsafe {
        cmd.pre_exec(move || {
            if libc::syscall(
                libc::SYS_close_range,
                3u32,
                u32::MAX,
                libc::CLOSE_RANGE_CLOEXEC,
            ) != 0
            {
                return Err(io::Error::last_os_error());
            }
            for fd in inherited {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    let supervisor = FixtureChild(cmd.spawn().unwrap());
    drop((cmd, nin_w, nout_r, req_r, cancel_r, status_w, rs_w, ra_w));
    (controller, native, supervisor)
}
fn retained(ms: u64) -> Arc<RetainedPair> {
    let key = PairKey {
        generation: 1,
        pair: 1,
        first: 7,
        second: 8,
        width: 641,
        height: 361,
        a_pts: 100,
        b_pts: 105,
        deadline: now().unwrap() + ms * 1_000_000,
    };
    let size = key.width as usize * key.height as usize * 4;
    Arc::new(RetainedPair::new(key, vec![0x31; size].into(), vec![0x72; size].into()).unwrap())
}
fn current(pair: &Arc<RetainedPair>) -> impl Fn(&RetainedPair) -> bool + Sync + '_ {
    move |p| std::ptr::eq(p, pair.as_ref())
}
#[test]
fn actual_python_supervisor_native_rs_ra_and_terminal_rust_controller() {
    // Runner/jobserver may have ambient inheritable descriptors. Reproduce
    // with an owned unrelated pipe; native fixture must inherit only stdio.
    let (stray, _stray_writer) = pipe();
    assert_eq!(
        unsafe { libc::fcntl(stray.as_raw_fd(), libc::F_SETFD, 0) },
        0
    );
    let (mut c, mut native, mut supervisor) = spawn("normal");
    assert_eq!(unsafe { libc::fcntl(stray.as_raw_fd(), libc::F_GETFD) }, 0);
    c.admit(|| true).unwrap();
    let pair = retained(5000);
    let frame = vec![0; FRAME_BYTES];
    let evidence = c
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap();
    assert_eq!(evidence.report, [0xaa; 32]);
    assert_eq!(evidence.profile, [0xbb; 32]);
    c.consume(&pair, current(&pair), |input, extent| {
        assert_eq!(extent.bytes(), 641 * 361 * 4);
        assert!(input.frame_a.iter().all(|&x| x == 0x31));
        assert!(input.frame_b.iter().all(|&x| x == 0x72));
        let mut hash = Sha256::new();
        hash.update(input.flow);
        hash.update(input.mask);
        assert_eq!(Hash::from(hash.finalize()), evidence.fields);
    })
    .unwrap();
    c.finish(now().unwrap() + 5_000_000_000, || true).unwrap();
    assert!(c.is_finished());
    native.success();
    supervisor.success();
}
#[test]
fn matching_sa_without_ra_or_mismatched_sa_cannot_authorize() {
    for mode in ["no_receipt", "status_mismatch", "status_truncate"] {
        let (mut c, _native, _supervisor) = spawn(mode);
        c.admit(|| true).unwrap();
        let pair = retained(if mode == "status_mismatch" {
            5000
        } else {
            1200
        });
        let frame = vec![0; FRAME_BYTES];
        assert!(
            c.exchange(pair.clone(), &frame, &frame, current(&pair))
                .is_err(),
            "{mode}"
        );
        assert!(c.is_poisoned());
        assert!(c
            .consume(&pair, current(&pair), |_, _| panic!("unadmitted fields"))
            .is_err());
    }
}
#[test]
fn terminal_status_trailing_bytes_poison() {
    let (mut c, _native, _supervisor) = spawn("status_trailing");
    c.admit(|| true).unwrap();
    let pair = retained(5000);
    let frame = vec![0; FRAME_BYTES];
    c.exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap();
    c.consume(&pair, current(&pair), |_, _| ()).unwrap();
    assert!(c.finish(now().unwrap() + 2_000_000_000, || true).is_err());
    assert!(c.is_poisoned());
}
#[test]
fn invalid_inputs_or_current_cancel_poison_before_native() {
    for mode in ["nan", "canceled"] {
        let (mut c, _native, _supervisor) = spawn("normal");
        c.admit(|| true).unwrap();
        let pair = retained(5000);
        let mut frame = vec![0; FRAME_BYTES];
        if mode == "nan" {
            frame[..4].copy_from_slice(&f32::NAN.to_le_bytes());
        }
        let current = |_: &RetainedPair| mode != "canceled";
        assert!(c.exchange(pair.clone(), &frame, &frame, current).is_err());
        assert!(c.is_poisoned());
    }
}
#[test]
fn seven_pipe_alias_preflight_no_borrowed_flag_mutation() {
    let (_native_in, native_request) = pipe();
    let (native_response, _native_out) = pipe();
    let (_cancel_r, cancel) = pipe();
    let (status, _status_w) = pipe();
    let (result, _rs_w) = pipe();
    let (receipt, _ra_w) = pipe();
    let dup = native_request.try_clone().unwrap();
    let before = unsafe { libc::fcntl(native_request.as_raw_fd(), libc::F_GETFL) };
    assert!(Controller::new(
        dup,
        cancel,
        status,
        result,
        receipt,
        [native_request.as_fd(), native_response.as_fd()],
        1,
        [0xaa; 32],
        now().unwrap() + 1_000_000_000
    )
    .is_err());
    assert_eq!(
        unsafe { libc::fcntl(native_request.as_raw_fd(), libc::F_GETFL) },
        before
    );
}

#[test]
fn active_request_and_unaccepted_reader_cancel_while_pipe_writer_blocked() {
    let (mut c, _native, _supervisor) = spawn("delay_request");
    c.admit(|| true).unwrap();
    let pair = retained(5000);
    let frame = vec![0; FRAME_BYTES];
    let canceled = AtomicBool::new(false);
    let started = Instant::now();
    std::thread::scope(|scope| {
        scope.spawn(|| {
            std::thread::sleep(Duration::from_millis(50));
            canceled.store(true, Ordering::Release);
        });
        assert!(c
            .exchange(pair.clone(), &frame, &frame, |p| current(&pair)(p)
                && !canceled.load(Ordering::Acquire))
            .is_err());
    });
    assert!(started.elapsed() < Duration::from_secs(1));
    assert!(c.is_poisoned());
}
#[test]
fn two_ordered_pairs_exact_status_chain() {
    let (mut c, mut native, mut supervisor) = spawn("normal");
    c.admit(|| true).unwrap();
    let a = retained(5000);
    let frame = vec![0; FRAME_BYTES];
    c.exchange(a.clone(), &frame, &frame, current(&a)).unwrap();
    c.consume(&a, current(&a), |_, _| ()).unwrap();
    let mut k = a.key();
    k.pair = 2;
    k.first = 8;
    k.second = 9;
    k.a_pts = 105;
    k.b_pts = 110;
    k.deadline = now().unwrap() + 5_000_000_000;
    let size = k.width as usize * k.height as usize * 4;
    let b =
        Arc::new(RetainedPair::new(k, vec![0x72; size].into(), vec![0x41; size].into()).unwrap());
    c.exchange(b.clone(), &frame, &frame, current(&b)).unwrap();
    c.consume(&b, current(&b), |_, _| ()).unwrap();
    c.finish(now().unwrap() + 5_000_000_000, || true).unwrap();
    native.success();
    supervisor.success();
}

#[test]
fn actual_deferred_report_matches_independent_neutral_record() {
    let (mut controller, mut native, mut supervisor) = spawn_mode("normal", true, None);
    controller
        .admit_independent(|| true, || Ok([0xaa; 32]))
        .unwrap();
    let pair = retained(1000);
    let frame = vec![0; FRAME_BYTES];
    controller
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap();
    controller
        .consume(&pair, current(&pair), |_, _| ())
        .unwrap();
    controller
        .finish(now().unwrap() + 1_000_000_000, || true)
        .unwrap();
    native.success();
    supervisor.success();
}
#[test]
fn deferred_report_mismatch_and_pinned_api_fail_closed() {
    let (mut controller, _native, _supervisor) = spawn_mode("normal", true, None);
    assert!(matches!(
        controller.admit_independent(|| true, || Ok([0xbb; 32])),
        Err(Error::Mismatch)
    ));
    assert!(controller.is_poisoned());
    let (mut controller, _native, _supervisor) = spawn_mode("normal", true, None);
    assert!(controller.admit(|| true).is_err());
    assert!(controller.is_poisoned());
}

#[test]
fn actual_deferred_report_from_separate_fresh_neutral_file() {
    use std::fs;
    struct Remove(std::path::PathBuf);
    impl Drop for Remove {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let dir = Remove(std::env::temp_dir().join(format!(
        "ally-report-{}-{}",
        std::process::id(),
        now().unwrap()
    )));
    fs::create_dir(&dir.0).unwrap();
    let path = dir.0.join("report.json");
    assert!(!path.exists());
    let (mut controller, mut native, mut supervisor) =
        spawn_mode("independent_report", true, Some(&path));
    controller.admit_independent(||true,||{
        let raw=fs::read(&path)?;
        assert_eq!(raw,b"{\"deviceStat\":[{\"name\":\"all\",\"nodeNum\":1},{\"name\":\"NPU\",\"nodeNum\":1}]}\n");
        Ok(Sha256::digest(&raw).into())
    }).unwrap();
    let pair = retained(1000);
    let frame = vec![0; FRAME_BYTES];
    controller
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap();
    controller
        .consume(&pair, current(&pair), |_, _| ())
        .unwrap();
    controller
        .finish(now().unwrap() + 1_000_000_000, || true)
        .unwrap();
    native.success();
    supervisor.success();
}
#[test]
fn deferred_missing_report_and_current_lost_during_independent_read_poison() {
    let (mut controller, _native, _supervisor) = spawn_mode("normal", true, None);
    assert!(matches!(
        controller.admit_independent(|| true, || Ok(ZERO)),
        Err(Error::Invalid)
    ));
    assert!(controller.is_poisoned());
    let (mut controller, _native, _supervisor) = spawn_mode("normal", true, None);
    let valid = AtomicBool::new(true);
    let result = controller.admit_independent(
        || valid.load(Ordering::Acquire),
        || {
            valid.store(false, Ordering::Release);
            Ok([0xaa; 32])
        },
    );
    assert!(matches!(result, Err(Error::Canceled)));
    assert!(controller.is_poisoned());
}
