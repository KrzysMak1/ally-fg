#[cfg(test)]
mod tests {
    use super::*;

    fn render_args(args: &[&str]) -> Result<String, String> {
        render(&args.iter().map(OsString::from).collect::<Vec<_>>())
    }

    #[test]
    fn empty_args_and_help_show_usage() {
        assert_eq!(render_args(&[]), render_args(&["--help"]));
        assert!(render_args(&["--help"]).unwrap().contains("Usage:"));
    }

    #[test]
    fn version_reports_package_version_and_platform() {
        assert_eq!(
            render_args(&["--version"]).unwrap(),
            format!("ally_fg {} (Linux)", env!("CARGO_PKG_VERSION"))
        );
    }

    #[test]
    fn status_does_not_claim_unimplemented_backends() {
        let status = render_args(&["status"]).unwrap();
        for backend in ["capture", "inference", "presentation"] {
            assert!(status.contains(&format!("{backend}: not implemented")));
        }
        assert!(status.contains("synthetic timestamp"));
    }

    #[test]
    fn pacing_command_reports_actual_schedule() {
        let schedule = render_args(&["pace", "3", "100", "160"]).unwrap();
        assert!(schedule.contains("generated_deadlines_ns=180,200"));
        assert!(schedule.contains("next_real_estimate_ns=220"));
    }

    #[test]
    fn invalid_number_or_multiplier_or_timestamp_is_rejected() {
        for args in [
            vec!["pace", "not-a-number", "100", "120"],
            vec!["pace", "5", "100", "120"],
            vec!["pace", "2", "-100", "120"],
            vec!["pace", "2", "100", "99"],
            vec!["pace", "2", "100", "99999999999999999999999999"],
        ] {
            assert!(render_args(&args).is_err(), "{args:?}");
        }
    }

    #[test]
    fn unknown_commands_and_wrong_arity_are_rejected() {
        for args in [
            vec!["--unknown"],
            vec!["status", "extra"],
            vec!["--help", "extra"],
            vec!["pace", "2", "100"],
        ] {
            assert!(render_args(&args).is_err(), "{args:?}");
        }
    }

    #[test]
    fn inspect_stream_command_reads_stdin_and_reports_invalid_arguments() {
        let mut fixture = b"AF01RGBA".to_vec();
        for n in [1u32, 1, 4, 4] {
            fixture.extend_from_slice(&n.to_le_bytes());
        }
        fixture.extend_from_slice(&0u64.to_le_bytes());
        fixture.extend_from_slice(b"RGBA");
        let args = ["inspect-stream", "--count", "1"].map(OsString::from);
        let mut output = Vec::new();
        assert!(run(&args, &mut std::io::Cursor::new(fixture), &mut output).is_ok());
        assert!(String::from_utf8(output)
            .unwrap()
            .ends_with("validated_frames=1\n"));
        for args in [
            vec!["inspect-stream"],
            vec!["inspect-stream", "--count", "0"],
            vec!["inspect-stream", "--count", "121"],
            vec!["inspect-stream", "--count", "1", "--multiplier", "5"],
            vec!["inspect-stream", "--count", "1", "--extra", "2"],
        ] {
            let args: Vec<OsString> = args.iter().map(OsString::from).collect();
            let mut input = std::io::Cursor::new(b"unused");
            assert!(run(&args, &mut input, &mut Vec::new()).is_err());
            assert_eq!(input.position(), 0);
        }
    }

    #[test]
    fn analyze_stream_command_processes_pixels_but_inspect_does_not() {
        let mut fixture = Vec::new();
        for pts in [0u64, 60] {
            fixture.extend_from_slice(b"AF01RGBA");
            for n in [1u32, 1, 4, 4] {
                fixture.extend_from_slice(&n.to_le_bytes());
            }
            fixture.extend_from_slice(&pts.to_le_bytes());
            fixture.extend_from_slice(b"RGBA");
        }
        for command in ["inspect-stream", "analyze-stream"] {
            let args = [command, "--count", "2"].map(OsString::from);
            let mut output = Vec::new();
            assert!(run(&args, &mut std::io::Cursor::new(&fixture), &mut output).is_ok());
            let output = String::from_utf8(output).unwrap();
            assert_eq!(
                output.contains("analysis=cpu_reference"),
                command == "analyze-stream"
            );
            if command == "analyze-stream" {
                assert!(output.contains("motion=primed"));
                assert!(output.contains("mean_diff=0"));
                assert!(output.contains("is_static=true"));
            }
            assert!(output.ends_with("validated_frames=2\n"));
        }
    }

    #[test]
    fn non_utf8_arguments_report_an_error_instead_of_panicking() {
        use std::os::unix::ffi::OsStringExt;
        assert!(render(&[OsString::from_vec(vec![0xff])]).is_err());
    }
}

use std::ffi::OsString;
use std::process::ExitCode;
mod frame_analysis;
mod frame_stream;
mod pacing;

