use super::*;
const MOCK: &str = r#"
import os,sys,time,struct,stat
case,n,fd=sys.argv[1:]
fd=int(fd)
assert stat.S_ISFIFO(os.fstat(fd).st_mode) and os.get_blocking(fd)
if case=='timeout': time.sleep(10)
os.write(1,b'R')
os.close(1)
data=sys.stdin.buffer.read()
if not data: sys.exit(1)
with os.fdopen(fd,'wb') as out:
    out.write(struct.pack('<4sI',b'RQ01',int(n)))
    for i in range(int(n)):
        out.write(struct.pack('<IIQQ',4+(case=='geometry'),3,10+5*i,15+5*i+(case=='pts')))
        if case=='short': break
        out.write(struct.pack('<4f',0,256 if case=='flow' else 0,0,0)*98304)
        out.write(struct.pack('<f',float('nan') if case=='mask' else 0.5)*98304)
    if case=='trailing': out.write(b'!')
if case=='exit': sys.exit(7)
if case=='hang': time.sleep(10)
"#;
fn fixture(case: &str) -> Result<Batch> {
    let (mut r, mut w) = io::pipe()?;
    for n in 0..3u8 {
        w.write_all(b"AF01RGBA")?;
        for x in [4u32, 3, 16, 48] {
            w.write_all(&x.to_le_bytes())?
        }
        let pts = if case == "bad_af" {
            1
        } else {
            10 + 5 * n as u64
        };
        w.write_all(&pts.to_le_bytes())?;
        w.write_all(&[10 + n * 20, 24, 68, 1].repeat(12))?;
    }
    drop(w);
    let mut cmd = Command::new("python3");
    cmd.args(["-I", "-c", MOCK, case]);
    let limit = if matches!(case, "timeout" | "hang") {
        500
    } else {
        5000
    };
    run(
        cmd,
        &mut r,
        2,
        Instant::now() + Duration::from_millis(limit),
    )
}
#[test]
fn rejects() {
    for case in [
        "bad_af", "geometry", "pts", "flow", "mask", "short", "trailing", "exit", "timeout", "hang",
    ] {
        let err = fixture(case).err().expect(case);
        if matches!(case, "timeout" | "hang") {
            assert!(err.to_string().contains("deadline") || err.to_string().contains("timeout"))
        }
    }
}
#[test]
fn transport() -> Result<()> {
    let batch = fixture("ok")?;
    assert_eq!(batch.frames[0].bgra[..4], [68, 24, 10, 1]);
    assert_eq!(batch.fields.len(), 2);
    Ok(())
}
#[test]
#[ignore = "requires trusted compiled shaders and Vulkan 1.3"]
fn vulkan() -> Result<()> {
    let b = fixture("ok")?;
    let mut red = 20;
    let pts = compose(
        &b,
        Path::new(&std::env::var("RQ_VERTEX")?),
        Path::new(&std::env::var("RQ_FRAGMENT")?),
        |out| {
            assert_eq!(out, [68, 24, red, 255].repeat(12));
            red += 20;
        },
    )?;
    assert_eq!(pts, [10, 12, 15, 17, 20]);
    Ok(())
}
