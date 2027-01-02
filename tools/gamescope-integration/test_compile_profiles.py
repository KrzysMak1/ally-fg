"""Profile regression with exact Stage9 inputs and synthetic argv, never a build pass."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
APPLY = HERE / "apply-gamescope-compile-profile.sh"
VERIFY = HERE / "verify-gamescope-compile-profile.py"


def check(cmd, success, reason=None):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if (result.returncode == 0) != success or (reason is not None and reason not in result.stderr):
        raise RuntimeError(f"Unexpected status {cmd}: {result.stdout} {result.stderr}")


def exercise_profile(source, profile, extra, require_ninja=False):
    with tempfile.TemporaryDirectory() as path:
        root = Path(path).resolve()
        subprocess.run(["git", "init", "-q", root], check=True)
        for name in json.loads((HERE / "compile-profile-images.json").read_text())["stage9"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, root / name)
        apply = ["bash", APPLY, profile, root]
        layout = profile in ("exact-commit-origin", "viewport-logical-overlay", "backend-release-observation", "composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending")
        if profile == "viewport-logical-overlay":
            # The final patch cannot apply directly to Stage9; it must stack
            # on the independently verified metadata + sample images.
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-viewport-logical-placement.patch"], False)
        if profile == "composite-worker-pending":
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-composite-worker-pending.patch"], False)
        if profile == "composite-gpu-pair-lease":
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-composite-gpu-pair-lease.patch"], False)
        if profile == "composite-reduced":
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-composite-reduced.patch"], False)
        if profile == "composite-gpu-copy":
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-composite-gpu-copy.patch"], False)
        if profile == "backend-release-observation":
            check(["git", "-C", root, "apply", "--check", HERE / "gamescope-release-binding-observation.patch"], False)
        steam = root / "src/steamcompmgr.cpp"
        original = steam.read_bytes()
        steam.write_bytes(original + b"\n")
        check(apply, False)
        steam.write_bytes(original)
        check(apply, True)
        check(apply, False)
        build = root / "build"
        build.mkdir()
        commands = []
        units = ["steamcompmgr.cpp", "wlserver.cpp", "commit.cpp", "rendervulkan.cpp",
                 "Backends/DRMBackend.cpp"]
        if profile in ("viewport-logical-overlay", "backend-release-observation", "composite-gpu-copy", "composite-reduced", "composite-gpu-pair-lease", "composite-worker-pending"):
            units.append("Backends/WaylandBackend.cpp")
        if profile == "backend-release-observation":
            units.append("backend.cpp")
        if layout:
            # Additional target-shaped argv fixture beyond the named units.
            # It is not a compiled or source-qualified object.
            units.append("Timeline.cpp")
        for unit in units:
            file = "../src/" + unit
            obj = "src/gamescope.p/" + unit.replace("/", "_") + ".o"
            commands.append(dict(directory=str(build), file=file,
                                 arguments=["g++", *extra, "-o", obj, "-c", file]))
        verify = [sys.executable, VERIFY, profile, root, build]
        database = build / "compile_commands.json"
        if layout:
            # Real Ninja target enumeration, but intentionally unbuildable
            # test graph. No synthetic objects or deps can certify a build.
            (build / "build.ninja").write_text("rule cpp_COMPILER\n  command = false\n" +
                "".join(f"build {entry['arguments'][entry['arguments'].index('-o')+1]}: cpp_COMPILER\n"
                        for entry in commands))
        # Layout profiles have an additional argv-shaped fixture last;
        # omit a required named TU in the pre-build test.
        missing = commands[1:] if layout else commands[:-1]
        for entries in [missing, commands + commands[:1]]:
            database.write_text(json.dumps(entries))
            check(verify, False)
        for bad in ["-UALLYFG_INSPECT_EARLY_SOURCE", "-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT",
                    "-DALLYFG_INSPECT_EARLY_SOURCE=0", "-UALLYFG_EXACT_COMMIT_ORIGIN",
                    "-DALLYFG_EXACT_COMMIT_ORIGIN=0", "-UALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT",
                    "-DALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT=0",
                    "-UALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION", "-DALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION=0",
                    "-DALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION", "-UALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY",
                    "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY=0", "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY", "-UALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED",
                    "-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED=0", "-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED", "-UALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE",
                    "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE=0", "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE", "-UALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING",
                    "-DALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING=0", "-DALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING", "@args"]:
            commands[0]["arguments"].append(bad)
            database.write_text(json.dumps(commands))
            check(verify, False)
            commands[0]["arguments"].pop()
        # Every required macro independently missing/undefined on a named
        # or transitive target must fail, including BOTH backend layout flags.
        targets = [commands[0], commands[-1]] if layout else [commands[0]]
        for entry in targets:
            for flag in extra:
                args = entry["arguments"]
                index = args.index(flag)
                args.pop(index)
                database.write_text(json.dumps(commands))
                check(verify, False, "wrong " + flag.removeprefix("-D"))
                args.insert(index, flag)
                args.append("-U" + flag.removeprefix("-D"))
                database.write_text(json.dumps(commands))
                check(verify, False, "wrong " + flag.removeprefix("-D"))
                args.pop()
        database.write_text(json.dumps(commands))
        check(verify, True)
        if layout:
            if shutil.which("ninja"):
                # The actual Ninja graph still lists the extra Timeline.cpp
                # object while its compile DB row is removed. Require the
                # *specific* graph-set refusal before any ELF/deps checks.
                database.write_text(json.dumps(commands[:-1]))
                check(verify + ["--built"], False,
                      "HOLD: Gamescope layout Ninja/compiler argv target mismatch")
                database.write_text(json.dumps(commands))
                print("PASS actual Ninja omitted-extra layout target refusal only")
            elif require_ninja:
                raise SystemExit("HOLD: required actual Ninja layout target refusal unavailable")
            else:
                print("SKIP actual Ninja layout target refusal (ninja unavailable; source/argv only)")
        check(verify + ["--built"], False)
        logical_header = root / "src/AllyFG/viewport_logical_tile.hpp"
        if profile == "viewport-logical-overlay":
            raw = logical_header.read_bytes()
            logical_header.write_bytes(raw + b"\n")
            check(verify, False, "viewport-logical-overlay image mismatch")
            logical_header.write_bytes(raw)
            check(verify, True)
        elif profile == "viewport-sample":
            logical_header.write_bytes(b"not a normal sampled-profile source")
            check(verify, False, "unexpected overlay")
            logical_header.unlink()
            check(verify, True)
        release_header = root / "src/AllyFG/release_binding_observation.hpp"
        if profile == "backend-release-observation":
            for altered in (release_header, root / "src/backend.h", root / "src/AllyFG/exact_commit_origin.hpp"):
                raw = altered.read_bytes()
                altered.write_bytes(raw + b"\n")
                check(verify, False, "backend-release-observation image mismatch")
                altered.write_bytes(raw)
            check(verify, True)
        elif profile == "exact-commit-origin":
            release_header.write_bytes(b"not part of the ordinary exact-origin profile")
            check(verify, False, "unexpected overlay")
            release_header.unlink()
            check(verify, True)
        copy_header = root / "src/AllyFG/composite_gpu_copy_stamp.hpp"
        if profile == "composite-gpu-copy":
            raw = copy_header.read_bytes()
            copy_header.write_bytes(raw + b"\n")
            check(verify, False, "composite-gpu-copy image mismatch")
            copy_header.write_bytes(raw)
            check(verify, True)
        elif profile == "viewport-sample":
            copy_header.write_bytes(b"not an ordinary sample overlay")
            check(verify, False, "unexpected overlay")
            copy_header.unlink()
            check(verify, True)
        reduced_header = root / "src/AllyFG/composite_reduced_compute.hpp"
        if profile == "composite-reduced":
            for altered in (reduced_header, root / "src/AllyFG/composite_reduced_pair.hpp", root / "src/AllyFG/composite_private_gpu_copy.hpp"):
                raw = altered.read_bytes()
                altered.write_bytes(raw + b"\n")
                check(verify, False, "composite-reduced image mismatch")
                altered.write_bytes(raw)
            check(verify, True)
        elif profile == "composite-gpu-copy":
            reduced_header.write_bytes(b"not an ordinary composite copy overlay")
            check(verify, False, "unexpected overlay")
            reduced_header.unlink()
            check(verify, True)
        lease_header = root / "src/AllyFG/composite_gpu_pair_lease.hpp"
        if profile == "composite-gpu-pair-lease":
            for altered in (lease_header, root / "src/AllyFG/composite_private_gpu_copy.hpp", root / "src/rendervulkan.cpp"):
                raw = altered.read_bytes()
                altered.write_bytes(raw + b"\n")
                check(verify, False, "composite-gpu-pair-lease image mismatch")
                altered.write_bytes(raw)
            check(verify, True)
        elif profile == "composite-reduced":
            lease_header.write_bytes(b"not an ordinary reduced overlay")
            check(verify, False, "unexpected overlay")
            lease_header.unlink()
            check(verify, True)
        if profile == "composite-worker-pending":
            raw = lease_header.read_bytes()
            lease_header.write_bytes(raw + b"\n")
            check(verify, False, "composite-worker-pending image mismatch")
            lease_header.write_bytes(raw)
            check(verify, True)
        steam.write_bytes(original)
        if profile == "drm-passive-macro-only":
            (root / "src/Backends/DRMBackend.cpp").write_text("")
        check(verify, False)
        print(f"PASS source and argv regression only: {profile}")


if __name__ == "__main__":
    profiles = [
        ("viewport-metadata-only", []),
        ("viewport-sample", []),
        ("composite-gpu-copy", ["-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY"]),
        ("composite-reduced", ["-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY", "-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED"]),
        ("composite-gpu-pair-lease", ["-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY", "-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED", "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE"]),
        ("composite-worker-pending", ["-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY", "-DALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED", "-DALLYFG_EXPERIMENTAL_COMPOSITE_GPU_PAIR_LEASE", "-DALLYFG_EXPERIMENTAL_COMPOSITE_WORKER_PENDING"]),
        ("viewport-logical-overlay", ["-DALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT"]),
        ("early-source-owner", ["-DALLYFG_INSPECT_EARLY_SOURCE"]),
        ("exact-commit-origin", ["-DALLYFG_EXACT_COMMIT_ORIGIN"]),
        ("backend-release-observation", ["-DALLYFG_EXACT_COMMIT_ORIGIN", "-DALLYFG_EXPERIMENTAL_BACKEND_RELEASE_OBSERVATION"]),
        ("drm-passive-macro-only", ["-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT"]),
    ]
    args = sys.argv[1:]
    require_ninja = bool(args and args[-1] == "--require-ninja")
    if require_ninja:
        args.pop()
        if not shutil.which("ninja"):
            raise SystemExit("HOLD: required actual Ninja layout target refusal unavailable")
    if len(args) not in (1, 2) or (len(args) == 2 and args[1] not in dict(profiles)):
        raise SystemExit("HOLD: expected Stage9 source, optional known profile and --require-ninja")
    for name, flags in profiles:
        if len(args) == 1 or name == args[1]:
            exercise_profile(Path(args[0]), name, flags, require_ninja)
