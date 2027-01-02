use super::*;
use std::io::Write;
use std::os::fd::{AsFd, FromRawFd};
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::Duration;

fn pipe() -> (OwnedFd, OwnedFd) {
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe2(fds.as_mut_ptr(), libc::O_CLOEXEC) }, 0);
    unsafe { (OwnedFd::from_raw_fd(fds[0]), OwnedFd::from_raw_fd(fds[1])) }
}
fn now() -> u64 {
    monotonic_ns().unwrap()
}
fn key(ms: u64) -> PairKey {
    PairKey {
        generation: 1,
        pair: 1,
        first: 7,
        second: 8,
        width: 641,
        height: 361,
        a_pts: 100,
        b_pts: 105,
        deadline: now() + ms * 1_000_000,
    }
}
fn retained(k: PairKey) -> Arc<RetainedPair> {
    let size = k.geometry().unwrap().bytes();
    Arc::new(RetainedPair::new(k, vec![0x31; size].into(), vec![0x72; size].into()).unwrap())
}
fn payload() -> Vec<u8> {
    // Neutral known model-pixel fields and sigmoid A weight, not inference.
    let mut bytes = vec![0; PAYLOAD_BYTES];
    for pixel in bytes[..RIFE_FLOW_BYTES].chunks_exact_mut(16) {
        for (i, value) in [1.0f32, -2.0, 3.0, -4.0].iter().enumerate() {
            pixel[i * 4..(i + 1) * 4].copy_from_slice(&value.to_le_bytes());
        }
    }
    for pixel in bytes[RIFE_FLOW_BYTES..].chunks_exact_mut(4) {
        pixel.copy_from_slice(&0.25f32.to_le_bytes());
    }
    bytes
}
fn evidence(bytes: &[u8]) -> EvidenceDigests {
    EvidenceDigests {
        model: PINNED_MODEL,
        report: [0xaa; 32],
        profile: [0xbb; 32],
        fields: Sha256::digest(bytes).into(),
    }
}
fn header(k: PairKey, e: EvidenceDigests) -> [u8; HEADER_BYTES] {
    let mut h = [0; HEADER_BYTES];
    h[..4].copy_from_slice(b"RS01");
    h[4..6].copy_from_slice(&1u16.to_le_bytes());
    h[8..12].copy_from_slice(&(PAYLOAD_BYTES as u32).to_le_bytes());
    for (offset, n) in [
        (12, k.generation),
        (20, k.pair),
        (28, k.first),
        (36, k.second),
        (52, k.a_pts),
        (60, k.b_pts),
        (68, k.midpoint()),
        (76, k.deadline),
    ] {
        h[offset..offset + 8].copy_from_slice(&n.to_le_bytes());
    }
    h[44..48].copy_from_slice(&k.width.to_le_bytes());
    h[48..52].copy_from_slice(&k.height.to_le_bytes());
    for (offset, hash) in [
        (84, e.model),
        (116, e.report),
        (148, e.profile),
        (180, e.fields),
    ] {
        h[offset..offset + 32].copy_from_slice(&hash);
    }
    h
}
fn receipt_header(k: PairKey, e: EvidenceDigests) -> [u8; HEADER_BYTES] {
    // Neutral trusted-writer fixture, independently generated from original
    // pair/known fields; no staged receiver bytes or receipt mint API.
    let mut h = header(k, e);
    h[..4].copy_from_slice(b"RA01");
    h[8..12].copy_from_slice(&0u32.to_le_bytes());
    h
}
fn send_receipt(tx: OwnedFd, h: &[u8]) {
    let mut file = std::fs::File::from(tx);
    // Exact 212 bytes is below Linux PIPE_BUF. Partial-write tests
    // deliberately send fewer bytes and close the channel.
    assert_eq!(file.write(h).unwrap(), h.len());
}
fn current(r: &Arc<RetainedPair>) -> impl Fn(&RetainedPair) -> bool + '_ {
    move |pair| std::ptr::eq(pair, r.as_ref())
}
fn writer(tx: OwnedFd, h: Vec<u8>, p: Vec<u8>) -> thread::JoinHandle<io::Result<()>> {
    thread::spawn(move || {
        let mut f = std::fs::File::from(tx);
        for chunk in h.chunks(7).chain(p.chunks(8191)) {
            f.write_all(chunk)?;
        }
        Ok(())
    })
}
fn assert_unusable(r: &mut Receiver, pair: &Arc<RetainedPair>) {
    assert!(r
        .with_diagnostic_renderer_input(pair, current(pair), |_, _| panic!(
            "unaccepted fields exposed"
        ))
        .is_err());
}
fn stage_fixture(k: PairKey) -> (Receiver, Arc<RetainedPair>, EvidenceDigests, OwnedFd) {
    let pair = retained(k);
    let bytes = payload();
    let digests = evidence(&bytes);
    let (rx, tx) = pipe();
    let (ra_rx, ra_tx) = pipe();
    let child = writer(tx, header(k, digests).to_vec(), bytes);
    let mut receiver = Receiver::new(rx, ra_rx, &[], 1, digests.report).unwrap();
    receiver.stage(pair.clone(), current(&pair)).unwrap();
    child.join().unwrap().unwrap();
    (receiver, pair, digests, ra_tx)
}
fn hex(hash: &Hash) -> String {
    hash.iter().map(|b| format!("{b:02x}")).collect()
}

