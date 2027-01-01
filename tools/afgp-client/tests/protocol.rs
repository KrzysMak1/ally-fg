use ally_afgp_client::{
    ClientError, Reply, WorkerClient, FRAME_BYTES, TEXTURE_BYTES, TEXTURE_PLANE_BYTES,
};
use std::process::Command;
use std::time::{Duration, Instant};

fn worker(case: &str, timeout: Duration) -> WorkerClient {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/mock_worker.py");
    let mut command = Command::new("python3");
    command.args(["-B", path, case]);
    WorkerClient::spawn(&mut command, timeout).unwrap()
}

fn normal(case: &str) -> WorkerClient {
    worker(case, Duration::from_secs(3))
}

fn pixels() -> Vec<u8> {
    vec![0x42; FRAME_BYTES]
}

fn assert_closed(pid: u32) {
    assert!(
        !std::path::Path::new(&format!("/proc/{pid}")).exists(),
        "child {pid} must be killed/reaped before return"
    );
}

#[test]
fn full_transaction_tracks_anchor_not_last_static_or_stale_id() {
    let mut client = normal("good");
    let frame = pixels();
    assert!(matches!(
        client.request(1, 10, &frame).unwrap(),
        Reply::Primed {
            generation: 1,
            current: 10
        }
    ));
    assert!(matches!(
        client.request(1, 13, &frame).unwrap(),
        Reply::Static {
            generation: 1,
            previous: 10,
            current: 13
        }
    ));
    assert!(matches!(
        client.request(1, 9, &frame).unwrap(),
        Reply::Stale {
            generation: 1,
            current: 9
        }
    ));
    match client.request(1, 14, &frame).unwrap() {
        Reply::Ready {
            generation: 1,
            previous: 10,
            current: 14,
            textures,
        } => {
            assert_eq!(textures.as_bytes().len(), TEXTURE_BYTES);
            for plane in 0..3 {
                let bytes = textures.plane(plane).unwrap();
                assert_eq!(bytes.len(), TEXTURE_PLANE_BYTES);
                assert_eq!(
                    &bytes[..8],
                    &[0x00, 0x3C, 0x00, 0x80, 0xFF, 0x7B, 0x01, 0x00]
                );
            }
            assert!(textures.plane(3).is_none());
            assert!(!format!("{textures:?}").contains("255, "));
        }
        other => panic!("unexpected {:?}", other),
    }
    assert!(matches!(
        client.request(1, 18, &frame).unwrap(),
        Reply::Cut {
            generation: 1,
            previous: 14,
            current: 18
        }
    ));
    assert!(matches!(
        client.request(1, 22, &frame).unwrap(),
        Reply::Ready {
            generation: 1,
            previous: 18,
            current: 22,
            ..
        }
    ));
    assert!(matches!(
        client.request(2, 1, &frame).unwrap(),
        Reply::Primed {
            generation: 2,
            current: 1
        }
    ));
    let pid = client.pid().unwrap();
    client.finish().unwrap();
    assert_closed(pid);
}

#[test]
fn malformed_headers_are_terminal() {
    for case in [
        "bad_magic",
        "bad_version",
        "bad_length",
        "bad_kind",
        "bad_generation",
        "bad_ids",
        "bad_fatal",
        "early_reply",
        "early_fragment",
    ] {
        let mut client = normal(case);
        let pid = client.pid().unwrap();
        assert!(
            matches!(
                client.request(1, 10, &pixels()),
                Err(ClientError::Protocol(_))
            ),
            "{case}"
        );
        assert_closed(pid);
        assert!(matches!(
            client.request(1, 11, &pixels()),
            Err(ClientError::Closed)
        ));
    }
}

#[test]
fn bad_ready_metadata_and_nonfinite_data_are_terminal() {
    for case in [
        "wrong_anchor",
        "bad_ready_size",
        "nonfinite",
        "unexpected_stale",
        "unexpected_primed",
    ] {
        let mut client = normal(case);
        client.request(1, 10, &pixels()).unwrap();
        let pid = client.pid().unwrap();
        assert!(
            matches!(
                client.request(1, 14, &pixels()),
                Err(ClientError::Protocol(_))
            ),
            "{case}"
        );
        assert_closed(pid);
    }
}

#[test]
fn truncated_header_and_textures_are_terminal() {
    let mut client = normal("short_header");
    let pid = client.pid().unwrap();
    assert!(client.request(1, 10, &pixels()).is_err());
    assert_closed(pid);
    let mut client = normal("short_payload");
    client.request(1, 10, &pixels()).unwrap();
    let pid = client.pid().unwrap();
    assert!(client.request(1, 14, &pixels()).is_err());
    assert_closed(pid);
}

#[test]
fn admission_failure_before_write_completes_is_detected() {
    let mut client = normal("early_fatal");
    let pid = client.pid().unwrap();
    assert!(matches!(
        client.request(1, 10, &pixels()),
        Err(ClientError::Fatal)
    ));
    assert_closed(pid);
}

#[test]
fn one_deadline_covers_blocked_request_write_or_response_read() {
    for case in ["stall_write", "stall_read"] {
        let mut client = worker(case, Duration::from_millis(200));
        let pid = client.pid().unwrap();
        let start = Instant::now();
        assert!(matches!(
            client.request(1, 10, &pixels()),
            Err(ClientError::Timeout)
        ));
        assert!(start.elapsed() < Duration::from_secs(3), "{case}");
        assert_closed(pid);
    }
}

#[test]
fn finish_requires_record_boundary_eof_and_successful_exit() {
    for case in ["trailing", "nonzero"] {
        let mut client = normal(case);
        client.request(1, 10, &pixels()).unwrap();
        let pid = client.pid().unwrap();
        assert!(client.finish().is_err(), "{case}");
        assert_closed(pid);
    }
    let mut client = worker("stall_exit", Duration::from_millis(400));
    client.request(1, 10, &pixels()).unwrap();
    let pid = client.pid().unwrap();
    assert!(matches!(client.finish(), Err(ClientError::Timeout)));
    assert_closed(pid);
    let client = normal("empty");
    let pid = client.pid().unwrap();
    client.finish().unwrap();
    assert_closed(pid);
}

#[test]
fn invalid_local_length_and_drop_reap_worker() {
    let mut client = normal("stall_write");
    let pid = client.pid().unwrap();
    assert!(matches!(
        client.request(1, 10, &[0; 2]),
        Err(ClientError::InvalidInput(_))
    ));
    assert_closed(pid);
    let client = normal("stall_write");
    let pid = client.pid().unwrap();
    drop(client);
    assert_closed(pid);
}
