#!/usr/bin/env python3
"""Read-only Gamescope source/inventory classifier; never connects to a session."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

PINNED_COMMIT="7b1e43e0d713808195b561b1544a9c37ad6ad2a0"
# SHA-256 of exact reviewed upstream source inputs at PINNED_COMMIT.
# No Gamescope code or protocol XML is bundled.
SOURCE_FILES={
    "meson.build":"a3e318c18cf69ad566c534b9fc57446d8826c6674078b2b19a89ab6461598417",
    "LICENSE":"fe04efb56a11cf8c945e18b76e5844ea72437f06984207163c6b79d3b928018d",
    "README.md":"1a31bf052f336565305e0b178fbc1fac4a45dc16547d10e4d735cdad9b7b713f",
    "protocol/gamescope-action-binding.xml":"d48b3d8af7b081ea36e3bca11c2ee657b001dc12fb9425adbc9e4e6956236a88",
    "protocol/gamescope-control.xml":"f3d88f4643a38d39107c63dc5cb9d37ea12a30f0f53a5181935c4ab28bbb95ba",
    "protocol/gamescope-input-method.xml":"da35711f5d1d750bc47931132a89bf34e6b96a72bafc054d34092d3f42358ec4",
    "protocol/gamescope-limiter.xml":"ab9d19c77384b68d0efb04a937df0b26508b61ee3b73f14a8f06a1aab943821f",
    "protocol/gamescope-pipewire.xml":"fe9c78678465c3ad93351573f9efc08bce82ecc92dc931fade235d9a5978f0ca",
    "protocol/gamescope-private.xml":"0c449fe68e4cae304f6c61eb8fcc86915c712dade054c3cc9d6832cdd09a69d8",
    "protocol/gamescope-reshade.xml":"27674188d107db68ce9d8b3c47c98136e3be350fb87dba2d67e598df5a9cde68",
    "protocol/gamescope-swapchain.xml":"3cfe02c69097cff4f6b0c31353800d6a4ac3d35381622ed42e6a00cf291b4bd9",
    "protocol/gamescope-xwayland.xml":"6a0d8a3496016c66a6f123feb2b0d5d9536cb44fe8a946c16106d41117d7d9af",
    "src/pipewire.cpp":"506f2e75c148b9f63c4a2a64e8eccf6ab021c47dfc2b5c1a7c8a65ab19f2fe2c",
    "src/pipewire_gamescope.hpp":"f3c1cd5fd01e891226832f9702137eb7de1e5ef78298a2f9bc1909d2fc372990",
    "src/wlserver.cpp":"490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944",
    "src/steamcompmgr.cpp":"932b0d2250f84c06940ac6c795fab4b270a6de421cababa0d4d7a38a7a865e03",
    "src/Lilypad/Utils/Rc.h":"c1cc70e369dbe49caa4ee3eb40e385ca58027904c1dd42719f96fc21e2aad637",
    "src/Timeline.h":"fc9e3bc5f5a49e86eb6f4e12403900e798812185e3e02d5e34a977094ff7664a",
    "src/Timeline.cpp":"ba2eccbebab7b488c0f861fddbb0f3b746ee052d65df48018bfa41cd87f4a4b7",
    "src/backend.cpp":"f206b5094488dd02ed31eb05117fd8cb1dc28c95e521aa0cabddafd35a3ae7b1",
    "src/steamcompmgr_shared.hpp":"2afe3e51621e9410cfb8ed022d0911ee8606cf49326ebc48b8054c505e3e9874",
    "src/commit.cpp":"3019998670338046078e9a6b63aae313270b208193941f45bf0f32758ee1f26c",
    "src/commit.h":"bdd4542376c4eaa6962d7d738798ceaade95b0a202ed8cc9ca11cf920d0158ef",
    "src/rendervulkan.hpp":"0c83706118994a2d84745dadb7caba563e4441660c39658940050b852c965f3b",
    "src/rendervulkan.cpp":"07e05254e4a7848c5327ff3078e708952ca3cd4702c3f5ddc16fc5bd4728c559",
    "src/Backends/DRMBackend.cpp":"fb23edf3ec8ab1faaa96dfd0d8285964d7ca53024a050b8fe3f462674493d845",
    "src/Backends/WaylandBackend.cpp":"6e75ec904ed47d30b251828e735945a84d2220bb7fe19906be386c375c3fcfd6",
    "src/backend.h":"68703b8a25d6889f0ea2875a6d7854a920837cf5c06132073145c87b4f95910a",
    "src/main.cpp":"cf5d03dfb19ba702dd8ce1b765fb0bbaff99bc7a1b3ae9479500349ba70ebfc3",
    "src/vblankmanager.cpp":"55394b1b428be17cfc202ca240eedb945577d727e363222faa0258ca100facf9",
    "src/vblankmanager.hpp":"d3791e339f9ee28f24f24af939b8acc562d565867b98d3d9c96e67176c542b02",
}

UINT32_MAX=(1<<32)-1
WAYLAND_GLOBAL=re.compile(r"^\s*interface:\s*'([^']+)',\s*version:\s*(\d+),\s*name:\s*(\d+)\s*$")
TRACKED_GLOBALS={
    "gamescope_pipewire","gamescope_swapchain_factory_v2","gamescope_control","gamescope_reshade",
    "wp_presentation","zwp_linux_dmabuf_v1","wp_linux_drm_syncobj_manager_v1",
}


def read_limited(path,limit):
    with path.open("rb") as f:
        data=f.read(limit+1)
    if len(data)>limit:
        raise ValueError(f"{path.name}: file exceeds diagnostic size limit")
    return data


def verify_source(root):
    inputs={}
    for relative,expected in SOURCE_FILES.items():
        data=read_limited(root/relative,4*1024*1024)
        sha=hashlib.sha256(data).hexdigest()
        if sha!=expected:
            raise ValueError(f"{relative}: source drift from reviewed {PINNED_COMMIT}")
        # Store only source inputs needed to inspect interfaces.
        if relative.startswith("protocol/"):
            inputs[relative]=data

    def interface(path,name):
        root=ET.fromstring(inputs[path])
        element=next((x for x in root.findall("interface") if x.get("name")==name),None)
        if element is None:
            raise ValueError(f"{path}: missing interface {name}")
        return {
            "version":int(element.get("version")),
            "requests":[x.get("name") for x in element.findall("request")],
            "events":[x.get("name") for x in element.findall("event")],
            "private": "private Gamescope protocol" in (root.findtext("description") or ""),
        }

    pipe=interface("protocol/gamescope-pipewire.xml","gamescope_pipewire")
    if pipe!={"version":1,"requests":["destroy"],"events":["stream_node"],"private":True}:
        raise ValueError("Pinned PipeWire protocol contract mismatch")
    factory=interface("protocol/gamescope-swapchain.xml","gamescope_swapchain_factory_v2")
    swapchain=interface("protocol/gamescope-swapchain.xml","gamescope_swapchain")
    return {
        "commit":PINNED_COMMIT,
        "source_matches_pinned_inputs":True,
        "matched_files":len(SOURCE_FILES),
        "source_scope":"reviewed inputs only, not a build/runtime attestation",
        "core_license":"BSD-2-Clause; additional third-party notices in LICENSE",
        "pipewire_interface":pipe,
        "pipewire_stream_direction":"OUTPUT",
        "pipewire_capture_scope":"AppID-filterable at pinned revision; not per-surface identity",
        "pipewire_focus_appid_spa_key":"0x70001",
        "swapchain_factory":factory,
        "swapchain":swapchain,
        "stock_generated_frame_ingress":False,
        "full_integration_ready":False,
    }


def globals_from_info(text):
    if not isinstance(text,str):
        raise ValueError("Expected text from wayland-info")
    tracked={}
    names=set()
    for line in text.splitlines():
        if not line.lstrip().startswith("interface:"):
            continue
        match=WAYLAND_GLOBAL.fullmatch(line)
        if not match:
            raise ValueError("Malformed wayland-info interface line")
        interface,version,identifier=match.groups()
        version,identifier=int(version),int(identifier)
        if not 0<version<=UINT32_MAX or not 0<identifier<=UINT32_MAX or identifier in names:
            raise ValueError("Invalid or duplicate Wayland global identity")
        names.add(identifier)
        if interface in TRACKED_GLOBALS:
            if interface in tracked:
                raise ValueError(f"Ambiguous duplicate global {interface}")
            tracked[interface]=version
    if not names:
        raise ValueError("No Wayland global records found")
    return tracked


def inspect_nodes(entries):
    if not isinstance(entries,list):
        raise ValueError("Expected pw-dump JSON array")
    nodes={}
    for obj in entries:
        if not isinstance(obj,dict):
            raise ValueError("Malformed PipeWire dump object")
        if obj.get("type")!="PipeWire:Interface:Node":
            continue
        identifier=obj.get("id")
        if type(identifier) is not int or not 0<identifier<UINT32_MAX or identifier in nodes:
            raise ValueError("Invalid or duplicate PipeWire node ID")
        info=obj.get("info")
        if not isinstance(info,dict) or not isinstance(info.get("props"),dict):
            raise ValueError(f"PipeWire node {identifier} has no readable properties")
        props=info["props"]
        nodes[identifier]=(
            props.get("media.class")=="Video/Source",
            props.get("node.name")=="gamescope",
        )
    return nodes


def inspect_inventory(wayland_text,pipewire_entries,node_id):
    globals_=globals_from_info(wayland_text)
    nodes=inspect_nodes(pipewire_entries)
    video_sources=sorted(i for i,(video,_) in nodes.items() if video)
    named=sorted(i for i,(video,named) in nodes.items() if video and named)
    # A name alone is not an identity: even an explicitly supplied node ID
    # only corroborates a Video/Source record in this offline snapshot.
    selected=None
    if node_id is not None:
        if type(node_id) is not int or not 0<node_id<UINT32_MAX:
            raise ValueError("Invalid operator-supplied node ID")
        if globals_.get("gamescope_pipewire")!=1:
            raise ValueError("Pinned private PipeWire v1 advertisement not present")
        if node_id not in video_sources:
            raise ValueError("Operator-supplied node ID does not match a Video/Source")
        selected=node_id
    gamescope=any(g.startswith("gamescope_") for g in globals_)
    return {
        "gamescope_protocols_advertised":gamescope,
        "advertised_globals":globals_,
        "private_pipewire_global_advertised":"gamescope_pipewire" in globals_,
        "presentation_time_global_advertised":"wp_presentation" in globals_,
        "dmabuf_global_advertised":"zwp_linux_dmabuf_v1" in globals_,
        "drm_syncobj_global_advertised":"wp_linux_drm_syncobj_manager_v1" in globals_,
        "pipewire":{
            "video_source_count":len(video_sources),
            "named_candidates":named,
            "selected_node":selected,
            "selection_scope":"offline candidate only, operator-supplied ID not authenticated",
            "capture_authorized":False,
            "surface_identity_verified":False,
        },
        "runtime_version_verified":False,
        "vrr_active_verified":False,
        "stock_generated_frame_ingress":False,
        "full_integration_ready":False,
        "next_step":"compositor-owned base-plane integration" if gamescope else
                    "verify the intended Gamescope session before integration",
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree",type=Path,help="unpacked reviewed Valve Gamescope source")
    parser.add_argument("--wayland-info",type=Path,help="saved wayland-info text, no live connection")
    parser.add_argument("--pw-dump",type=Path,help="saved pw-dump JSON, no live connection")
    parser.add_argument("--node-id",type=int,help="explicit node ID from trusted compositor-side observation")
    args=parser.parse_args()
    if not args.source_tree and not (args.wayland_info and args.pw_dump):
        parser.error("Provide --source-tree and/or both saved inventory files")
    if bool(args.wayland_info)!=bool(args.pw_dump) or (args.node_id is not None and not args.pw_dump):
        parser.error("Inventory needs both saved files; --node-id is optional for inventory only")
    report={"read_only":True,"network_or_session_access":False}
    try:
        if args.source_tree:
            report["source"]=verify_source(args.source_tree)
        if args.wayland_info:
            text=read_limited(args.wayland_info,8*1024*1024).decode("utf-8")
            nodes=json.loads(read_limited(args.pw_dump,32*1024*1024))
            report["inventory"]=inspect_inventory(text,nodes,args.node_id)
    except (OSError,ValueError) as error:
        print(f"Gamescope evidence rejected: {error}",file=sys.stderr)
        return 1
    print(json.dumps(report,indent=2))
    return 0


if __name__=="__main__":
    sys.exit(main())