const USAGE: &str = "Ally FrameGen: experimental Linux port
\
Usage: ally_fg [--help | --version | status | pace MULTIPLIER PREVIOUS_NS CURRENT_NS | {inspect-stream|analyze-stream} --count N [--multiplier M]]
\
  status       Report currently implemented Linux components
\
  pace         Calculate synthetic 2X/3X/4X extrapolation deadlines from
\
               increasing timestamps in one monotonic nanosecond clock
\
               (250 ms maximum capture gap). Does not generate frames.
\
  inspect-stream  Read 1..120 bounded AF01/RGBA records on stdin, print metadata
\
                  and synthetic source-PTS predictions (2X default, M=2..4).
\
                  No pixel output. Require producer EOF.
\
  analyze-stream  Same input, with CPU reference 384x256 planar RGB downscale
\
                  and motion/idle metrics. Not GPU parity, inference or rendering.
\
No live frame generation backend is available yet.";

const MAX_CAPTURE_GAP_NS: u64 = 250_000_000;

fn render(args: &[OsString]) -> Result<String, String> {
    let args: Vec<&str> = args
        .iter()
        .map(|arg| {
            arg.to_str()
                .ok_or_else(|| "arguments must be valid UTF-8".to_owned())
        })
        .collect::<Result<_, _>>()?;
    match args.as_slice() {
        [] | ["--help"] | ["-h"] => Ok(USAGE.to_owned()),
        ["--version"] | ["-V"] => Ok(format!("ally_fg {} (Linux)", env!("CARGO_PKG_VERSION"))),
        ["status"] => Ok("Linux port: early development
\
            capture: not implemented
\
            inference: not implemented
\
            presentation: not implemented
\
            frame pacing: synthetic timestamp validation only
\
            AF01 stream: bounded offline inspection and source-PTS predictions
\
            CPU frame analysis: optional reference downscale and motion metrics"
            .to_owned()),
        ["pace", multiplier, previous_ns, current_ns] => {
            let multiplier = multiplier
                .parse::<u8>()
                .map_err(|_| "multiplier must be 2, 3 or 4".to_owned())?;
            let previous_ns = previous_ns.parse::<u64>().map_err(|_| {
                "previous timestamp must be an unsigned 64-bit nanosecond value".to_owned()
            })?;
            let current_ns = current_ns.parse::<u64>().map_err(|_| {
                "current timestamp must be an unsigned 64-bit nanosecond value".to_owned()
            })?;
            let plan = pacing::extrapolation_schedule(
                previous_ns,
                current_ns,
                multiplier,
                MAX_CAPTURE_GAP_NS,
            )
            .map_err(|err| err.to_string())?;
            let deadlines = plan
                .generated_deadlines_ns()
                .iter()
                .map(u64::to_string)
                .collect::<Vec<_>>()
                .join(",");
            Ok(format!(
                "generated_deadlines_ns={deadlines}
next_real_estimate_ns={}",
                plan.next_real_estimate_ns
            ))
        }
        _ => Err("unknown command or incorrect argument count; use --help".to_owned()),
    }
}

fn run(
    args: &[OsString],
    reader: &mut impl std::io::Read,
    writer: &mut impl std::io::Write,
) -> Result<(), String> {
    if args
        .first()
        .is_some_and(|arg| arg == "inspect-stream" || arg == "analyze-stream")
    {
        let args: Vec<&str> = args
            .iter()
            .map(|arg| {
                arg.to_str()
                    .ok_or_else(|| "arguments must be valid UTF-8".to_owned())
            })
            .collect::<Result<_, _>>()?;
        let (count, multiplier) = match args.as_slice() {
            [_, "--count", count] => (*count, "2"),
            [_, "--count", count, "--multiplier", multiplier] => (*count, *multiplier),
            _ => {
                return Err(format!(
                    "usage: ally_fg {} --count N [--multiplier M]",
                    args[0]
                ))
            }
        };
        let count = count
            .parse::<usize>()
            .map_err(|_| "count must be 1..120".to_owned())?;
        let multiplier = multiplier
            .parse::<u8>()
            .map_err(|_| "multiplier must be 2, 3 or 4".to_owned())?;
        return if args[0] == "analyze-stream" {
            frame_stream::analyze_stream(reader, writer, count, multiplier)
        } else {
            frame_stream::inspect_stream(reader, writer, count, multiplier)
        };
    }
    let output = render(args)?;
    writeln!(writer, "{output}").map_err(|error| format!("cannot write output: {error}"))?;
    writer
        .flush()
        .map_err(|error| format!("cannot flush output: {error}"))
}

pub(crate) fn main() -> ExitCode {
    let args = std::env::args_os().skip(1).collect::<Vec<_>>();
    match run(
        &args,
        &mut std::io::stdin().lock(),
        &mut std::io::stdout().lock(),
    ) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("ally_fg: {error}");
            ExitCode::from(2)
        }
    }
}
