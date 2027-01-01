use super::*;
use std::os::unix::process::ExitStatusExt;
use std::time::Instant;

fn python_path() -> std::path::PathBuf {
    if let Some(path) = std::env::var_os("ALLY_TEST_PYTHON") {
        let path = std::path::PathBuf::from(path);
        assert!(
            path.is_absolute(),
            "ALLY_TEST_PYTHON absolute for owned test"
        );
        return path;
    }
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            let path = dir.join("python3");
            if path.is_absolute() && path.is_file() {
                return path;
            }
        }
    }
    panic!("Python not available")
}
fn fixture(name: &str) -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join(name)
}
fn launch(native_mode: &str, supervisor_mode: &str) -> OwnedNeutralSession {
    launch_args(&[native_mode], supervisor_mode)
}
fn launch_args(native_args: &[&str], supervisor_mode: &str) -> OwnedNeutralSession {
    let deps = std::env::var("PYTHONPATH").unwrap_or_default();
    OwnedNeutralSession::spawn(
        &python_path(),
        &fixture("neutral_native.py"),
        &fixture("neutral_supervisor.py"),
        native_args,
        &[supervisor_mode, "--dual-owner", &deps],
        1,
        [0xaa; 32],
        now().unwrap() + 5_000_000_000,
    )
    .unwrap()
}
fn pair(ms: u64) -> Arc<RetainedPair> {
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
fn actual_owned_seven_pipe_cross_language_terminal_both_groups_success() {
    let mut session = launch("normal", "normal");
    session.admit(|| true).unwrap();
    let pair = pair(5000);
    let frame = vec![0; FRAME_BYTES];
    let evidence = session
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap();
    session
        .consume(&pair, current(&pair), |input, _| {
            let mut hash = Sha256::new();
            hash.update(input.flow);
            hash.update(input.mask);
            assert_eq!(Hash::from(hash.finalize()), evidence.fields);
        })
        .unwrap();
    let exit = session
        .finish(now().unwrap() + 5_000_000_000, || true)
        .unwrap();
    assert!(exit.native.unwrap().success());
    assert!(exit.supervisor.unwrap().success());
    assert!(session.is_complete());
}
#[test]
fn active_native_stall_and_orphan_descendant_cancel_retires_both_groups() {
    use std::os::fd::FromRawFd;
    use std::os::unix::fs::DirBuilderExt;
    use std::sync::Mutex;
    struct Temp(std::path::PathBuf);
    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }
    for mode in ["stall", "stall_descendant"] {
        let base = std::env::temp_dir();
        let dir = (0..100)
            .find_map(|i| {
                let p = base.join(format!(
                    "ally-owned-stall-{}-{}-{i}",
                    std::process::id(),
                    now().unwrap()
                ));
                match std::fs::DirBuilder::new().mode(0o700).create(&p) {
                    Ok(()) => Some(Temp(p)),
                    Err(e) if e.kind() == io::ErrorKind::AlreadyExists => None,
                    Err(e) => panic!("test directory: {e}"),
                }
            })
            .expect("unique test directory");
        let marker = dir.0.join("armed");
        let mut session = launch_args(&[mode, marker.to_str().unwrap()], "normal");
        session.admit(|| true).unwrap();
        let pair = pair(5000);
        let frame = vec![0; FRAME_BYTES];
        let canceled = AtomicBool::new(false);
        let pidfd = Mutex::new(None);
        let started = Instant::now();
        let error = std::thread::scope(|scope| {
            scope.spawn(|| {
                let until = Instant::now() + Duration::from_secs(2);
                loop {
                    if let Ok(text) = std::fs::read_to_string(&marker) {
                        let ids: Vec<i32> = text
                            .split_whitespace()
                            .filter_map(|s| s.parse().ok())
                            .collect();
                        if ids.len() == 2 && text.ends_with('\n') {
                            if mode == "stall_descendant" {
                                assert_ne!(ids[0], ids[1]);
                            } else {
                                assert_eq!(ids[0], ids[1]);
                            }
                            assert_eq!(unsafe { libc::getpgid(ids[0]) }, ids[1]);
                            let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, ids[0], 0u32) };
                            assert!(fd >= 0);
                            let fd = unsafe { OwnedFd::from_raw_fd(fd as i32) };
                            let mut p = libc::pollfd {
                                fd: fd.as_raw_fd(),
                                events: libc::POLLIN,
                                revents: 0,
                            };
                            assert_eq!(unsafe { libc::poll(&mut p, 1, 0) }, 0);
                            *pidfd.lock().unwrap() = Some(fd);
                            break;
                        }
                    }
                    assert!(Instant::now() < until, "native fixture never armed");
                    std::thread::sleep(Duration::from_millis(5));
                }
                canceled.store(true, Ordering::Release);
            });
            session
                .exchange(pair.clone(), &frame, &frame, |p| {
                    current(&pair)(p) && !canceled.load(Ordering::Acquire)
                })
                .unwrap_err()
        });
        let exits = error.retired.expect("both direct groups retired");
        if mode == "stall" {
            assert_eq!(exits.native.unwrap().signal(), Some(libc::SIGKILL));
        } else {
            assert!(exits.native.unwrap().success());
        }
        assert!(exits.supervisor.is_some());
        assert!(error.cleanup.is_none());
        let fd = pidfd.into_inner().unwrap().unwrap();
        let mut p = libc::pollfd {
            fd: fd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        assert!(unsafe { libc::poll(&mut p, 1, 2000) } > 0);
        assert_ne!(p.revents & libc::POLLIN, 0);
        assert!(started.elapsed() < Duration::from_secs(2));
        assert!(!session.is_complete());
    }
}
#[test]
fn rejected_status_after_ra_retires_both_groups_no_consumer() {
    let mut session = launch("normal", "status_mismatch");
    session.admit(|| true).unwrap();
    let pair = pair(5000);
    let frame = vec![0; FRAME_BYTES];
    let error = session
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap_err();
    let exits = error.retired.expect("both groups retired");
    assert!(exits.native.is_some() && exits.supervisor.is_some());
    assert!(error.cleanup.is_none());
    assert!(!session.is_complete());
    assert!(session
        .consume(&pair, current(&pair), |_, _| panic!("unadmitted fields"))
        .is_err());
}
#[test]
fn owner_partial_spawn_failure_reaps_exact_native_group() {
    let deps = std::env::var("PYTHONPATH").unwrap_or_default();
    let error = OwnedNeutralSession::spawn(
        &python_path(),
        &fixture("neutral_native.py"),
        &fixture("neutral_supervisor.py"),
        &["normal"],
        &["bad\0arg", "--dual-owner", &deps],
        1,
        [0xaa; 32],
        now().unwrap() + 5_000_000_000,
    );
    let mut error = match error {
        Err(e) => e,
        Ok(_) => panic!("bad fixture args"),
    };
    let exits = error.retry_cleanup(Duration::from_secs(2)).unwrap();
    assert!(exits.native.is_some());
    assert!(exits.supervisor.is_none());
}

