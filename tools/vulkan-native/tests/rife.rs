use ally_vulkan_native::*;
use std::{fs::File, path::PathBuf};

#[test]
fn invalid_fields() -> Result<()> {
    let size = FrameExtent::new(2, 2)?;
    let frame = [0; 16];
    let flow = vec![0; RIFE_FLOW_BYTES];
    let mask = vec![0; RIFE_MASK_BYTES];
    let input = RifeInputs {
        frame_a: &frame,
        frame_b: &frame,
        flow: &flow,
        mask: &mask,
    };
    input.validate(size)?;
    assert!(input.validate(FrameExtent::new(1, 4)?).is_err());
    for bad in [
        RifeInputs {
            flow: &flow[1..],
            ..input
        },
        RifeInputs {
            mask: &flow,
            ..input
        },
        RifeInputs {
            frame_b: &[],
            ..input
        },
        RifeInputs {
            frame_a: &[],
            ..input
        },
    ] {
        assert!(bad.validate(size).is_err())
    }
    for (field, values) in [
        (&flow, [f32::NAN, f32::INFINITY, -1_000_001., 1_000_001.]),
        (&mask, [f32::NAN, f32::NEG_INFINITY, -0.01, 1.01]),
    ] {
        let mut bytes = field.clone();
        let n = bytes.len();
        for v in values {
            bytes[n - 4..].copy_from_slice(&v.to_le_bytes());
            let bad = if n == RIFE_FLOW_BYTES {
                RifeInputs {
                    flow: &bytes,
                    ..input
                }
            } else {
                RifeInputs {
                    mask: &bytes,
                    ..input
                }
            };
            assert!(bad.validate(size).is_err());
        }
    }
    Ok(())
}

#[test]
#[ignore = "requires trusted ALLY_SPV_DIR and RIFE_SPV_DIR plus Vulkan 1.3"]
fn midpoint() -> Result<()> {
    let load = |var, name: &str| -> Result<Vec<u32>> {
        Ok(ash::util::read_spv(&mut File::open(
            PathBuf::from(std::env::var(var)?).join(name),
        )?)?)
    };
    let vs = load("ALLY_SPV_DIR", "vs_main.spv")?;
    let fs = load("RIFE_SPV_DIR", "rife_compose.spv")?;
    for (w, h) in [(1280usize, 720usize), (1920, 1080)] {
        let size = FrameExtent::new(w as u32, h as u32)?;
        let mut pass = unsafe { RifeMidpoint::new(&vs, &fs, size)? };
        let frame = |offset: u8| -> Vec<u8> {
            (0..w * h)
                .flat_map(|i| {
                    let x = i % w;
                    let y = i / w;
                    [
                        (x % 128) as u8 + offset,
                        (y % 128) as u8 + offset,
                        ((x + y) % 128) as u8 + offset,
                        19,
                    ]
                })
                .collect()
        };
        let a = frame(0);
        let b = frame(96);
        for (weight, shift) in [
            (Some(1f32), false),
            (Some(0.), false),
            (Some(0.5), false),
            (None, true),
        ] {
            let sx = 383. / (w - 1) as f32;
            let sy = 255. / (h - 1) as f32;
            let lanes = if shift {
                [7. * sx, -3. * sy, -5. * sx, 9. * sy]
            } else {
                [0.; 4]
            };
            let flow = lanes.map(f32::to_le_bytes).as_flattened().repeat(384 * 256);
            let mask: Vec<_> = (0..384 * 256)
                .flat_map(|i| {
                    weight
                        .unwrap_or(((i % 384) as f32 / 383. + (i / 384) as f32 / 255.) * 0.5)
                        .to_le_bytes()
                })
                .collect();
            let input = RifeInputs {
                frame_a: &a,
                frame_b: &b,
                flow: &flow,
                mask: &mask,
            };
            assert!(pass.render(RifeInputs { flow: &[], ..input }).is_err());
            let out = pass.render(input)?;
            assert_eq!(out.len(), size.bytes());
            let mut max = 0;
            for (i, pixel) in out.as_chunks::<4>().0.iter().enumerate() {
                let x = i % w;
                let y = i / w;
                let t =
                    weight.unwrap_or((x as f32 / (w - 1) as f32 + y as f32 / (h - 1) as f32) * 0.5);
                let index = |dx: isize, dy: isize| {
                    if shift {
                        4 * (y.saturating_add_signed(dy).min(h - 1) * w
                            + x.saturating_add_signed(dx).min(w - 1))
                    } else {
                        4 * i
                    }
                };
                let ia = index(7, -3);
                let ib = index(-5, 9);
                for c in 0..3 {
                    let expected =
                        (a[ia + c] as f32 * t + b[ib + c] as f32 * (1. - t)).round() as u8;
                    max = max.max(pixel[c].abs_diff(expected));
                }
                assert_eq!(pixel[3], 255);
            }
            println!("RIFE {w}x{h} mask {weight:?} shifted {shift} max error {max}");
            assert!(max <= 1);
        }
    }
    Ok(())
}
