#!/usr/bin/env python3
"""Compile unchanged Ally-FG HLSL to validated Vulkan SPIR-V (offline only)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TARGET = "vulkan1.1"
TOOLS = ("glslangValidator", "spirv-val", "spirv-dis")
# Vulkan descriptor set 0 combines D3D's separate t/s/b register namespaces.
TEXTURES = ("t0", "t1", "t2", "t3", "t4", "td1", "td0")
ENTRIES = {
    "vs_main": ("vert", ()),
    "ps_downscale": ("frag", (0, 7)),
    "ps_copy": ("frag", (0, 1, 7, 8)),
    "ps_extrap": ("frag", (0, 1, 2, 5, 7, 8)),
    "ps_dualpyr_4tap": ("frag", tuple(range(9))),
}
PARAMS = (
    ("uRes", 0, "float2"), ("uMode", 8, "int"), ("uShowFps", 12, "int"),
    ("uRealFps", 16, "int"), ("uOutFps", 20, "int"), ("uAlpha", 24, "float"),
    ("uModeIdx", 28, "int"), ("uSplit", 32, "int"), ("uMenuOpen", 36, "int"),
    ("uMenuSel", 40, "int"), ("uFlags", 44, "int"), ("uVer", 48, "int4"),
    ("uGraph", 64, "float4[16]"),
)
PARAMS_SIZE = 320


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    result = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"{args[0]} failed ({result.returncode}):\n{result.stdout}{result.stderr}")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return result.stdout


def reflection(assembly, entry):
    """Check SPIR-V's actual interface, not just HLSL register declarations."""
    stage, expected_bindings = ENTRIES[entry]
    model = "Vertex" if stage == "vert" else "Fragment"
    records = {}
    decorations = {}
    offsets = {}
    names = {}
    members = {}
    entrypoints = []
    modes = []
    for line in assembly.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        tokens = line.split()
        if len(tokens) >= 3 and tokens[1] == "=":
            records[tokens[0]] = tokens[2:]
        elif tokens[0] == "OpName":
            names[tokens[1]] = " ".join(tokens[2:]).strip('"')
        elif tokens[0] == "OpDecorate":
            decorations.setdefault(tokens[1], {})[tokens[2]] = tokens[3:]
        elif tokens[0] == "OpMemberName":
            members[(tokens[1], int(tokens[2]))] = " ".join(tokens[3:]).strip('"')
        elif tokens[0] == "OpMemberDecorate" and tokens[3] == "Offset":
            offsets[(tokens[1], int(tokens[2]))] = int(tokens[4])
        elif tokens[0] == "OpEntryPoint":
            entrypoints.append(tokens[1:])
        elif tokens[0] == "OpExecutionMode":
            modes.append(tokens[1:])
    require(len(entrypoints) == 1 and entrypoints[0][:1] == [model]
            and entrypoints[0][2] == '"' + entry + '"', f"{entry}: incorrect entry point")
    entry_id = entrypoints[0][1]
    require(not any(x == ["OpTypeFloat", "16"] for x in records.values()),
            f"{entry}: unexpected native float16 capability in portable profile")

    def vartype(var, storage):
        var_record = records.get(var, [])
        require(len(var_record) >= 3 and var_record[0] == "OpVariable" and var_record[2] == storage,
                f"{entry}: invalid {storage} variable {var}")
        pointer = records.get(var_record[1], [])
        require(len(pointer) == 3 and pointer[:2] == ["OpTypePointer", storage],
                f"{entry}: invalid pointer for {var}")
        return pointer[2]

    def type_name(identifier):
        info = records.get(identifier, [])
        if info == ["OpTypeFloat", "32"]:
            return "float"
        if info == ["OpTypeInt", "32", "1"]:
            return "int"
        if info and info[0] == "OpTypeVector":
            return type_name(info[1]) + info[2]
        if info and info[0] == "OpTypeArray":
            count = records.get(info[2], [])
            require(len(count) == 3 and count[0] == "OpConstant",
                    f"{entry}: Params array length is not constant")
            require(decorations.get(identifier, {}).get("ArrayStride") == ["16"],
                    f"{entry}: Params array stride changed")
            return type_name(info[1]) + "[" + count[2] + "]"
        return "unknown"

    def params_layout(struct):
        types = records.get(struct, [])
        require(names.get(struct) == "Params" and decorations.get(struct, {}).get("Block") == []
                and types[:1] == ["OpTypeStruct"] and len(types) == len(PARAMS) + 1,
                f"{entry}: Params block type changed")
        for idx, (name, offset, expected_type) in enumerate(PARAMS):
            require(members.get((struct, idx)) == name and offsets.get((struct, idx)) == offset
                    and type_name(types[idx + 1]) == expected_type,
                    f"{entry}: Params member {name} has unexpected type, name or offset")

    def interface(storage, decoration, value, expected_type):
        variables = [var for var in entrypoints[0][3:]
                     if records.get(var, [])[:1] == ["OpVariable"]
                     and records[var][2] == storage
                     and decorations.get(var, {}).get(decoration) == [value]]
        require(len(variables) == 1 and type_name(vartype(variables[0], storage)) == expected_type,
                f"{entry}: unexpected {storage} {decoration} {value} interface")

    if stage == "vert":
        interface("Output", "BuiltIn", "Position", "float4")
        interface("Output", "Location", "0", "float2")
        # VertexIndex is the only vertex input (no vertex buffer).
        vertex_indices = [var for var in entrypoints[0][3:]
                          if decorations.get(var, {}).get("BuiltIn") == ["VertexIndex"]]
        require(len(vertex_indices) == 1 and records.get(vartype(vertex_indices[0], "Input"), [])
                in (["OpTypeInt", "32", "0"], ["OpTypeInt", "32", "1"]),
                f"{entry}: missing valid VertexIndex")
    else:
        require([entry_id, "OriginUpperLeft"] in modes, f"{entry}: unexpected fragment origin")
        interface("Input", "Location", "0", "float2")
        interface("Output", "Location", "0", "float4")
        if entry != "ps_downscale":
            interface("Input", "BuiltIn", "FragCoord", "float4")

    descriptors = {}
    for var, deco in decorations.items():
        if "Binding" not in deco and "DescriptorSet" not in deco:
            continue
        require(deco.get("DescriptorSet") == ["0"] and len(deco.get("Binding", [])) == 1,
                f"{entry}: descriptor contract requires set 0 and an explicit binding")
        binding = int(deco["Binding"][0])
        require(binding in expected_bindings and binding not in descriptors,
                f"{entry}: descriptor contract unexpected or duplicate binding {binding}")
        if binding < 7:
            require(names.get(var) == TEXTURES[binding],
                    f"{entry}: descriptor contract wrong texture at binding {binding}")
            image_type = records.get(vartype(var, "UniformConstant"), [])
            require(len(image_type) == 8 and image_type[0] == "OpTypeImage"
                    and type_name(image_type[1]) == "float"
                    and image_type[2:] == ["2D", "0", "0", "0", "1", "Unknown"],
                    f"{entry}: descriptor contract expected sampled float 2D image")
            name, kind = TEXTURES[binding], "sampled_image"
        elif binding == 7:
            require(names.get(var) == "samp"
                    and records.get(vartype(var, "UniformConstant")) == ["OpTypeSampler"],
                    f"{entry}: descriptor contract expected separate sampler")
            name, kind = "samp", "sampler"
        else:
            params_layout(vartype(var, "Uniform"))
            name, kind = "Params", "uniform_buffer"
        descriptors[binding] = {"set": 0, "binding": binding, "name": name, "type": kind}
    require(tuple(sorted(descriptors)) == expected_bindings,
            f"{entry}: descriptor contract mismatch")
    return [descriptors[binding] for binding in expected_bindings]


