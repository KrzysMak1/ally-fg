#!/usr/bin/env python3
"""Explicit real-target three-level Python VitisAI/XDNA diagnostic, no fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import qualify_rife as q
import evidence
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"npu-model-port"))
import native_rife_admit as native

HEX=re.compile(r"[0-9a-f]{64}\Z")


def positive(value):
    return type(value) is int and value>0


def valid_digest(value):
    return type(value) is str and bool(HEX.fullmatch(value))


def validate_trial(record,level,device,process,count):
    # Child output is independently checked, not arbitrary supplied JSON.
    if (record.get("status")!="correlated_rife_xdna_activity" or record.get("model_sha256")!=q.PINNED_MODEL
            or type(record.get("requested_vaiml_level")) is not int or record["requested_vaiml_level"]!=level
            or record.get("config_sha256")!=hashlib.sha256(native.vaiml_bytes(level)).hexdigest()
            or type(record.get("measured_runs")) is not int or record["measured_runs"]!=count
            or type(record.get("warmup_runs")) is not int or record["warmup_runs"]!=1
            or record.get("input_kind")!="deterministic_synthetic_rgb"
            or any(record.get(k) is not False for k in ("compiler_options_effective_verified","npu_only_verified",
                       "hardware_attestation","bf16_reference_compared","live_pipeline_verified"))):
        raise ValueError("unexpected trial identity")
    compiler=record["compiler"];profile=record["profile"];context=record["context_evidence"];timing=record["inference_latency_ns"]
    if (not positive(compiler.get("all")) or type(compiler.get("npu")) is not int or compiler["npu"]!=compiler["all"]
            or any(type(compiler.get(k)) is not int or compiler[k]!=0 for k in ("cpu","vitis_ep_cpu"))
            or type(profile.get("verified_runs")) is not int or profile["verified_runs"]!=count+1
            or not all(valid_digest(x) for x in (compiler.get("sha256"),profile.get("sha256"),
                            record.get("before_report_sha256"),record.get("after_report_sha256")))
            or context.get("status")!="correlated_counter_activity" or context.get("device")!=device
            or type(context.get("process",{}).get("pid")) is not int or context["process"]!=process
            or not positive(context["process"].get("start_ticks"))
            or not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}",context["process"].get("boot_id",""))
            or not positive(context.get("workload_start_monotonic_ns")) or not positive(context.get("workload_end_monotonic_ns"))
            or context["workload_end_monotonic_ns"]<=context["workload_start_monotonic_ns"]
            or context.get("hardware_attestation") is not False
            or context.get("npu_only_verified") is not False):
        raise ValueError("invalid compiler/profile/physical evidence")
    rows=context.get("context_deltas")
    if (type(rows) is not list or not rows or len(rows)>256
            or any(type(x) is not dict or type(x.get("context_id")) is not int or type(x.get("submitted")) is not int
                   or type(x.get("completed")) is not int or x["submitted"]<0 or x["completed"]!=x["submitted"] for x in rows)
            or len({x["context_id"] for x in rows})!=len(rows) or not any(x["completed"]>0 for x in rows)):
        raise ValueError("missing balanced XDNA deltas")
    if (type(timing.get("samples")) is not int or timing["samples"]!=count or not all(positive(timing.get(k)) for k in ("min","median","max"))
            or not timing["min"]<=timing["median"]<=timing["max"]):
        raise ValueError("invalid timing")
    return record


def run_trial(model,bdf,abi,count,level,output,timeout,device):
    child=subprocess.Popen([sys.executable,"-B",str(Path(q.__file__).resolve()),"--model",str(model),
        "--bdf",bdf,"--abi",abi,"--pairs",str(count),"--vaiml-level",str(level),"--output",str(output)],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    try:
        native.wait_leader_unreaped(child,timeout)
        # The unreaped owned leader still reserves its exact PID. Bind the
        # parent-observed start ticks and boot identity before group cleanup.
        process=evidence.proc_identity(child.pid)
    finally:
        status=native.terminate_owned_group(child)
    if status!=0:
        raise ValueError("physical trial failed")
    raw=native.bounded_read(output,1<<20)
    record=json.loads(raw,object_pairs_hook=evidence.unique_object)
    return validate_trial(record,level,device,process,count)


def compare(model,bdf,abi,count,timeout):
    if type(count) is not int or not 1<=count<=q.MAX_PAIRS or type(timeout) is not int or not 1<=timeout<=3600:
        raise ValueError("bounded trial parameters required")
    device=q.host_check(bdf)
    if device.get("device")!="0x17f0" or device.get("driver")!="amdxdna" or device.get("vendor")!="0x1022":
        raise ValueError("selected XDNA family not admitted")
    records=[]
    with tempfile.TemporaryDirectory(prefix="ally-vaiml-levels-") as temp:
        for level in (1,2,3):
            if q.host_check(bdf)!=device:
                raise ValueError("device identity changed")
            records.append(run_trial(model,bdf,abi,count,level,Path(temp)/f"level-{level}.json",timeout,device))
        if q.host_check(bdf)!=device:
            raise ValueError("device identity changed")
    return dict(status="three_requested_vaiml_levels_correlated_xdna_activity",
                method="separate_python_vitisai_sessions_fresh_caches",model_sha256=q.PINNED_MODEL,
                levels=records,comparison_only=True,hardware_attestation=False,npu_only_verified=False,
                compiler_options_effective_verified=False,bf16_reference_compared=False,live_pipeline_verified=False)


def publish(output,result):
    # Complete private same-directory file first. Hardlink publishes the
    # finished inode atomically and refuses any existing final name, even
    # if another process created it since the initial output-path check.
    fd,temp=tempfile.mkstemp(prefix=".ally-vaiml-",suffix=".tmp",dir=output.parent)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(result,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
        os.link(temp,output,follow_symlinks=False)
    finally:
        os.unlink(temp)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True,type=Path);p.add_argument("--bdf",required=True)
    p.add_argument("--abi",choices=("format","json"),required=True);p.add_argument("--pairs",type=int,default=16)
    p.add_argument("--trial-timeout",type=int,default=1800);p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    try:
        if args.output.exists() or args.output.is_symlink():raise ValueError("new local output required")
        result=compare(args.model,args.bdf,args.abi,args.pairs,args.trial_timeout)
        publish(args.output,result)
    except Exception as error:
        print(f"HOLD: VAIML comparison unavailable ({type(error).__name__})",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":raise SystemExit(main())
