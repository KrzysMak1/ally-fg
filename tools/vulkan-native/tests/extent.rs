use ally_vulkan_native::*;
use std::{fs::File, path::PathBuf};
#[test]
fn dimensions() {
    for (w, h) in [
        (0, 1),
        (1, 0),
        (1921, 1080),
        (1920, 1081),
        (u32::MAX, u32::MAX),
    ] {
        assert!(FrameExtent::new(w, h).is_err());
    }
    assert_eq!(FrameExtent::new(1920, 1080).unwrap().bytes(), 8294400);
}

// Independent normalized four-tap sampler for the original ps_downscale.
fn reference(data: &[u8], w: usize, h: usize, x: usize, y: usize, c: usize) -> u8 {
    let mut sum = 0.;
    for dy in [0.25, 0.75] {
        for dx in [0.25, 0.75] {
            let u = (x as f64 + dx) * w as f64 / 384. - 0.5;
            let v = (y as f64 + dy) * h as f64 / 256. - 0.5;
            let sample =
                |i: usize, j: usize| data[4 * ((v as usize + j) * w + (u as usize + i)) + c] as f64;
            let row = |j| sample(0, j) * (1. - u.fract()) + sample(1, j) * u.fract();
            sum += row(0) * (1. - v.fract()) + row(1) * v.fract();
        }
    }
    (sum / 4.).round() as u8
}
#[test]
#[ignore = "requires Vulkan and trusted ALLY_SPV_DIR"]
fn widescreen() -> Result<()> {
    let dir = PathBuf::from(std::env::var("ALLY_SPV_DIR")?);
    let load = |name: &str| ash::util::read_spv(&mut File::open(dir.join(name))?);
    let vs = load("vs_main.spv")?;
    let zero = vec![0; MOTION_BYTES];
    for (w, h) in [(1280usize, 720usize), (1920, 1080)] {
        let size = FrameExtent::new(w as u32, h as u32)?;
        let a: Vec<u8> = (0..w * h)
            .flat_map(|i| {
                let (x, y) = (i % w, i / w);
                [(x / 12) as u8, (y / 6) as u8, ((x + y) / 16) as u8, 255]
            })
            .collect();
        let b: Vec<_> = a.iter().map(|&v| v.saturating_add(8)).collect();
        let mut copy = unsafe { CopyPass::with_extent(&vs, &load("ps_copy.spv")?, size)? };
        assert!(copy.render(&a[..BYTES], &b, Frame::A).is_err());
        assert!(copy.render(&a, &b, Frame::A)? == a);
        drop(copy);
        let mut down =
            unsafe { DownscalePass::with_extent(&vs, &load("ps_downscale.spv")?, size)? };
        let da = down.render(&a)?;
        let db = down.render(&b)?;
        drop(down);
        assert_eq!(da.len(), DOWN_BYTES);
        let diff = da
            .iter()
            .enumerate()
            .map(|(i, v)| v.abs_diff(reference(&a, w, h, i / 4 % 384, i / 4 / 384, i % 4)))
            .max()
            .unwrap();
        println!("{w}x{h} downscale max error {diff}");
        assert!(diff <= 1);
        let input = MotionInputs {
            frame_a: &a,
            frame_b: &b,
            flow_a: &zero,
            flow_b: &zero,
            logits: &zero,
            down_a: &da,
            down_b: &db,
        };
        for (mode, file, delta) in [
            (MotionMode::Extrapolate, "ps_extrap.spv", 8),
            (MotionMode::Interpolate, "ps_dualpyr_4tap.spv", 4),
        ] {
            let mut pass = unsafe { MotionPass::with_extent(&vs, &load(file)?, mode, size)? };
            assert!(pass
                .render(
                    MotionInputs {
                        frame_b: &b[1..],
                        ..input
                    },
                    0.5
                )
                .is_err());
            let out = pass.render(input, 0.5)?;
            assert_eq!(out.len(), size.bytes());
            let max = out
                .iter()
                .zip(&a)
                .map(|(v, src)| v.abs_diff(src.saturating_add(delta)))
                .max()
                .unwrap();
            println!("{w}x{h} {file} max error {max}");
            assert!(max <= 1);
        }
    }
    Ok(())
}
