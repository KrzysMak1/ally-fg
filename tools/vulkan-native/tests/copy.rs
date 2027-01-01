use ally_vulkan_native::{CopyPass, Frame, Result, BYTES, HEIGHT, WIDTH};
use std::{fs::File, path::PathBuf};

fn fixture(frame: u32) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(BYTES);
    for y in 0..HEIGHT {
        for x in 0..WIDTH {
            for (c, seed) in [13, 37, 51, 22].into_iter().enumerate() {
                let c = c as u32;
                bytes.push((4 * ((x * (c + 3) + y * (2 * c + 7) + seed + 19 * frame) % 64)) as u8);
            }
        }
    }
    bytes
}
#[test]
#[ignore = "requires Vulkan 1.3 and trusted ALLY_SPV_DIR"]
fn copy() -> Result<()> {
    let path = PathBuf::from(std::env::var("ALLY_SPV_DIR")?);
    let load = |name: &str| ash::util::read_spv(&mut File::open(path.join(name))?);
    // Only run with the validated output of compile_shaders.py.
    let mut pass = unsafe { CopyPass::new(&load("vs_main.spv")?, &load("ps_copy.spv")?)? };
    let a = fixture(0);
    let b = fixture(1);
    assert!(pass.render(&a[..BYTES - 1], &b, Frame::A).is_err());
    assert!(pass.render(&a, &[], Frame::B).is_err());
    for (label, x, y, mode, expected) in [
        ("A", &a, &b, Frame::A, &a),
        ("B", &a, &b, Frame::B, &b),
        ("A swapped", &b, &a, Frame::A, &b),
    ] {
        let output = pass.render(x, y, mode)?;
        assert_eq!(output.len(), BYTES);
        for (i, (&value, &source)) in output.iter().zip(expected).enumerate() {
            assert_eq!(
                value,
                if i % 4 == 3 { 255 } else { source },
                "{label} byte {i}"
            );
        }
        println!("{label}: {} exact pixels", BYTES / 4);
    }
    Ok(())
}

#[test]
#[ignore = "requires Vulkan 1.3 and trusted ALLY_SPV_DIR"]
fn downscale() -> Result<()> {
    let path = PathBuf::from(std::env::var("ALLY_SPV_DIR")?);
    let load = |name: &str| ash::util::read_spv(&mut File::open(path.join(name))?);
    let mut pass = unsafe {
        ally_vulkan_native::DownscalePass::new(&load("vs_main.spv")?, &load("ps_downscale.spv")?)?
    };
    let a = fixture(0);
    let output = pass.render(&a)?;
    assert_eq!(output.len(), BYTES / 4);
    let mut max = 0;
    for (i, v) in output.into_iter().enumerate() {
        let stride = WIDTH as usize * 4;
        let start = (i / (stride / 2)) * 2 * stride + 8 * ((i / 4) % (WIDTH as usize / 2)) + i % 4;
        let sum = [0, 4, stride, stride + 4]
            .map(|offset| a[start + offset] as u16)
            .iter()
            .sum::<u16>();
        max = max.max(v.abs_diff((sum / 4) as u8));
    }
    println!("downscale max error {max}");
    assert!(max <= 1);
    Ok(())
}
