use super::*;
use std::io::Read;
fn fixtures() -> (std::path::PathBuf, std::path::PathBuf) {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests");
    (
        path.join("neutral_native.py"),
        path.join("neutral_supervisor.py"),
    )
}
fn read_line(fd: &OwnedFd) -> String {
    let mut file = std::fs::File::from(fd.try_clone().unwrap());
    let mut bytes = vec![];
    let until = Instant::now() + Duration::from_secs(2);
    while bytes.len() < 128 {
        let remaining = until.saturating_duration_since(Instant::now());
        assert!(!remaining.is_zero());
        let mut p = libc::pollfd {
            fd: file.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        assert!(unsafe { libc::poll(&mut p, 1, remaining.as_millis().max(1) as i32) } > 0);
        let mut byte = [0];
        assert_eq!(file.read(&mut byte).unwrap(), 1);
        bytes.push(byte[0]);
        if byte[0] == b'\n' {
            return String::from_utf8(bytes).unwrap();
        }
    }
    panic!("long fixture line")
}
fn pidfd(line: &str, leader: i32) -> OwnedFd {
    let pair: Vec<i32> = line
        .split_whitespace()
        .map(|s| s.parse().unwrap())
        .collect();
    assert_eq!(pair.len(), 2);
    assert_eq!(pair[1], leader);
    assert_ne!(pair[0], leader);
    assert_eq!(unsafe { libc::getpgid(pair[0]) }, leader);
    let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, pair[0], 0u32) };
    assert!(fd >= 0);
    unsafe { OwnedFd::from_raw_fd(fd as i32) }
}
fn exited(fd: OwnedFd) {
    let mut p = libc::pollfd {
        fd: fd.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    assert!(unsafe { libc::poll(&mut p, 1, 2000) } > 0);
    assert_ne!(p.revents & libc::POLLIN, 0);
}
fn eof(fd: OwnedFd) {
    let mut p = libc::pollfd {
        fd: fd.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    assert!(unsafe { libc::poll(&mut p, 1, 2000) } > 0);
    assert_eq!(std::fs::File::from(fd).read(&mut [0]).unwrap(), 0);
}
#[test]
fn normal_two_child_control_transfer_and_done() {
    let (native, supervisor) = fixtures();
    let (mut owner, readers) = DualOwner::spawn_neutral(
        Path::new("/usr/bin/python3"),
        &native,
        &supervisor,
        &["normal"],
        &["normal"],
    )
    .unwrap();
    assert_ne!(
        owner.native.as_ref().unwrap().pid,
        owner.supervisor.as_ref().unwrap().pid
    );
    assert_eq!(read_line(&readers.result), "native neutral reply\n");
    owner
        .native
        .as_ref()
        .unwrap()
        .wait_success_unreaped(Duration::from_secs(2))
        .unwrap();
    owner
        .supervisor
        .as_ref()
        .unwrap()
        .wait_success_unreaped(Duration::from_secs(2))
        .unwrap();
    assert_eq!(read_line(&readers.receipt), "neutral done\n");
    let ret = owner.retire(Duration::from_secs(2)).unwrap();
    assert!(ret.native.unwrap().success());
    assert!(ret.supervisor.unwrap().success());
    eof(readers.result);
    eof(readers.receipt);
    assert!(owner
        .retire(Duration::from_secs(2))
        .unwrap()
        .native
        .unwrap()
        .success());
}
#[test]
fn failed_supervisor_cannot_orphan_native_group_or_own_reaping() {
    let (native, supervisor) = fixtures();
    let (mut owner, readers) = DualOwner::spawn_neutral(
        Path::new("/usr/bin/python3"),
        &native,
        &supervisor,
        &["descendant"],
        &["failure"],
    )
    .unwrap();
    let n_group = owner.native.as_ref().unwrap();
    let s_group = owner.supervisor.as_ref().unwrap();
    let native_descendant = pidfd(&read_line(&readers.result), n_group.pid);
    let supervisor_descendant = pidfd(&read_line(&readers.result), s_group.pid);
    n_group
        .wait_success_unreaped(Duration::from_secs(2))
        .unwrap();
    assert!(s_group
        .wait_success_unreaped(Duration::from_secs(2))
        .is_err());
    // Still alive and separately owned. Poll on pidfds, not numeric PIDs.
    for fd in [&native_descendant, &supervisor_descendant] {
        let mut p = libc::pollfd {
            fd: fd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        assert_eq!(unsafe { libc::poll(&mut p, 1, 0) }, 0);
    }
    let ret = owner.retire(Duration::from_secs(2)).unwrap();
    assert!(ret.native.unwrap().success());
    assert_eq!(ret.supervisor.unwrap().code(), Some(17));
    exited(native_descendant);
    exited(supervisor_descendant);
    eof(readers.result);
    eof(readers.receipt);
}
#[test]
fn partial_supervisor_spawn_failure_retains_cleanup_result() {
    let (native, supervisor) = fixtures();
    let res = DualOwner::spawn_neutral(
        Path::new("/usr/bin/python3"),
        &native,
        &supervisor,
        &["normal"],
        &["bad\0arg"],
    );
    let mut fail = match res {
        Err(e) => e,
        Ok(_) => panic!("NUL argument accepted"),
    };
    assert_eq!(fail.error.kind(), io::ErrorKind::InvalidInput);
    let ret = fail.retry_cleanup(Duration::from_secs(2)).unwrap();
    assert!(ret.native.is_some());
    assert!(ret.supervisor.is_none());
}

#[test]
fn unexpected_external_reap_never_blocks_independent_cleanup() {
    let (native, supervisor) = fixtures();
    let (mut owner, readers) = DualOwner::spawn_neutral(
        Path::new("/usr/bin/python3"),
        &native,
        &supervisor,
        &["normal"],
        &["normal"],
    )
    .unwrap();
    assert_eq!(read_line(&readers.result), "native neutral reply\n");
    owner
        .supervisor
        .as_ref()
        .unwrap()
        .wait_success_unreaped(Duration::from_secs(2))
        .unwrap();
    // Deliberate invariant violation only in neutral test: another reaper
    // consumed the completed supervisor leader before this owner.
    assert!(owner
        .supervisor
        .as_mut()
        .unwrap()
        .child
        .as_mut()
        .unwrap()
        .wait()
        .unwrap()
        .success());
    let error = owner.retire(Duration::from_secs(2)).unwrap_err();
    assert_eq!(error.raw_os_error(), Some(libc::ECHILD));
    assert!(owner.native.is_none());
    assert!(owner.native_status.unwrap().success());
    assert!(owner.supervisor_status.is_none());
    eof(readers.result);
}
