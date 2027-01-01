// Fixed immutable neutral source hash microbenchmark, no model or hardware.
use sha2::{Digest, Sha256};
use std::ffi::{c_int, c_uint, c_void};
use std::hint::black_box;
use std::ptr;
use std::time::Instant;

const BYTES: usize = 1920 * 1080 * 4;
const CHUNK: usize = 65536;
const RUNS: usize = 64;
type Hash = [u8; 32];

#[link(name = "crypto")]
unsafe extern "C" {
    fn EVP_MD_CTX_new() -> *mut c_void;
    fn EVP_MD_CTX_free(ctx: *mut c_void);
    fn EVP_sha256() -> *const c_void;
    fn EVP_DigestInit_ex(ctx: *mut c_void, md: *const c_void, engine: *mut c_void) -> c_int;
    fn EVP_DigestUpdate(ctx: *mut c_void, data: *const c_void, count: usize) -> c_int;
    fn EVP_DigestFinal_ex(ctx: *mut c_void, md: *mut u8, len: *mut c_uint) -> c_int;
}
fn sha2(data: &[u8], chunked: bool) -> Hash {
    if chunked {
        let mut h = Sha256::new();
        for part in data.chunks(CHUNK) {
            h.update(part);
        }
        h.finalize().into()
    } else {
        Sha256::digest(data).into()
    }
}
fn evp(data: &[u8], chunked: bool) -> Hash {
    unsafe {
        let ctx = EVP_MD_CTX_new();
        assert!(!ctx.is_null());
        let mut out = [0u8; 32];
        let mut len = 0;
        let mut success = EVP_DigestInit_ex(ctx, EVP_sha256(), ptr::null_mut()) == 1;
        if success {
            if chunked {
                for part in data.chunks(CHUNK) {
                    if EVP_DigestUpdate(ctx, part.as_ptr().cast(), part.len()) != 1 {
                        success = false;
                        break;
                    }
                }
            } else {
                success = EVP_DigestUpdate(ctx, data.as_ptr().cast(), data.len()) == 1;
            }
        }
        success = success && EVP_DigestFinal_ex(ctx, out.as_mut_ptr(), &mut len) == 1 && len == 32;
        EVP_MD_CTX_free(ctx);
        assert!(success);
        out
    }
}
fn run(mode: usize, a: &[u8], b: &[u8]) -> (Hash, Hash) {
    match mode {
        0 => (sha2(a, false), sha2(b, false)),
        1 => (evp(a, false), evp(b, false)),
        2 => (sha2(a, true), sha2(b, true)),
        3 => (evp(a, true), evp(b, true)),
        _ => unreachable!(),
    }
}
fn main() {
    let a: Vec<u8> = (0..BYTES)
        .map(|i| (i.wrapping_mul(47) % 251) as u8)
        .collect();
    let b: Vec<u8> = (0..BYTES)
        .map(|i| (i.wrapping_mul(29) % 253) as u8)
        .collect();
    let expected = (sha2(&a, false), sha2(&b, false));
    assert_ne!(expected.0, expected.1);
    // Warm libraries and pages before timing; no digest is skipped.
    for mode in 0..4 {
        for _ in 0..3 {
            assert_eq!(run(mode, &a, &b), expected);
        }
    }
    let names = [
        "rust_sha2_full",
        "openssl_evp_full",
        "rust_sha2_64k",
        "openssl_evp_64k",
    ];
    let mut samples: [Vec<u128>; 4] = std::array::from_fn(|_| Vec::with_capacity(RUNS));
    // Rotate counterbalanced order, alternating direction.
    for i in 0..RUNS {
        for j in 0..4 {
            let mode = if i % 2 == 0 {
                (i + j) % 4
            } else {
                (i + 4 - j) % 4
            };
            let t = Instant::now();
            let got = black_box(run(mode, black_box(&a), black_box(&b)));
            let elapsed = t.elapsed().as_nanos();
            assert_eq!(got, expected);
            samples[mode].push(elapsed);
            println!("sample,{},{},{}", i + 1, names[mode], elapsed);
        }
    }
    for (mode, values) in samples.iter_mut().enumerate() {
        values.sort_unstable();
        let median = (values[RUNS / 2 - 1] as f64 + values[RUNS / 2] as f64) / 2.;
        println!(
            "summary,{},{},min={:.3},median={:.3},p95={:.3} ms",
            names[mode],
            RUNS,
            values[0] as f64 / 1e6,
            median / 1e6,
            values[(RUNS * 95 + 99) / 100 - 1] as f64 / 1e6
        );
    }
    for hash in [expected.0, expected.1] {
        print!("sha256");
        for b in hash {
            print!("{b:02x}");
        }
        println!();
    }
}
