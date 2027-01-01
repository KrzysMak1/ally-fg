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


def check(cmd, success):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if (result.returncode == 0) != success:
        raise RuntimeError(f"Unexpected status {cmd}: {result.stdout} {result.stderr}")


def exercise_profile(source, profile, extra):
    with tempfile.TemporaryDirectory() as path:
        root = Path(path).resolve()
        subprocess.run(["git", "init", "-q", root], check=True)
        for name in json.loads((HERE / "compile-profile-images.json").read_text())["stage9"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, root / name)
        apply = ["bash", APPLY, profile, root]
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
        for unit in ["steamcompmgr.cpp", "wlserver.cpp", "commit.cpp", "rendervulkan.cpp",
                     "Backends/DRMBackend.cpp"]:
            file = "../src/" + unit
            obj = "src/gamescope.p/" + unit.replace("/", "_") + ".o"
            commands.append(dict(directory=str(build), file=file,
                                 arguments=["g++", *extra, "-o", obj, "-c", file]))
        verify = [sys.executable, VERIFY, profile, root, build]
        database = build / "compile_commands.json"
        for entries in [commands[:-1], commands + commands[:1]]:
            database.write_text(json.dumps(entries))
            check(verify, False)
        for bad in ["-UALLYFG_INSPECT_EARLY_SOURCE", "-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT",
                    "-DALLYFG_INSPECT_EARLY_SOURCE=0", "@args"]:
            commands[0]["arguments"].append(bad)
            database.write_text(json.dumps(commands))
            check(verify, False)
            commands[0]["arguments"].pop()
        if extra:
            flag = commands[0]["arguments"].pop(1)
            database.write_text(json.dumps(commands))
            check(verify, False)
            commands[0]["arguments"].insert(1, flag)
        database.write_text(json.dumps(commands))
        check(verify, True)
        check(verify + ["--built"], False)
        steam.write_bytes(original)
        if profile == "drm-passive-macro-only":
            (root / "src/Backends/DRMBackend.cpp").write_text("")
        check(verify, False)
        print(f"PASS source and argv regression only: {profile}")


if __name__ == "__main__":
    profiles = [
        ("viewport-metadata-only", []),
        ("viewport-sample", []),
        ("early-source-owner", ["-DALLYFG_INSPECT_EARLY_SOURCE"]),
        ("drm-passive-macro-only", ["-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT"]),
    ]
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] not in dict(profiles)):
        raise SystemExit("HOLD: expected Stage9 source and optional known profile")
    for name, flags in profiles:
        if len(sys.argv) == 2 or name == sys.argv[2]:
            exercise_profile(Path(sys.argv[1]), name, flags)
