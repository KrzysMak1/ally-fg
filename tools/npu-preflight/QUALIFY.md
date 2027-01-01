# DualPyr device qualification

From the repository root on the Ally X, activate the matching AMD Linux
environment described in [DEVICE_SMOKE.md](DEVICE_SMOKE.md). Verify that
xrt-smi is on PATH and the three trusted, Linux-compatible embedded
contexts are in the supplied directory. Do not use unverified Windows
artifacts. Run as the gaming user, with no other workload in this process.

```sh
python3 -B tools/npu-preflight/qualify_device.py --models /trusted/linux --run-trusted-linux-contexts
```

The command requires one accessible driver-bound XDNA device. Optionally
pin its address with --bdf 0000:01:00.1 (replace with the actual address).
The installed xrt-smi examine help selects --format JSON or --json default.
Use --abi format or --abi json to require one of these advertised options.
A missing aie-partitions report or missing per-process counters blocks
correlation. The tool does not install software or elevate privileges.

Two moving synthetic frames prime and warm the original three-stage
pipeline. Two read-only XRT samples bracket five additional ready pairs
(--repeats 1 through 20). All sessions stay alive for both samples.
Monotonic times cover host work and output checks as well as inference.
Every tracked context must advance equally in submissions and completions
with zero errors. A context change, idle context, mixed ORT assignment,
bad output or invalid timing rejects the run.

* Exit 1 means REJECT. The JSON stage identifies where to investigate.
  Device means check amdxdna and user access. XRT means check tool and ABI.
  Admission means check runtime, provider, model and strict assignment.
  Baseline or final_snapshot means check the XRT report and counter support.
  Supervisor failures include a 180-second deadline or over 1 MiB of logs.
* Exit 2 means HOLD. Device activity correlates with this process during
  the workload. There is no automatic NPU-only pass. Missing provider
  reports remain unknown. Even three complete zero-CPU summaries cannot
  be bound reliably to individual graphs by console text alone.

The parser recognizes the [AMD quicktest stat.cpp layout](https://ryzenai.docs.amd.com/en/latest/linux.html).
Positive VITIS_EP_CPU counts reject the run. Obtain matching per-graph
provider traces before claiming all model operators ran on hardware.
No frames, model data, raw diagnostic logs, other processes or boot IDs
are printed. XRT writes temporary reports in private scratch that is
removed after the run. Native providers may maintain their own caches.