def compile_all(source, output):
    require(not output.exists() and not output.is_symlink(),
            f"output directory already exists: {output}")
    tool_paths = {}
    for tool in TOOLS:
        location = shutil.which(tool)
        require(location is not None, f"missing required tool on PATH: {tool}")
        tool_paths[tool] = location
    source_bytes = source.read_bytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ally-fg-shaders-", dir=output.parent) as temp:
        staging = Path(temp) / "validated"
        staging.mkdir()
        snapshot = Path(temp) / "shaders_dualpyr.hlsl"
        snapshot.write_bytes(source_bytes)
        manifest = {
            "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "target": TARGET,
            "precision": "portable min16float (not required native float16)",
            "viewport": "positive height; vertex output Y inverted by compiler",
            "params_size_bytes": PARAMS_SIZE,
            "params_offsets": {name: offset for name, offset, _ in PARAMS},
            "tools": {name: run([path, "--version"]).strip()
                      for name, path in tool_paths.items()},
            "modules": {},
        }
        for entry, (stage, _) in ENTRIES.items():
            spv = staging / (entry + ".spv")
            assembly_path = staging / (entry + ".spvasm")
            flags = [
                "-D", "-V", "--target-env", TARGET, "-S", stage, "-e", entry,
                "--hlsl-offsets", "--shift-sampler-binding", stage, "7",
                "--shift-UBO-binding", stage, "8",
            ]
            if stage == "vert":
                flags.append("--invert-y")
            run([tool_paths["glslangValidator"], *flags, "-o", spv, snapshot])
            run([tool_paths["spirv-val"], "--target-env", TARGET, spv])
            run([tool_paths["spirv-dis"], spv, "-o", assembly_path])
            descriptors = reflection(assembly_path.read_text(), entry)
            manifest["modules"][entry] = {
                "stage": stage, "sha256": digest(spv), "descriptors": descriptors,
                "compiler_flags": flags,
            }
            print(f"PASS {entry}: validated {TARGET}, {len(descriptors)} descriptors")
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        # Same-filesystem publication after all five modules have passed. Never overwrite.
        require(not output.exists() and not output.is_symlink(),
                f"output directory already exists: {output}")
        staging.rename(output)
    print(f"Compiled and validated five shader modules in {output} (not executed)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "src/shaders_dualpyr.hlsl",
                        help="HLSL source (default: repository's unchanged shaders)")
    parser.add_argument("--output", type=Path, required=True,
                        help="new directory for validated SPIR-V, disassembly and manifest")
    args = parser.parse_args()
    try:
        # Absolute path, without resolving an existing output symlink.
        compile_all(args.source.absolute(), args.output.absolute())
    except (OSError, ValueError) as error:
        print(f"Shader build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
