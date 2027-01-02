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
layout_profile = profile in ("exact-commit-origin", "viewport-logical-overlay", "backend-release-observation", "composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending")
layout_label = "exact commit" if profile == "exact-commit-origin" else profile
if profile in ("viewport-logical-overlay", "backend-release-observation", "composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
    units.append("Backends/WaylandBackend.cpp")
if profile == "backend-release-observation":
    units.append("backend.cpp")
wanted = {source / "src" / name: name for name in units}
switches = {"ALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT": ("drm-passive-macro-only",),
            "ALLYFG_INSPECT_EARLY_SOURCE": ("early-source-owner",),
            "ALLYFG_EXACT_COMMIT_ORIGIN": ("exact-commit-origin", "backend-release-observation"),
            "ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT": ("viewport-logical-overlay",),
            "ALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION": ("backend-release-observation",),
            "ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY": ("composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"),
            "ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED": ("composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"),
            "ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE": ("composite-gpu-pair-lease", "composite-worker-pending"),
            "ALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING": ("composite-worker-pending",)}
objects = {}
all_cpp = {}
for entry in commands:
    directory = Path(entry["directory"]).resolve()
    path = (directory / entry["file"]).resolve()
    # These profiles change commit_t, FrameInfo_t or backend FB layout. Inspect every
    # real Gamescope C++ target, including transitive header consumers.
    layout_cpp = layout_profile and path.suffix in (".cpp", ".cc", ".cxx", ".C") and (
        path.is_relative_to(source / "src") or path.is_relative_to(build / "src"))
    if path not in wanted and not layout_cpp:
        continue
    name = wanted.get(path, str(path))
    argv = entry.get("arguments")
    if argv is None:
        argv = shlex.split(entry["command"])
    require(isinstance(argv, list) and all(isinstance(a, str) and not a.startswith("@") for a in argv),
            f"opaque argv {name}")
    require(argv.count("-c") == argv.count("-o") == 1 and
            (directory / argv[argv.index("-c")+1]).resolve() == path, f"wrong compile source {name}")
    obj = (directory / argv[argv.index("-o")+1]).resolve()
    if obj.parent != build / "src/gamescope.p" and path not in wanted:
        continue
    require(directory == build, f"wrong build directory {name}")
    for macro, owners in switches.items():
        require([a for a in argv if macro in a] == (["-D"+macro] if profile in owners else []),
                f"wrong {macro} for {name}")
    if layout_cpp:
        require(obj not in all_cpp, f"duplicate Gamescope layout object {name}")
        all_cpp[obj] = path
    if path not in wanted:
        continue
    require(name not in objects and obj.parent == build / "src/gamescope.p" and
            obj.name == name.replace("/", "_") + ".o", f"wrong Gamescope object {name}")
    objects[name] = obj
    print(f"Verified {name} -> {obj.name} ({profile})")
require(set(objects) == set(units), "missing Gamescope translation unit")
if layout_profile:
    require(set(objects.values()).issubset(all_cpp), "missing layout compiler argv")
    if options:
        # Cross-check the actual Ninja target graph, so silently omitting a
        # non-listed TU from compile_commands cannot hide a layout mismatch.
        targets = subprocess.check_output(["ninja", "-t", "targets", "all"], cwd=build, text=True)
        layout_objects = set()
        for line in targets.splitlines():
            target, separator, rule = line.rpartition(": ")
            if not separator:
                continue
            obj = (build / target).resolve()
            if obj.parent == build / "src/gamescope.p" and obj.name.endswith((".cpp.o", ".cc.o", ".cxx.o", ".C.o")):
                require(rule == "cpp_COMPILER" and obj not in layout_objects, f"invalid layout target {target}")
                layout_objects.add(obj)
        require(layout_objects == set(all_cpp), "Gamescope layout Ninja/compiler argv target mismatch")
    print(f"Verified {layout_label} layout macro on {len(all_cpp)} Gamescope C++ commands")
if not options:
    sys.exit(0)

deps = {}
def object_deps(obj, path):
    with obj.open("rb") as f:
        require(f.read(4) == b"\x7fELF", f"missing ELF object {path}")
    lines = subprocess.check_output(["ninja", "-t", "deps", str(obj.relative_to(build))],
                                    cwd=build, text=True).splitlines()
    require(lines and "(VALID)" in lines[0], f"missing or stale Ninja deps {path}")
    files = {(build / line.strip()).resolve() for line in lines[1:] if line.strip()}
    require(path in files, f"missing source dependency {path}")
    return files

for name, obj in objects.items():
    deps[name] = object_deps(obj, source / "src" / name)

if layout_profile:
    layouts = []
    if profile in ("exact-commit-origin", "backend-release-observation"):
        required_headers = {source / "src/AllyFG/exact_commit_origin.hpp",
                            source / "src/AllyFG/early_source_owner.hpp"}
        if profile == "backend-release-observation":
            required_headers.add(source / "src/AllyFG/release_binding_observation.hpp")
        layouts.append((source / "src/commit.h", required_headers,
                        {source / "src" / name for name in ("commit.cpp", "steamcompmgr.cpp", "wlserver.cpp")}))
    if profile == "viewport-logical-overlay":
        # wlserver.cpp includes steamcompmgr.hpp, which includes rendervulkan.hpp.
        # All six actual named source dependencies must include the same layout.
        layouts.append((source / "src/rendervulkan.hpp",
                        {source / "src/AllyFG/viewport_logical_placement.hpp",
                         source / "src/AllyFG/viewport_logical_tile.hpp"}, set(wanted)))
    if profile in ("composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
        layouts.append((source / "src/rendervulkan.hpp",
                        {source / "src/AllyFG/composite_gpu_copy_stamp.hpp"}, set(wanted)))
    if profile == "backend-release-observation":
        # CBaseBackendFb vtable/member layout AND exact commit origin layout
        # change. Verify every transitive consumer of each independently.
        layouts.append((source / "src/backend.h",
                        {source / "src/AllyFG/release_binding_observation.hpp"}, set(wanted)))
    known = {obj: deps[name] for name, obj in objects.items()}
    all_deps = {obj: known[obj] if obj in known else object_deps(obj, path)
                for obj, path in all_cpp.items()}
    for layout_header, required_headers, direct in layouts:
        consumers = set()
        for obj, path in all_cpp.items():
            if layout_header in all_deps[obj]:
                require(required_headers.issubset(all_deps[obj]),
                        f"inconsistent {'commit' if profile == 'exact-commit-origin' else profile} layout dependencies {path}: {layout_header.name}")
                consumers.add(path)
        require(direct.issubset(consumers), "missing direct commit.h layout consumer" if profile == "exact-commit-origin"
                else f"missing required {layout_header.name} layout consumer")
        if profile == "backend-release-observation":
            print(f"Verified {layout_label} {layout_header.name} Ninja dependencies on {len(consumers)} consumers")
        else:
            print(f"Verified {layout_label} layout Ninja dependencies on {len(consumers)} consumers")

if profile in ("composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
    for unit in ("steamcompmgr.cpp", "rendervulkan.cpp"):
        require(source / "src/AllyFG/composite_private_gpu_copy.hpp" in deps[unit],
                f"missing actual composite copy owner dependency {unit}")
        if profile in ("composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
            for header in ("composite_reduced_compute.hpp", "composite_reduced_pair.hpp"):
                require(source / "src/AllyFG" / header in deps[unit],
                        f"missing actual reduced owner dependency {unit}: {header}")
        if profile in ("composite-gpu-pair-lease", "composite-worker-pending"):
            require(source / "src/AllyFG/composite_gpu_pair_lease.hpp" in deps[unit],
                    f"missing actual GPU pair lease owner dependency {unit}")

for name in images[profile]:
    if name.endswith(".hpp") and name.startswith("src/AllyFG/"):
        require(any(source / name in files for files in deps.values()), f"unused header {name}")

shaders = {"cs_allyfg_diagnostic_downscale", "cs_allyfg_rife_input"}
if profile in ("viewport-sample", "viewport-logical-overlay", "composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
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