#[test]
fn actual_private_pipes_wait_for_separate_receipt_then_typed_fields_once() {
    let k = key(3000);
    let pair = retained(k);
    let bytes = payload();
    let digests = evidence(&bytes);
    // Independent Python struct.pack / hashlib oracle for this fixture.
    assert_eq!(
        hex(&digests.fields),
        "0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc"
    );
    let (rx, tx) = pipe();
    let (ra_rx, ra_tx) = pipe();
    let child = thread::spawn(move || {
        let mut f = std::fs::File::from(tx);
        for chunk in header(k, digests).chunks(11).chain(bytes.chunks(4093)) {
            f.write_all(chunk).unwrap();
        }
        // Exactly the normative ordering: receipt after complete data write.
        send_receipt(ra_tx, &receipt_header(k, digests));
    });
    let mut r = Receiver::new(rx, ra_rx, &[], 1, digests.report).unwrap();
    r.stage(pair.clone(), current(&pair)).unwrap();
    assert!(matches!(
        r.stage(pair.clone(), current(&pair)),
        Err(Error::Busy)
    ));
    assert!(matches!(
        r.with_diagnostic_renderer_input(&pair, current(&pair), |_, _| panic!("RA01 not accepted")),
        Err(Error::MissingReceipt)
    ));
    r.accept_receipt(&pair, current(&pair)).unwrap();
    let count = r
        .with_diagnostic_renderer_input(&pair, current(&pair), |input, extent| {
            assert_eq!(extent.bytes(), 641 * 361 * 4);
            assert!(input.frame_a.iter().all(|&x| x == 0x31));
            assert!(input.frame_b.iter().all(|&x| x == 0x72));
            assert_eq!(input.flow.len(), RIFE_FLOW_BYTES);
            assert_eq!(input.mask.len(), RIFE_MASK_BYTES);
            for texel in input.flow.chunks_exact(16) {
                for (lane, expected) in texel.chunks_exact(4).zip([1.0f32, -2.0, 3.0, -4.0]) {
                    assert_eq!(f32::from_le_bytes(lane.try_into().unwrap()), expected);
                }
            }
            assert!(input
                .mask
                .chunks_exact(4)
                .all(|p| f32::from_le_bytes(p.try_into().unwrap()) == 0.25));
            384 * 256
        })
        .unwrap();
    assert_eq!(count, 98_304);
    assert_unusable(&mut r, &pair);
    child.join().unwrap();
}

