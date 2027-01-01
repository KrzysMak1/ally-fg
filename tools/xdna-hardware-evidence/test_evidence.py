from copy import deepcopy
import io
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import evidence

BDF = "0000:01:00.1"
PID = 123


def report():
    return {
        "schema_version": {"schema": "JSON"},
        "devices": [{"interface_type": "pcie", "device_id": BDF, "aie_partitions": {
            "partitions": [{"start_col": "0", "num_cols": "4", "hw_contexts": [
                {"pid": str(PID), "context_id": "1", "status": "Active",
                 "command_submissions": "10", "command_completions": "10", "errors": "0"},
                {"pid": "999", "process_name": "unrelated", "context_id": "1", "status": "Idle",
                 "command_submissions": "0", "command_completions": "0", "errors": "0"},
            ]}]
        }}]
    }


def snapshot(phase):
    rows = evidence.contexts(report(), BDF, PID)
    if phase == "after":
        rows[0]["command_submissions"] += 4
        rows[0]["command_completions"] += 4
    return dict(schema=evidence.SCHEMA, origin="synthetic_fixture",
                process={"pid": PID, "start_ticks": 45, "boot_id": "a"*8+"-aaaa-aaaa-aaaa-"+"a"*12},
                device={"bdf": BDF, "vendor": "0x1022", "device": "0x17f0", "driver": "amdxdna"},
                sample_begin_monotonic_ns=30 if phase == "after" else 1,
                sample_end_monotonic_ns=31 if phase == "after" else 2,
                report_sha256="b"*64, xrt_selector=["--format", "JSON"], contexts=rows)


class ReportTests(unittest.TestCase):
    def test_only_target_context(self):
        rows = evidence.contexts(report(), BDF, PID)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {"context_id":1, "command_submissions":10,
                                   "command_completions":10, "errors":0,
                                   "partition_start":0,"partition_columns":4})
        self.assertNotIn("process_name", rows[0])

    def test_missing_unknown_and_mixed_device(self):
        for mutation in ("wrong_bdf", "missing", "unknown_schema", "duplicate", "two_devices", "unknown_status",
                         "unknown_counter", "bad_completion"):
            with self.subTest(mutation=mutation):
                data = report()
                dev = data["devices"][0]
                entries = dev["aie_partitions"]["partitions"][0]["hw_contexts"]
                if mutation == "wrong_bdf":
                    dev["device_id"] = "0000:02:00.1"
                elif mutation == "missing":
                    entries.pop(0)
                elif mutation == "unknown_schema":
                    data["schema_version"]["schema"] = "future"
                elif mutation == "duplicate":
                    entries.append(deepcopy(entries[0]))
                elif mutation == "two_devices":
                    data["devices"].append(deepcopy(dev))
                elif mutation == "unknown_status":
                    entries[0]["status"] = "N/A"
                elif mutation == "unknown_counter":
                    entries[0]["command_submissions"] = "N/A"
                else:
                    entries[0]["command_completions"] = "11"
                with self.assertRaises(ValueError):
                    evidence.contexts(data, BDF, PID)

    def test_bounded_report_bytes(self):
        path = Mock()
        path.open.return_value = io.BytesIO(b"x" * 17)
        with patch.object(evidence, "MAX_JSON_BYTES", 16):
            with self.assertRaisesRegex(ValueError, "size limit"):
                evidence.read_json_bytes(path)
            with self.assertRaisesRegex(ValueError, "size limit"):
                evidence.decode(b"x" * 17)

    def test_bounded_help(self):
        real_popen = subprocess.Popen
        def redirect(code):
            return lambda args, **kwargs: real_popen([sys.executable, "-c", code], **kwargs)
        with patch.object(evidence.subprocess, "Popen", side_effect=redirect("print('--format')")):
            self.assertIn("--format", evidence.examine_help("fixture"))
        with patch.object(evidence, "MAX_HELP_BYTES", 16), \
                patch.object(evidence.subprocess, "Popen", side_effect=redirect("print('x'*17)")):
            with self.assertRaisesRegex(ValueError, "size limit"):
                evidence.examine_help("fixture")

    def test_duplicate_json_keys(self):
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            evidence.decode('{"foo":1,"foo":2}')


class CompareTests(unittest.TestCase):
    def test_fixture_consistency_is_not_hardware_pass(self):
        result = evidence.compare(snapshot("before"), snapshot("after"), 10, 20)
        self.assertEqual(result["status"], "fixture_consistent")
        self.assertEqual(result["context_deltas"], [{"context_id":1,"submitted":4,"completed":4}])
        self.assertFalse(result["npu_only_verified"])
        self.assertFalse(result["hardware_attestation"])

    def test_reject_private_extra_identity_fields(self):
        for identity in ("process", "device"):
            before, after = snapshot("before"), snapshot("after")
            before[identity]["unrelated_private"] = "private fixture"
            after[identity]["unrelated_private"] = "private fixture"
            with self.assertRaisesRegex(ValueError, "unexpected .* identity fields"):
                evidence.compare(before, after, 10, 20)

    def test_reject_bad_evidence(self):
        for mutation in ("different_pid", "different_boot", "different_start", "wrong_device",
                         "mixed_origin", "unknown_context", "partition_change", "errors", "reset",
                         "inflight_before", "inflight_after", "zero", "late_baseline", "early_after"):
            with self.subTest(mutation=mutation):
                before, after = snapshot("before"), snapshot("after")
                start, end = 10, 20
                if mutation == "different_pid":
                    after["process"]["pid"] += 1
                elif mutation == "different_boot":
                    after["process"]["boot_id"] = "c"*36
                elif mutation == "different_start":
                    after["process"]["start_ticks"] += 1
                elif mutation == "wrong_device":
                    after["device"]["bdf"] = "0000:02:00.1"
                elif mutation == "mixed_origin":
                    after["origin"] = "local_xrt_snapshot"
                elif mutation == "unknown_context":
                    after["contexts"][0]["context_id"] = 2
                elif mutation == "partition_change":
                    after["contexts"][0]["partition_start"] = 1
                elif mutation == "errors":
                    after["contexts"][0]["errors"] = 1
                elif mutation == "reset":
                    after["contexts"][0]["command_submissions"] = 1
                    after["contexts"][0]["command_completions"] = 1
                elif mutation == "inflight_before":
                    before["contexts"][0]["command_submissions"] += 1
                elif mutation == "inflight_after":
                    after["contexts"][0]["command_submissions"] += 1
                elif mutation == "zero":
                    after["contexts"] = deepcopy(before["contexts"])
                elif mutation == "late_baseline":
                    start = 1
                else:
                    end = 32
                with self.assertRaises(ValueError):
                    evidence.compare(before, after, start, end)


if __name__ == "__main__":
    unittest.main()
