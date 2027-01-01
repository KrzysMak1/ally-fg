use super::*;
use std::io::Read;

fn python() -> &'static Path {
    Path::new("/usr/bin/python3")
}
fn fixture() -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/neutral_owner.py")
}
fn read_exact_bounded(fd: &OwnedFd, expected: &[u8]) {
    let cloned = fd.try_clone().unwrap();
    let mut file = std::fs::File::from(cloned);
    let mut buf = vec![0; expected.len()];
    let until = Instant::now() + Duration::from_secs(2);
    let mut offset = 0;
    while offset < buf.len() {
        let remain = until.saturating_duration_since(Instant::now());
        assert!(!remain.is_zero(), "fixture deadline");
        let mut p = libc::pollfd {
            fd: file.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        assert!(unsafe { libc::poll(&mut p, 1, remain.as_millis().max(1) as i32) } > 0);
        let got = file.read(&mut buf[offset..]).unwrap();
        assert!(got > 0, "premature EOF");
        offset += got;
    }
    assert_eq!(buf, expected);
}
fn assert_eof(fd: OwnedFd) {
    let mut p = libc::pollfd {
        fd: fd.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    assert!(
        unsafe { libc::poll(&mut p, 1, 2000) } > 0,
        "descendant kept writer"
    );
    assert_eq!(std::fs::File::from(fd).read(&mut [0]).unwrap(), 0);
}
fn flags(fd: &OwnedFd) -> i32 {
    let f = unsafe { libc::fcntl(fd.as_raw_fd(), libc::F_GETFD) };
    assert!(f >= 0);
    f
}
#[test]
fn actual_spawn_only_two_writers_parent_flags_unchanged() {
    // Deliberately inheritable unrelated descriptor in the test parent;
    // child fixture inspects exact open descriptor set after exec.
    let (stray, _stray_writer) = pipe().unwrap();
    assert_eq!(
        unsafe { libc::fcntl(stray.as_raw_fd(), libc::F_SETFD, 0) },
        0
    );
    let (mut owner, readers) =
        DiagnosticOwner::spawn_neutral(python(), &fixture(), &["normal"]).unwrap();
    assert_eq!(flags(&stray), 0);
    assert_ne!(flags(&readers.result) & libc::FD_CLOEXEC, 0);
    assert_ne!(flags(&readers.receipt) & libc::FD_CLOEXEC, 0);
    read_exact_bounded(&readers.result, b"neutral data");
    read_exact_bounded(&readers.receipt, b"neutral receipt");
    owner.wait_success_unreaped(Duration::from_secs(2)).unwrap();
    assert!(owner.terminate(Duration::from_secs(1)).unwrap().success());
    assert_eof(readers.result);
    assert_eof(readers.receipt);
    assert!(owner.terminate(Duration::from_secs(1)).is_err());
}
#[test]
fn exited_leader_remains_unreaped_until_same_group_descendant_closed() {
    let (mut owner, readers) =
        DiagnosticOwner::spawn_neutral(python(), &fixture(), &["descendant"]).unwrap();
    read_exact_bounded(&readers.result, b"descendant armed");
    owner.wait_success_unreaped(Duration::from_secs(2)).unwrap();
    assert_eq!(owner.observe().unwrap(), Some((libc::CLD_EXITED, 0)));
    let mut p = libc::pollfd {
        fd: readers.receipt.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    assert_eq!(unsafe { libc::poll(&mut p, 1, 20) }, 0);
    assert!(owner.terminate(Duration::from_secs(1)).unwrap().success());
    assert_eof(readers.result);
    assert_eof(readers.receipt);
    assert!(owner.observe().is_err());
}
#[test]
fn cancel_current_neutral_child_even_if_sigterm_ignored() {
    use std::os::unix::process::ExitStatusExt;
    let (mut owner, readers) =
        DiagnosticOwner::spawn_neutral(python(), &fixture(), &["cancel"]).unwrap();
    read_exact_bounded(&readers.result, b"cancel armed");
    assert_eq!(
        owner
            .wait_success_unreaped(Duration::from_millis(20))
            .unwrap_err()
            .kind(),
        io::ErrorKind::TimedOut
    );
    assert!(owner.terminate(Duration::ZERO).is_err());
    let status = owner.terminate(Duration::from_secs(2)).unwrap();
    assert_eq!(status.signal(), Some(libc::SIGKILL));
    assert_eof(readers.result);
    assert_eof(readers.receipt);
}
#[test]
fn spawn_failure_and_nonabsolute_paths_fail_closed() {
    assert!(DiagnosticOwner::spawn_neutral(Path::new("python3"), &fixture(), &[]).is_err());
    assert!(DiagnosticOwner::spawn_neutral(
        Path::new("/nonexistent/ally-neutral-fixture"),
        &fixture(),
        &[]
    )
    .is_err());
}
