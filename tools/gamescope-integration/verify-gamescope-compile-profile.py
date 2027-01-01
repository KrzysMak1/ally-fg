"""Verify source images, Meson argv and completed experimental targets."""
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


def require(ok, reason):
    if not ok:
        raise SystemExit("HOLD: " + reason)


profile, tree, mode, *options = sys.argv[1:]
images = json.loads(Path(__file__).with_name("compile-profile-images.json").read_text())
require(profile in images and options in ([], ["--built"]), "unsupported profile or options")
source = Path(tree).resolve(strict=True)
expected = images["stage9"] | images[profile]
paths = set().union(*images.values())
for name in sorted(paths):
    path = source / name
    require(not path.is_symlink() and path.resolve() == path, f"redirected {name}")
    if name in expected:
        require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected[name],
                f"{profile} image mismatch {name}")
    else:
        require(not path.exists(), f"unexpected overlay {name}")
print(f"Verified {profile} source images ({len(expected)})")
if mode == "--images" and not options:
    sys.exit(0)

require(profile != "stage9", "experimental profile required")
build = Path(mode).resolve(strict=True)
commands = json.loads((build / "compile_commands.json").read_text())
require(isinstance(commands, list), "invalid compiler database")
units = ["steamcompmgr.cpp", "commit.cpp", "wlserver.cpp", "rendervulkan.cpp",
         "Backends/DRMBackend.cpp"]
wanted = {source / "src" / name: name for name in units}
switches = {"ALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT": "drm-passive-macro-only",
            "ALLYFG_INSPECT_EARLY_SOURCE": "early-source-owner"}
objects = {}
for entry in commands:
    directory = Path(entry["directory"]).resolve()
    path = (directory / entry["file"]).resolve()
    if path not in wanted:
        continue
    name = wanted[path]
    require(directory == build and name not in objects, f"wrong directory or duplicate {name}")
    argv = entry.get("arguments")
    if argv is None:
        argv = shlex.split(entry["command"])
    require(isinstance(argv, list) and all(isinstance(a, str) and not a.startswith("@") for a in argv),
            f"opaque argv {name}")
    require(argv.count("-c") == argv.count("-o") == 1 and
            (directory / argv[argv.index("-c")+1]).resolve() == path, f"wrong compile source {name}")
    obj = (directory / argv[argv.index("-o")+1]).resolve()
    require(obj.parent == build / "src/gamescope.p" and obj.name == name.replace("/", "_") + ".o",
            f"wrong Gamescope object {name}")
    for macro, owner in switches.items():
        require([a for a in argv if macro in a] == (["-D"+macro] if profile == owner else []),
                f"wrong {macro} for {name}")
    objects[name] = obj
    print(f"Verified {name} -> {obj.name} ({profile})")
require(set(objects) == set(units), "missing Gamescope translation unit")
if not options:
    sys.exit(0)

deps = {}
for name, obj in objects.items():
    with obj.open("rb") as f:
        require(f.read(4) == b"\x7fELF", f"missing ELF object {name}")
    lines = subprocess.check_output(["ninja", "-t", "deps", str(obj.relative_to(build))],
                                    cwd=build, text=True).splitlines()
    require(lines and "(VALID)" in lines[0], f"missing or stale Ninja deps {name}")
    deps[name] = {(build / line.strip()).resolve() for line in lines[1:] if line.strip()}
    require(source / "src" / name in deps[name], f"missing source dependency {name}")

for name in images[profile]:
    if name.endswith(".hpp") and name.startswith("src/AllyFG/"):
        require(any(source / name in files for files in deps.values()), f"unused header {name}")

shaders = {"cs_allyfg_diagnostic_downscale", "cs_allyfg_rife_input"}
if profile == "viewport-sample":
    shaders.add("cs_allyfg_viewport_sample")
headers = list(build.rglob("cs_allyfg_*.h"))
require(sorted(p.stem for p in headers) == sorted(shaders), "unexpected generated shader set")
compiler = shutil.which("glslang") or shutil.which("glslangValidator")
require(compiler, "missing shader compiler")
with tempfile.TemporaryDirectory() as tmp:
    for header in headers:
        require(header.resolve() in deps["rendervulkan.cpp"], f"unused {header.name}")
        shader = source / "src/shaders" / (header.stem + ".comp")
        copy = Path(tmp) / header.name
        subprocess.run([compiler, "-V", shader, "--vn", header.stem, "-o", copy], check=True)
        require(copy.read_bytes() == header.read_bytes(), f"generated header mismatch {header.name}")
        spv = copy.with_suffix(".spv")
        subprocess.run([compiler, "-V", shader, "-o", spv], check=True)
        subprocess.run(["spirv-val", spv], check=True)
        print(header.name, hashlib.sha256(header.read_bytes()).hexdigest())