#[test]
fn malformed_header_before_payload_allocation_poisoned() {
    let bytes = payload();
    let digests = evidence(&bytes);
    for offset in [0, 4, 6, 8, 12, 20, 28, 36, 44, 48, 52, 60, 68, 76, 84, 116] {
        let k = key(1000);
        let pair = retained(k);
        let mut h = header(k, digests);
        h[offset] ^= 1;
        let (rx, tx) = pipe();
        let (ra_rx, _ra_tx) = pipe();
        let child = writer(tx, h.to_vec(), Vec::new());
        let mut r = Receiver::new(rx, ra_rx, &[], 1, digests.report).unwrap();
        assert!(
            matches!(
                r.stage(pair.clone(), current(&pair)),
                Err(Error::InvalidHeader | Error::StalePair | Error::EvidenceMismatch)
            ),
            "offset {offset}"
        );
        assert!(r.is_poisoned());
        assert_unusable(&mut r, &pair);
        child.join().unwrap().unwrap();
    }
}

#[test]
fn malformed_or_changed_fields_never_exposed() {
    for case in 0..5 {
        let k = key(2000);
        let pair = retained(k);
        let mut bytes = payload();
        let original = evidence(&bytes);
        match case {
            0 => bytes[0] ^= 1,
            1 => bytes[0..4].copy_from_slice(&f32::NAN.to_le_bytes()),
            2 => bytes[4..8].copy_from_slice(&256.0f32.to_le_bytes()),
            3 => bytes[0..4].copy_from_slice(&384.0f32.to_le_bytes()),
            _ => bytes[RIFE_FLOW_BYTES..RIFE_FLOW_BYTES + 4]
                .copy_from_slice(&(-0.1f32).to_le_bytes()),
        }
        let digests = if case == 0 {
            original
        } else {
            evidence(&bytes)
        };
        let (rx, tx) = pipe();
        let (ra_rx, _ra_tx) = pipe();
        let child = writer(tx, header(k, digests).to_vec(), bytes);
        let mut r = Receiver::new(rx, ra_rx, &[], 1, digests.report).unwrap();
        assert!(matches!(
            r.stage(pair.clone(), current(&pair)),
            Err(Error::InvalidFields | Error::EvidenceMismatch)
        ));
        assert!(r.is_poisoned());
        assert_unusable(&mut r, &pair);
        child.join().unwrap().unwrap();
    }
}

#[test]
fn incomplete_header_and_payload_close_stream() {
    for partial_header in [true, false] {
        let k = key(2000);
        let pair = retained(k);
        let bytes = payload();
        let digests = evidence(&bytes);
        let h = header(k, digests);
        let (rx, tx) = pipe();
        let (ra_rx, _ra_tx) = pipe();
        let child = if partial_header {
            writer(tx, h[..20].to_vec(), Vec::new())
        } else {
            writer(tx, h.to_vec(), bytes[..12345].to_vec())
        };
        let mut r = Receiver::new(rx, ra_rx, &[], 1, digests.report).unwrap();
        assert!(matches!(
            r.stage(pair.clone(), current(&pair)),
            Err(Error::Incomplete)
        ));
        assert!(r.is_poisoned());
        assert_unusable(&mut r, &pair);
        child.join().unwrap().unwrap();
    }
}

#[test]
fn cancellation_and_timeout_without_blocking_writer() {
    for cancel in [true, false] {
        let k = key(if cancel { 1000 } else { 30 });
        let pair = retained(k);
        let (rx, _still_open_tx) = pipe();
        let (ra_rx, _ra_tx) = pipe();
        let mut r = Receiver::new(rx, ra_rx, &[], 1, [0xaa; 32]).unwrap();
        let live = Arc::new(AtomicBool::new(true));
        let flag = live.clone();
        let thread = thread::spawn(move || {
            if cancel {
                thread::sleep(Duration::from_millis(20));
                flag.store(false, Ordering::Release);
            }
        });
        let start = now();
        let err = r
            .stage(pair.clone(), |p| {
                std::ptr::eq(p, pair.as_ref()) && live.load(Ordering::Acquire)
            })
            .unwrap_err();
        assert!(if cancel {
            matches!(err, Error::Canceled)
        } else {
            matches!(err, Error::Timeout)
        });
        assert!(now() - start < 500_000_000);
        thread.join().unwrap();
        assert!(r.is_poisoned());
        assert_unusable(&mut r, &pair);
    }
}

