#!/usr/bin/env python3
"""Offline compile and verify the separate RIFE composition shader."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"vulkan-shaders"))
from compile_shaders import run, require, digest, TARGET, TOOLS  # Shared offline compiler helpers.

EXPECTED = {0: "frameA", 1: "frameB", 2: "flowField", 3: "maskField", 7: "linearClamp"}


def check_interface(assembly):
    names, defs, decorations, entries, modes = {}, {}, {}, [], []
    for line in assembly.splitlines():
        t = line.split()
        if not t or t[0].startswith(";"):
            continue
        if len(t) >= 3 and t[1] == "=":
            defs[t[0]] = t[2:]
        elif t[0] == "OpName":
            names[t[1]] = " ".join(t[2:]).strip('"')
        elif t[0] == "OpDecorate":
            decorations.setdefault(t[1], {})[t[2]] = t[3:]
        elif t[0] == "OpEntryPoint":
            entries.append(t[1:])
        elif t[0] == "OpExecutionMode":
            modes.append(t[1:])
    require(len(entries)==1 and entries[0][0]=="Fragment" and entries[0][2]=='"main"',
            "RIFE fragment entry point mismatch")
    entry = entries[0]
    require([entry[1], "OriginUpperLeft"] in modes, "RIFE requires top-left fragment origin")
    actual={}
    for var, deco in decorations.items():
        if "Binding" not in deco and "DescriptorSet" not in deco:
            continue
        require(deco.get("DescriptorSet")==["0"] and len(deco.get("Binding",[]))==1,
                "RIFE descriptor contract requires explicit set 0 binding")
        binding=int(deco["Binding"][0])
        require(binding in EXPECTED and binding not in actual and names.get(var)==EXPECTED[binding],
                f"RIFE descriptor contract invalid binding {binding}")
        variable=defs.get(var,[])
        require(len(variable)>=3 and variable[0]=="OpVariable" and variable[2]=="UniformConstant",
                "RIFE descriptor contract requires UniformConstant")
        pointer=defs.get(variable[1],[])
        require(len(pointer)==3 and pointer[:2]==["OpTypePointer","UniformConstant"],
                "RIFE descriptor contract pointer mismatch")
        kind=defs.get(pointer[2],[])
        if binding==7:
            require(kind==["OpTypeSampler"],"RIFE descriptor contract requires a separate sampler")
        else:
            require(len(kind)==8 and kind[0]=="OpTypeImage"
                    and defs.get(kind[1])==["OpTypeFloat","32"]
                    and kind[2:]==["2D","0","0","0","1","Unknown"],
                    "RIFE descriptor contract requires sampled float32 2D image")
        actual[binding]=EXPECTED[binding]
    require(actual==EXPECTED, "RIFE descriptor contract incomplete")
    require(not any(d==["OpTypeFloat","16"] for d in defs.values()),
            "RIFE expects float32 shader arithmetic")

    def io(storage,deco,value,lanes):
        variables=[v for v in entry[3:] if decorations.get(v,{}).get(deco)==[value]
                   and len(defs.get(v,[]))>=3 and defs[v][0]=="OpVariable" and defs[v][2]==storage]
        require(len(variables)==1,f"RIFE interface requires {storage} {deco} {value}")
        pointer=defs[defs[variables[0]][1]]
        vector=defs[pointer[2]]
        require(pointer[:2]==["OpTypePointer",storage] and vector[:1]==["OpTypeVector"]
                and vector[2]==str(lanes) and defs[vector[1]]==["OpTypeFloat","32"],
                f"RIFE interface type mismatch for {storage} {deco} {value}")
    io("Input","BuiltIn","FragCoord",4)
    io("Input","Location","0",2)
    io("Output","Location","0",4)


def compile_shader(source,output):
    output=output.absolute()
    require(not output.exists() and not output.is_symlink(),
            f"output directory already exists: {output}")
    paths={}
    for tool in TOOLS:
        paths[tool]=shutil.which(tool)
        require(paths[tool] is not None, f"missing required tool on PATH: {tool}")
    source_data=source.read_bytes()
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rife-spv-",dir=output.parent) as temp:
        staging=Path(temp)/"validated"
        staging.mkdir()
        snapshot=Path(temp)/"rife_compose.frag"
        snapshot.write_bytes(source_data)
        spv=staging/"rife_compose.spv"
        asm=staging/"rife_compose.spvasm"
        flags=["-V","--target-env",TARGET,"-S","frag","-e","main"]
        run([paths["glslangValidator"],*flags,"-o",spv,snapshot])
        run([paths["spirv-val"],"--target-env",TARGET,spv])
        run([paths["spirv-dis"],spv,"-o",asm])
        check_interface(asm.read_text())
        manifest={
            "source_sha256":hashlib.sha256(source_data).hexdigest(),
            "spv_sha256":digest(spv),"target":TARGET,"entry":"main","stage":"fragment",
            "descriptor_set_0":EXPECTED,"compiler_flags":flags,
            "tools":{name:run([path,"--version"]).strip() for name,path in paths.items()},
        }
        (staging/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        require(not output.exists() and not output.is_symlink(),
                f"output directory already exists: {output}")
        staging.rename(output)
    print(f"PASS RIFE: validated {TARGET} and distinct descriptor ABI (not executed)")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,default=HERE/"rife_compose.frag")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    try:
        compile_shader(args.source,args.output)
    except (OSError,ValueError) as error:
        print(f"RIFE shader build failed: {error}",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
