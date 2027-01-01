#!/usr/bin/env python3
"""Read-only local prerequisites snapshot, not target qualification or launch."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(TOOLS / "xdna-cachyos-runtime"))
from runtime import preflight as host_preflight
sys.path.insert(0,str(TOOLS / "developer-package"))
from inventory import collect as component_collect

INVENTORY_FLAGS = ("binary_source_attested", "loader_resolved", "model_inference_verified",
                   "physical_hardware_verified", "steam_integration_verified", "presentation_verified",
                   "installed", "activated")
FUTURE_GATES = {
    "physical_handheld_identity": "Confirm actual ROG Xbox Ally X / Z2 Extreme; PCI ID is not a unique model.",
    "native_sdk_provider": "Explicit trusted AMD SDK API25/VitisAI/native-Python/BDF gate.",
    "pinned_model_compiler": "Exact trained model, fresh all=NPU BF16 compiler/graph admission; no CPU fallback.",
    "attributable_xdna": "Same-session positive balanced XRT counters and per-run VitisAI profile on physical XDNA.",
    "actual_decky_qam": "Non-root Decky compatibility, current preferences, historical status only.",
    "exact_game_source": "Owner-controlled per-AppID launch lease and independent live source/epoch binding.",
    "actual_viewport_host": "Direct host peer and Wayland globals/viewport semantics; metadata alone insufficient.",
    "vulkan_import_retirement": "Exact target GPU/DRM device, modifier/feature/export/import and fence/release lifetime.",
    "pre_handoff_reservation": "Actual source lease and ordered M-before-B reservation/cancellation.",
    "live_quality_acceptance": "Actual gameplay quality, 1% lows, latency, VRR, power and disable/rollback.",
}


def exact_os_id(raw):
    # No shell parsing or arbitrary OS release fields in the output.
    if type(raw) is not str:
        return None
    ids = []
    for line in raw.splitlines():
        if line.startswith("ID="):
            value = line[3:]
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            ids.append(value)
    return ids[0] if len(ids) == 1 and re.fullmatch(r"[a-z0-9._-]{1,32}", ids[0]) else None


def matrix(host, components):
    host_ok = (host.get("system") == "Linux" and host.get("machine") == "x86_64"
               and exact_os_id(host.get("os_release")) == "cachyos"
               and host.get("ready_for_vendor_validation") is True
               and host.get("blockers") == [] and host.get("python312_detected") is True
               and bool(host.get("xrt_smi")))
    devs = host.get("devices")
    device_ok = (type(devs) is list and len(devs) == 1 and type(devs[0]) is dict and
                 all(devs[0].get(k) == v for k,v in (
                     ("vendor","0x1022"),("device","0x17f0"),("driver","amdxdna"))) and
                 all(devs[0].get(k) is True for k in ("amdxdna","character_device",
                                                     "device_number_matches","user_rw")))
    flags = components.get("qualification") if type(components) is dict else None
    components_ok = (type(components) is dict and components.get("format") == "allyfg.local-developer-components.v1"
                     and type(flags) is dict and set(flags) == set(INVENTORY_FLAGS)
                     and all(v is False for v in flags.values()))
    def gate(ok, scope):
        return {"status": "PASS" if ok else "HOLD", "scope": scope}
    gates = {
        "host_prerequisites": gate(host_ok, "Existing read-only runtime preflight + CachyOS OS ID; not SDK compatibility."),
        "target_accelerator_snapshot": gate(device_ok, "Single accessible 1022:17f0 amdxdna node/major-minor snapshot; not hardware identity or inference."),
        "component_inventory": gate(components_ok, "Retained CLI/QAM and separate Gamescope bundle inventory only; not source attestation or runtime."),
    }
    gates.update({k:gate(False,reason) for k,reason in FUTURE_GATES.items()})
    return {"format":"allyfg.local-target-prerequisites.v1", "gates":gates,
            "production_ready":False, "actual_physical_test":False, "activated":False}


def collect(component_args):
    try:
        host = host_preflight()
    except (OSError,ValueError,TypeError):
        host = {}
    manifest = None
    if component_args is not None:
        try:
            manifest = component_collect(TOOLS.parent,*component_args)
        except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError,subprocess.SubprocessError):
            pass
    return matrix(host,manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit")
    parser.add_argument("--build-log", type=Path)
    parser.add_argument("--gamescope-bundle", type=Path)
    args = parser.parse_args()
    optional = (args.commit,args.build_log,args.gamescope_bundle)
    if any(v is not None for v in optional) and not all(v is not None for v in optional):
        parser.error("component inventory requires all three options")
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        parser.error("normal user required")
    report = collect(optional if all(v is not None for v in optional) else None)
    print(json.dumps(report,indent=2))
    # Unsupported real integration is a permanent HOLD at this source revision.
    return 3


if __name__=="__main__":
    raise SystemExit(main())