#[test]
fn wrong_receipt_identity_digest_flags_or_current_pair_poisoned() {
    for case in 0..13 {
        let k = key(3000);
        let (mut r, pair, digests, receipt_tx) = stage_fixture(k);
        let mut receipt = receipt_header(k, digests);
        let other = if case == 12 {
            retained(k)
        } else {
            pair.clone()
        };
        let offset = [0, 4, 6, 8, 12, 20, 36, 68, 84, 116, 148, 180, 0][case];
        if case < 12 {
            receipt[offset] ^= 1;
        }
        send_receipt(receipt_tx, &receipt);
        assert!(r.accept_receipt(&other, current(&other)).is_err());
        assert!(r.is_poisoned());
        assert_unusable(&mut r, &pair);
    }
}

#[test]
fn partial_late_receipt_late_use_and_cancel_after_full_write() {
    for case in 0..5 {
        let k = key(500);
        let (mut r, pair, digests, receipt_tx) = stage_fixture(k);
        let receipt = receipt_header(k, digests);
        match case {
            0 => {
                send_receipt(receipt_tx, &receipt[..17]);
            }
            1 => {
                send_receipt(receipt_tx, &receipt);
                r.accept_receipt(&pair, current(&pair)).unwrap();
                while now() < k.deadline {
                    thread::sleep(Duration::from_millis(2));
                }
            }
            2 => {
                r.cancel();
                drop(receipt_tx);
            }
            3 => {
                while now() < k.deadline {
                    thread::sleep(Duration::from_millis(2));
                }
                drop(receipt_tx);
            }
            _ => {
                assert!(matches!(
                    r.accept_receipt(&pair, current(&pair)),
                    Err(Error::Timeout)
                ));
                drop(receipt_tx);
            }
        }
        if case < 4 && case != 1 {
            assert!(r.accept_receipt(&pair, current(&pair)).is_err());
        }
        assert_unusable(&mut r, &pair);
        assert!(r.is_poisoned());
    }
}
#[test]
fn cancel_during_receipt_wait_poison_both() {
    let k = key(2000);
    let (mut r, pair, _, _still_open) = stage_fixture(k);
    let live = Arc::new(AtomicBool::new(true));
    let flag = live.clone();
    let thread = thread::spawn(move || {
        thread::sleep(Duration::from_millis(20));
        flag.store(false, Ordering::Release);
    });
    let start = now();
    assert!(matches!(
        r.accept_receipt(&pair, |p| std::ptr::eq(p, pair.as_ref())
            && live.load(Ordering::Acquire)),
        Err(Error::Canceled)
    ));
    assert!(now() - start < 500_000_000);
    assert!(r.is_poisoned());
    assert_unusable(&mut r, &pair);
    thread.join().unwrap();
}
#[test]
fn private_pipe_checks_write_end_and_aliases_before_mutation() {
    let (_rx, tx) = pipe();
    let (ra, _write) = pipe();
    assert!(matches!(
        Receiver::new(tx, ra, &[], 1, [1; 32]),
        Err(Error::InvalidPipe)
    ));
    let (rx, _tx) = pipe();
    let alias = rx.try_clone().unwrap();
    let observer = rx.try_clone().unwrap();
    let flags = unsafe { libc::fcntl(observer.as_raw_fd(), libc::F_GETFL) };
    assert!(matches!(
        Receiver::new(rx, alias, &[], 1, [1; 32]),
        Err(Error::InvalidPipe)
    ));
    assert_eq!(
        unsafe { libc::fcntl(observer.as_raw_fd(), libc::F_GETFL) },
        flags
    );
    let (rx, native_alias) = pipe();
    let (ra, _write) = pipe();
    let observer = rx.try_clone().unwrap();
    let flags = unsafe { libc::fcntl(observer.as_raw_fd(), libc::F_GETFL) };
    assert!(matches!(
        Receiver::new(rx, ra, &[native_alias.as_fd()], 1, [1; 32]),
        Err(Error::InvalidPipe)
    ));
    assert_eq!(
        unsafe { libc::fcntl(observer.as_raw_fd(), libc::F_GETFL) },
        flags
    );
}
#[test]
fn subsequent_pair_order_and_geometry_refused_before_read() {
    let k = key(2000);
    let (mut r, pair, digests, receipt_tx) = stage_fixture(k);
    send_receipt(receipt_tx, &receipt_header(k, digests));
    r.accept_receipt(&pair, current(&pair)).unwrap();
    r.with_diagnostic_renderer_input(&pair, current(&pair), |_, _| ())
        .unwrap();
    let mut bad = k;
    bad.pair += 1;
    bad.first = k.second;
    bad.second += 1;
    bad.a_pts = k.b_pts + 1;
    bad.b_pts = k.b_pts + 3; // same source ID changed PTS
    let bad = retained(bad);
    assert!(matches!(
        r.stage(bad.clone(), current(&bad)),
        Err(Error::StalePair)
    ));
    assert!(r.is_poisoned());
}

