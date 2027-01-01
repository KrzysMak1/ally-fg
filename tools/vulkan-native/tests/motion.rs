use ally_vulkan_native::*;
use std::{fs::File, path::PathBuf};
use Case::*;
#[derive(Debug, Clone, Copy)]
enum Case {
    ExtrapZero,
    ExtrapShift,
    Start,
    Mid,
    End,
    Weighted,
    B0,
    A1,
}
fn smooth(f: i32, x: i32, y: i32, c: i32) -> i32 {
    let x = x.clamp(0, 767);
    let y = y.clamp(0, 511);
    match c {
        0 => 4 + x / 4 + y / 16 + 8 * f,
        1 => 10 + (767 - x) / 4 + y / 32 + 12 * f,
        2 => 12 + y / 4 + x / 32 + 14 * f,
        _ => 32 + f,
    }
}
fn frame(f: i32, small: bool) -> Vec<u8> {
    let mut out = Vec::new();
    let step = if small { 2 } else { 1 };
    for y in (0..512).step_by(step) {
        for x in (0..768).step_by(step) {
            for c in 0..4 {
                let sample = |dx, dy| smooth(f, x + dx, y + dy, c);
                let v = if small {
                    (sample(0, 0) + sample(0, 1) + sample(1, 0) + sample(1, 1) + 2) / 4
                } else {
                    sample(0, 0)
                };
                out.push(v as u8);
            }
        }
    }
    out
}
fn tensor(lanes: [u16; 4]) -> Vec<u8> {
    lanes
        .map(u16::to_le_bytes)
        .as_flattened()
        .repeat(MOTION_BYTES / 8)
}
fn expected(case: Case, x: i32, y: i32, c: i32) -> u8 {
    if c == 3 {
        return 255;
    }
    let a = smooth(0, x, y, c);
    let b = smooth(1, x, y, c);
    let v = match case {
        Start => a,
        End | ExtrapZero => b,
        Mid => (a + b) / 2,
        Weighted => (a as f64 + (b - a) as f64 / (1. + 1f64.exp())).round() as i32,
        B0 => smooth(0, x + 64, y - 32, c),
        A1 => smooth(1, x - 32, y + 16, c),
        ExtrapShift => {
            let sx = x + 32;
            let sy = y - 16;
            let warped = smooth(1, sx, sy, c);
            let outside = (sx - 767).max(-sy) as f64 - 0.5;
            let t = (outside / 4.).clamp(0., 1.);
            let visibility = 1. - t * t * (3. - 2. * t);
            (b as f64 + (warped - b) as f64 * visibility).round() as i32
        }
    };
    v as u8
}
#[test]
fn malformed() {
    let f = vec![0; BYTES];
    let down = vec![0; DOWN_BYTES];
    let zero = tensor([0; 4]);
    let input = MotionInputs {
        frame_a: &f,
        frame_b: &f,
        down_a: &down,
        down_b: &down,
        flow_a: &zero,
        flow_b: &zero,
        logits: &zero,
    };
    assert!(input.validate(0.5).is_ok());
    for phase in [f32::NAN, f32::INFINITY, -0.1, 1.1] {
        assert!(input.validate(phase).is_err())
    }
    for bad in [
        MotionInputs {
            flow_a: &zero[1..],
            ..input
        },
        MotionInputs {
            flow_b: &f,
            ..input
        },
        MotionInputs {
            logits: &[],
            ..input
        },
        MotionInputs {
            frame_a: &down,
            ..input
        },
        MotionInputs {
            down_b: &f,
            ..input
        },
    ] {
        assert!(bad.validate(0.5).is_err())
    }
    for value in [0x7c00, 0xfc00, 0x7e01] {
        let mut bad = zero.clone();
        bad[MOTION_BYTES - 2..].copy_from_slice(&u16::to_le_bytes(value));
        for sample in [
            MotionInputs {
                flow_a: &bad,
                ..input
            },
            MotionInputs {
                flow_b: &bad,
                ..input
            },
            MotionInputs {
                logits: &bad,
                ..input
            },
        ] {
            assert!(sample.validate(0.5).is_err())
        }
    }
}
#[test]
#[ignore = "requires Vulkan 1.3 and trusted ALLY_SPV_DIR"]
fn motion() -> Result<()> {
    let path = PathBuf::from(std::env::var("ALLY_SPV_DIR")?);
    let load = |name: &str| ash::util::read_spv(&mut File::open(path.join(name))?);
    let vertex = load("vs_main.spv")?;
    let a = frame(0, false);
    let b = frame(1, false);
    let da = frame(0, true);
    let db = frame(1, true);
    let zero = tensor([0; 4]);
    let fa = tensor([0x3400, 0xb000, 0xb400, 0x3000]);
    let fb = tensor([0x3800, 0xb400, 0xb800, 0x3400]);
    for (mode, file, cases) in [
        (
            MotionMode::Extrapolate,
            "ps_extrap.spv",
            &[ExtrapZero, ExtrapShift][..],
        ),
        (
            MotionMode::Interpolate,
            "ps_dualpyr_4tap.spv",
            &[Start, Mid, End, Weighted, B0, A1][..],
        ),
    ] {
        let mut pass = unsafe { MotionPass::new(&vertex, &load(file)?, mode)? };
        for &case in cases {
            let shifted = matches!(case, ExtrapShift | B0 | A1);
            let logits = tensor(match case {
                Weighted => [0, 0xb800, 0, 0xb800],
                B0 => [0xc800, 0xc800, 0x4800, 0xc800],
                A1 => [0xc800, 0x4800, 0xc800, 0xc800],
                _ => [0; 4],
            });
            let phase = match case {
                Start => 0.,
                End => 1.,
                _ => 0.5,
            };
            let input = MotionInputs {
                frame_a: &a,
                frame_b: &b,
                down_a: &da,
                down_b: &db,
                flow_a: if shifted { &fa } else { &zero },
                flow_b: if shifted { &fb } else { &zero },
                logits: &logits,
            };
            assert!(pass
                .render(
                    MotionInputs {
                        logits: &[],
                        ..input
                    },
                    phase
                )
                .is_err());
            let out = pass.render(input, phase)?;
            assert_eq!(out.len(), BYTES);
            let mut max = 0;
            for (i, v) in out.into_iter().enumerate() {
                let idx = i as i32;
                let want = expected(case, idx / 4 % 768, idx / 4 / 768, idx % 4);
                let err = v.abs_diff(want);
                assert!(err <= 1, "{case:?} byte {i}: got {v} expected {want}");
                max = max.max(err);
            }
            println!("{case:?} max error {max}");
        }
    }
    Ok(())
}