#[test]
fn complete_terminal_wire_does_not_replace_both_successful_process_exits() {
    for (native_mode, supervisor_mode, expected) in [
        ("terminal_fail", "normal", 19),
        ("normal", "terminal_fail", 17),
    ] {
        let mut session = launch(native_mode, supervisor_mode);
        session.admit(|| true).unwrap();
        let pair = pair(5000);
        let frame = vec![0; FRAME_BYTES];
        session
            .exchange(pair.clone(), &frame, &frame, current(&pair))
            .unwrap();
        session.consume(&pair, current(&pair), |_, _| ()).unwrap();
        let error = session
            .finish(now().unwrap() + 5_000_000_000, || true)
            .unwrap_err();
        assert!(error.process.is_some());
        let exits = error.retired.expect("both groups retired");
        if expected == 19 {
            assert_eq!(exits.native.unwrap().code(), Some(expected));
        } else {
            assert_eq!(exits.supervisor.unwrap().code(), Some(expected));
        }
        assert!(!session.is_complete());
    }
}
#[test]
fn supervisor_crash_after_complete_tentative_result_retires_native() {
    let mut session = launch("normal", "crash_before_receipt");
    session.admit(|| true).unwrap();
    let pair = pair(5000);
    let frame = vec![0; FRAME_BYTES];
    let error = session
        .exchange(pair.clone(), &frame, &frame, current(&pair))
        .unwrap_err();
    let exits = error.retired.expect("both groups retired");
    assert_eq!(exits.supervisor.unwrap().code(), Some(17));
    assert!(exits.native.is_some());
    assert!(!session.is_complete());
}

#[test]
fn controller_preflight_failure_spawns_neither_child() {
    let deps = std::env::var("PYTHONPATH").unwrap_or_default();
    let result = OwnedNeutralSession::spawn(
        &python_path(),
        &fixture("neutral_native.py"),
        &fixture("neutral_supervisor.py"),
        &["normal"],
        &["normal", "--dual-owner", &deps],
        1,
        [0; 32],
        now().unwrap() + 5_000_000_000,
    );
    let mut error = match result {
        Err(e) => e,
        Ok(_) => panic!("empty report accepted"),
    };
    let exits = error.retry_cleanup(Duration::from_secs(2)).unwrap();
    assert!(exits.native.is_none() && exits.supervisor.is_none());
}