#[test]
fn independent_python_fixture_over_two_private_inherited_pipes() {
    use std::os::unix::process::CommandExt;
    use std::process::{Child, Command, Stdio};
    // This guard owns exactly the neutral direct child it created.
    struct Fixture(Child);
    impl Drop for Fixture {
        fn drop(&mut self) {
            if !matches!(self.0.try_wait(), Ok(Some(_))) {
                let _ = self.0.kill();
                let _ = self.0.wait();
            }
        }
    }
    let k = key(5000);
    let pair = retained(k);
    let (rx, tx) = pipe();
    let (ra_rx, ra_tx) = pipe();
    let data_fd = tx.as_raw_fd();
    let receipt_fd = ra_tx.as_raw_fd();
    let script = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/neutral_writer.py");
    let mut command = Command::new("python3");
    command
        .arg(script)
        .args([
            data_fd.to_string(),
            receipt_fd.to_string(),
            k.generation.to_string(),
            k.pair.to_string(),
            k.first.to_string(),
            k.second.to_string(),
            k.width.to_string(),
            k.height.to_string(),
            k.a_pts.to_string(),
            k.b_pts.to_string(),
            k.deadline.to_string(),
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::null());
    // pre_exec invokes only async-signal-safe descriptor operations.
    unsafe {
        command.pre_exec(move || {
            for fd in [data_fd, receipt_fd] {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    let mut child = Fixture(command.spawn().unwrap());
    drop(tx);
    drop(ra_tx);
    let mut receiver = Receiver::new(rx, ra_rx, &[], k.generation, [0xaa; 32]).unwrap();
    receiver.stage(pair.clone(), current(&pair)).unwrap();
    assert_unusable(&mut receiver, &pair);
    receiver.accept_receipt(&pair, current(&pair)).unwrap();
    receiver
        .with_diagnostic_renderer_input(&pair, current(&pair), |input, _| {
            assert_eq!(
                hex(&Sha256::digest([input.flow, input.mask].concat()).into()),
                "0a1102557bb4e8249f76e6043a41aae20be6d69c7fab371a1f05d192ebb3a4bc"
            );
        })
        .unwrap();
    // Bound the successful child exit check, even if a fixture regresses.
    let finish = std::time::Instant::now() + Duration::from_secs(1);
    loop {
        if let Some(status) = child.0.try_wait().unwrap() {
            assert!(status.success());
            break;
        }
        assert!(std::time::Instant::now() < finish, "fixture did not exit");
        thread::sleep(Duration::from_millis(5));
    }
}

#[test]
fn ready_evidence_only_same_current_pair_and_terminal_eof_after_consumption() {
    let (mut receiver, pair, evidence, ra_tx) = stage_fixture(key(3000));
    assert!(matches!(
        receiver.diagnostic_receipt_evidence(&pair, current(&pair)),
        Err(Error::MissingReceipt)
    ));
    send_receipt(ra_tx, &receipt_header(pair.key(), evidence));
    receiver.accept_receipt(&pair, current(&pair)).unwrap();
    assert_eq!(
        receiver
            .diagnostic_receipt_evidence(&pair, current(&pair))
            .unwrap(),
        evidence
    );
    receiver
        .with_diagnostic_renderer_input(&pair, current(&pair), |_, _| ())
        .unwrap();
    assert!(matches!(
        receiver.diagnostic_receipt_evidence(&pair, current(&pair)),
        Err(Error::NoRecord)
    ));
    receiver
        .diagnostic_finish_eof(now() + 1_000_000_000, || true)
        .unwrap();
    assert!(!receiver.is_poisoned());
    assert!(receiver.stage(pair.clone(), current(&pair)).is_err());
}
#[test]
fn terminal_trailing_data_or_unconsumed_pair_poison() {
    for trailing in [true, false] {
        let k = key(3000);
        let pair = retained(k);
        let bytes = payload();
        let evidence = evidence(&bytes);
        let (rx, tx) = pipe();
        let (ra_rx, ra_tx) = pipe();
        let child = thread::spawn(move || {
            let mut writer = std::fs::File::from(tx);
            writer.write_all(&header(k, evidence)).unwrap();
            writer.write_all(&bytes).unwrap();
            if trailing {
                writer.write_all(b"x").unwrap();
            }
            send_receipt(ra_tx, &receipt_header(k, evidence));
        });
        let mut r = Receiver::new(rx, ra_rx, &[], 1, evidence.report).unwrap();
        r.stage(pair.clone(), current(&pair)).unwrap();
        r.accept_receipt(&pair, current(&pair)).unwrap();
        if trailing {
            r.with_diagnostic_renderer_input(&pair, current(&pair), |_, _| ())
                .unwrap();
        }
        assert!(r
            .diagnostic_finish_eof(now() + 1_000_000_000, || true)
            .is_err());
        assert!(r.is_poisoned());
        child.join().unwrap();
    }
}
#[test]
fn evidence_accessor_stale_arc_poison() {
    let (mut receiver, pair, evidence, ra_tx) = stage_fixture(key(3000));
    send_receipt(ra_tx, &receipt_header(pair.key(), evidence));
    receiver.accept_receipt(&pair, current(&pair)).unwrap();
    let impostor = retained(pair.key());
    assert!(matches!(
        receiver.diagnostic_receipt_evidence(&impostor, current(&impostor)),
        Err(Error::StalePair)
    ));
    assert!(receiver.is_poisoned());
}
#[test]
fn unbound_receiver_never_reads_and_binding_is_one_shot() {
    let (rx, _tx) = pipe();
    let (ra, _ra_tx) = pipe();
    let mut receiver = Receiver::new_awaiting_report(rx, ra, &[], 1).unwrap();
    let pair = retained(key(1000));
    assert!(matches!(
        receiver.stage(pair.clone(), current(&pair)),
        Err(Error::InvalidPair)
    ));
    assert!(receiver.is_poisoned());
    let (rx, _tx) = pipe();
    let (ra, _ra_tx) = pipe();
    let mut receiver = Receiver::new_awaiting_report(rx, ra, &[], 1).unwrap();
    receiver.bind_report([0xaa; 32]).unwrap();
    assert!(receiver.bind_report([0xaa; 32]).is_err());
    assert!(receiver.is_poisoned());
}

fn reduced_pair() -> Arc<ReducedLease> {
    let t = monotonic_ns().unwrap();
    let a = CompositeStamp {
        app: 42,
        width: 641,
        height: 361,
        refresh: 60000,
        window: 3,
        commit: 7,
        ready_ns: t - 5_000_000,
        focus: 11,
        connector_id: 1,
    };
    let b = CompositeStamp {
        commit: 8,
        ready_ns: t - 1_000_000,
        ..a
    };
    let token = CompositeLeaseToken {
        generation: 1,
        serial: 1,
        deadline: a.ready_ns + LEASE_FRESHNESS_NS,
        a: CompositeSlot {
            index: 0,
            ticket: 1,
            sequence: 4,
            stamp: a,
        },
        b: CompositeSlot {
            index: 1,
            ticket: 2,
            sequence: 5,
            stamp: b,
        },
    };
    let frame = vec![0; REDUCED_FRAME_BYTES];
    let digest = Sha256::digest(&frame).into();
    Arc::new(ReducedLease::new(1, token, frame.clone().into(), frame.into(), [digest; 2]).unwrap())
}
#[test]
fn reduced_mode_rejects_native_renderer_and_cross_mode_staging() {
    let (rx, _tx) = pipe();
    let (rr, _rt) = pipe();
    let mut r = Receiver::new(rx, rr, &[], 1, [0xaa; 32]).unwrap();
    assert!(r.stage_reduced(reduced_pair(), |_| true).is_err());
    assert!(r.is_poisoned());
    let (rx, _tx) = pipe();
    let (rr, _rt) = pipe();
    let mut r = Receiver::new_reduced_awaiting_report(rx, rr, &[], 1).unwrap();
    r.bind_report([0xaa; 32]).unwrap();
    let a = retained(key(1000));
    assert!(r
        .with_diagnostic_renderer_input(&a, current(&a), |_, _| panic!(
            "reduced exposes native renderer"
        ))
        .is_err());
    assert!(r.is_poisoned());
}
#[test]
fn reduced_receiver_actual_receipt_discard_requires_same_arc() {
    for impostor in [false, true] {
        let pair = reduced_pair();
        let k = pair.key();
        let bytes = payload();
        let digests = evidence(&bytes);
        let (rx, tx) = pipe();
        let (rr, rt) = pipe();
        let child = thread::spawn(move || {
            let mut f = std::fs::File::from(tx);
            f.write_all(&header(k, digests)).unwrap();
            f.write_all(&bytes).unwrap();
            send_receipt(rt, &receipt_header(k, digests));
        });
        let mut r = Receiver::new_reduced_awaiting_report(rx, rr, &[], 1).unwrap();
        r.bind_report(digests.report).unwrap();
        r.stage_reduced(pair.clone(), |p| std::ptr::eq(p, pair.as_ref()))
            .unwrap();
        child.join().unwrap();
        r.accept_reduced_receipt(&pair, |p| std::ptr::eq(p, pair.as_ref()))
            .unwrap();
        assert_eq!(
            r.reduced_receipt_evidence(&pair, |p| std::ptr::eq(p, pair.as_ref()))
                .unwrap(),
            digests
        );
        if impostor {
            let [a, b] = pair.reduced();
            let wrong = Arc::new(
                ReducedLease::new(
                    1,
                    pair.token(),
                    a.to_vec().into(),
                    b.to_vec().into(),
                    pair.reduced_digests(),
                )
                .unwrap(),
            );
            assert!(r.discard_reduced(&wrong, |_| true).is_err());
            assert!(r.is_poisoned());
        } else {
            assert_eq!(
                r.discard_reduced(&pair, |p| std::ptr::eq(p, pair.as_ref()))
                    .unwrap(),
                digests
            );
            r.diagnostic_finish_eof(monotonic_ns().unwrap() + 100_000_000, || true)
                .unwrap();
        }
    }
}
