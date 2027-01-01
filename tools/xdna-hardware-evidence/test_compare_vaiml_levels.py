import hashlib
import io
import json
import os
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
import unittest
from unittest.mock import patch
import compare_vaiml_levels as c

PROCESS=dict(pid=123,start_ticks=17,boot_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
DEVICE={"bdf":"0000:c4:00.1","device":"0x17f0","vendor":"0x1022","driver":"amdxdna"}


def trial(level,pid=123):
    return dict(status="correlated_rife_xdna_activity",model_sha256=c.q.PINNED_MODEL,
                requested_vaiml_level=level,config_sha256=hashlib.sha256(c.native.vaiml_bytes(level)).hexdigest(),
                measured_runs=2,warmup_runs=1,input_kind="deterministic_synthetic_rgb",
                compiler_options_effective_verified=False,npu_only_verified=False,hardware_attestation=False,
                bf16_reference_compared=False,live_pipeline_verified=False,
                compiler=dict(all=3,npu=3,cpu=0,vitis_ep_cpu=0,sha256="a"*64),
                profile=dict(verified_runs=3,sha256="b"*64),before_report_sha256="c"*64,after_report_sha256="d"*64,
                context_evidence=dict(status="correlated_counter_activity",device=DEVICE,process=dict(pid=pid,start_ticks=17,boot_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),workload_start_monotonic_ns=100,workload_end_monotonic_ns=200,
                    hardware_attestation=False,npu_only_verified=False,context_deltas=[dict(context_id=1,submitted=2,completed=2)]),
                inference_latency_ns=dict(min=10,median=12,max=15,samples=2))


class Comparison(unittest.TestCase):
    def test_failed_json_write_never_publishes_final(self):
        with tempfile.TemporaryDirectory() as work:
            output=Path(work)/"comparison.json"
            def fail(record,out,**kwargs):
                out.write("partial")
                raise OSError("injected write")
            args=["compare_vaiml_levels.py","--model","unused","--bdf",DEVICE["bdf"],"--abi","format","--output",str(output)]
            with patch.object(c.sys,"argv",args),patch.object(c,"compare",return_value={}),patch.object(c.json,"dump",side_effect=fail),redirect_stderr(io.StringIO()):
                self.assertEqual(c.main(),1)
            self.assertFalse(output.exists())
            self.assertEqual(list(Path(work).iterdir()),[])

    def test_same_pid_different_start_identity_refused(self):
        for field,value in (("start_ticks",18),("boot_id","bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")):
            record=trial(1);record["context_evidence"]["process"][field]=value
            with self.assertRaises(ValueError):c.validate_trial(record,1,DEVICE,PROCESS,2)

    def test_atomic_no_replace_and_mode(self):
        with tempfile.TemporaryDirectory() as work:
            output=Path(work)/"comparison.json"
            output.write_text("existing")
            with self.assertRaises(FileExistsError):c.publish(output,{"new":True})
            self.assertEqual(output.read_text(),"existing")
            self.assertEqual(list(Path(work).iterdir()),[output])
            output.unlink();c.publish(output,{"new":True})
            self.assertEqual(json.loads(output.read_text()),{"new":True})
            self.assertEqual(output.stat().st_mode&0o777,0o600)
            self.assertEqual(list(Path(work).iterdir()),[output])

    def test_real_owned_neutral_subprocess_identity(self):
        # Run an actual short-lived local neutral child, not vendor/model.
        # It emits synthetic structured evidence plus its real /proc identity;
        # production wrapper independently reads the unreaped child's identity.
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);script=root/"fixture.py"
            directory=str(Path(c.evidence.__file__).resolve().parent)
            script.write_text("import argparse,json,os,sys\n"+
                f"sys.path.insert(0,{directory!r})\nimport evidence\n"+
                "p=argparse.ArgumentParser();p.add_argument('--output');args,_=p.parse_known_args()\n"+
                f"record={trial(1)!r}\n"+
                "record['context_evidence']['process']=evidence.proc_identity(os.getpid())\n"+
                "with open(args.output,'x') as out: json.dump(record,out)\n")
            with patch.object(c.q,"__file__",str(script)),patch.object(c.native,"terminate_owned_group",wraps=c.native.terminate_owned_group) as cleanup:
                result=c.run_trial(Path("unused"),DEVICE["bdf"],"format",2,1,root/"trial.json",5,DEVICE)
            identity=result["context_evidence"]["process"]
            self.assertGreater(identity["start_ticks"],0)
            self.assertNotEqual(identity["pid"],os.getpid())
            self.assertEqual(cleanup.call_count,1)
            self.assertEqual(cleanup.call_args.args[0].returncode,0)

    def test_strict_trial(self):
        self.assertEqual(c.validate_trial(trial(1),1,DEVICE,PROCESS,2)["requested_vaiml_level"],1)
        for field in ("config_sha256","model_sha256","hardware_attestation","requested_vaiml_level","profile","context_evidence"):
            record=trial(1);record[field]=None
            with self.assertRaises((ValueError,TypeError,AttributeError,KeyError)):c.validate_trial(record,1,DEVICE,PROCESS,2)
        record=trial(1);record["compiler"]["cpu"]=1
        with self.assertRaises(ValueError):c.validate_trial(record,1,DEVICE,PROCESS,2)
        record=trial(1);record["context_evidence"]["context_deltas"][0]["completed"]=0
        with self.assertRaises(ValueError):c.validate_trial(record,1,DEVICE,PROCESS,2)
        with self.assertRaises(ValueError):c.validate_trial(trial(1),1,DEVICE,dict(PROCESS,pid=124),2)

    def test_three_distinct_trials_no_claim(self):
        calls=[]
        def run(model,bdf,abi,count,level,path,timeout,device):
            calls.append((level,path));self.assertFalse(path.exists());return trial(level)
        with patch.object(c.q,"host_check",return_value=DEVICE),patch.object(c,"run_trial",side_effect=run):
            result=c.compare(Path("unused"),DEVICE["bdf"],"format",2,10)
        self.assertEqual([x[0] for x in calls],[1,2,3]);self.assertEqual(len({x[1] for x in calls}),3)
        self.assertFalse(result["hardware_attestation"]);self.assertFalse(result["compiler_options_effective_verified"])

    def test_stop_first_failure_no_retry(self):
        with patch.object(c.q,"host_check",return_value=DEVICE),patch.object(c,"run_trial",side_effect=[trial(1),ValueError("missing"),trial(3)]) as run:
            with self.assertRaises(ValueError):c.compare(Path("unused"),DEVICE["bdf"],"format",2,10)
            self.assertEqual(run.call_count,2)

    def test_no_device_no_child(self):
        with patch.object(c.q,"host_check",side_effect=c.q.Blocked("HOLD")),patch.object(c,"run_trial") as run:
            with self.assertRaises(c.q.Blocked):c.compare(Path("unused"),DEVICE["bdf"],"format",2,10)
            run.assert_not_called()
