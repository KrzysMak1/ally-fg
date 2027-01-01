#!/usr/bin/env python3
"""Read-only inventory of three retained local diagnostic components; no install."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "gamescope-integration"))
from stage_developer_bundle import UPSTREAM, elf_metadata, verify as verify_bundle, unique

DECKY = "tools/steam-decky-plugin"
GAMESCOPE_EXE = "runtime/src/gamescope-allyfg"
SOURCE_FILES = ("Cargo.toml", "Cargo.lock", "LICENSE", "THIRD_PARTY_NOTICES.md",
                f"{DECKY}/main.py", f"{DECKY}/package.json", f"{DECKY}/plugin.json",
                f"{DECKY}/pnpm-lock.yaml", f"{DECKY}/rollup.config.js")
SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_ARTIFACT = 512 << 20


def canonical(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("absolute canonical component paths required")
    return path


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, info.st_uid)


def artifact(path, limit=MAX_ARTIFACT, *, executable=False, content=False):
    path = canonical(path)
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit or
                before.st_mode & (stat.S_ISUID | stat.S_ISGID) or
                (executable and not before.st_mode & stat.S_IXUSR)):
            raise ValueError("invalid bounded component file")
        h = hashlib.sha256()
        raw = bytearray() if content else None
        remaining = before.st_size
        while remaining:
            piece = os.read(fd, min(remaining, 1 << 20))
            if not piece:
                raise ValueError("short component read")
            remaining -= len(piece)
            h.update(piece)
            if raw is not None:
                raw.extend(piece)
        if (os.read(fd, 1) or identity(before) != identity(os.fstat(fd)) or
                identity(before) != identity(path.lstat())):
            raise ValueError("component changed")
        record = {"sha256": h.hexdigest(), "bytes": before.st_size}
        return (record, bytes(raw)) if content else record
    finally:
        os.close(fd)


def check_checkout(root, expected):
    # No fetch, no index update; tracked/unignored source must be clean.
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                          env=env, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=10).stdout.strip()
    if head != expected.encode("ascii"):
        raise ValueError("source checkout revision mismatch")
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1",
                             "--untracked-files=normal", "--ignore-submodules=none"],
                            env=env, check=True, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=10).stdout
    if status:
        raise ValueError("source checkout must be clean")


def exact_elf(path):
    record = artifact(path, executable=True)
    metadata = elf_metadata(path, exe=True)
    if artifact(path, executable=True) != record:
        raise ValueError("ELF changed during inspection")
    return {**record, "build_id": metadata["build_id"], "needed": sorted(metadata["needed"])}


def collect(root, commit, log, bundle):
    if type(commit) is not str or not SHA.fullmatch(commit):
        raise ValueError("exact 40-hex source commit required")
    root, log, bundle = map(canonical, (root, log, bundle))
    check_checkout(root, commit)
    sources = {}
    parsed = {}
    for rel in SOURCE_FILES:
        if rel in (f"{DECKY}/plugin.json", f"{DECKY}/package.json"):
            sources[rel], raw = artifact(root / rel, 1 << 20, content=True)
            parsed[rel] = json.loads(raw, object_pairs_hook=unique)
        else:
            sources[rel] = artifact(root / rel, 16 << 20)
    plugin = parsed[f"{DECKY}/plugin.json"]
    package = parsed[f"{DECKY}/package.json"]
    required = {"@decky/api": "1.1.3", "tslib": "2.7.0", "@decky/rollup": "1.0.2",
                "@decky/ui": "4.12.1", "rollup": "4.53.3", "typescript": "5.6.2"}
    if (type(plugin) is not dict or plugin.get("name") != "Ally-FG" or
            type(plugin.get("api_version")) is not int or plugin["api_version"] != 1 or
            plugin.get("flags") != [] or type(package) is not dict or
            package.get("name") != "ally-fg-decky-qam" or package.get("version") != "0.1.0" or
            package.get("packageManager") != "pnpm@9.15.9" or
            type(package.get("dependencies")) is not dict or type(package.get("devDependencies")) is not dict):
        raise ValueError("unexpected plugin metadata or permissions")
    deps, dev = package["dependencies"], package["devDependencies"]
    if (set(deps) & set(dev) or any((deps if k in ("@decky/api", "tslib") else dev).get(k) != v
                                  for k, v in required.items())):
        raise ValueError("unexpected reviewed Decky dependency versions")
    cli = exact_elf(root / "target/release/ally_fg")
    dist = artifact(root / DECKY / "dist/index.js", 32 << 20)
    # Reuse the current trusted integration verifier, don't duplicate its
    # inventory, patch or mode rules. Rehash its manifest around verification.
    game_manifest = artifact(bundle / "manifest.json", 1 << 20)
    game = verify_bundle(bundle)
    game_exe = exact_elf(bundle / GAMESCOPE_EXE)
    if (game.get("upstream_commit") != UPSTREAM or
            not SHA.fullmatch(game.get("ally_commit", "")) or
            game.get("main_elf_sha256") != game_exe["sha256"] or
            game.get("main_build_id") != game_exe["build_id"] or
            game.get("files", {}).get(GAMESCOPE_EXE) != {
                "sha256": game_exe["sha256"], "bytes": game_exe["bytes"], "mode": 0o700} or
            artifact(bundle / "manifest.json", 1 << 20) != game_manifest):
        raise ValueError("Gamescope component identity mismatch")
    # Source files were hashed separately; no atomic multi-directory claim.
    check_checkout(root, commit)
    return {
        "format": "allyfg.local-developer-components.v1",
        "source_commit": commit,
        "build_log": artifact(log, 32 << 20),
        "sources": sources,
        "components": {
            "cli": {"artifact": {**cli, "layout": "cli/bin/ally-fg-diagnostic"}},
            "decky": {"api_version": 1, "package_version": "0.1.0", "package_manager": "pnpm@9.15.9",
                      "reviewed_dependency_versions": required,
                      "layout": "decky-UNINSTALLED/Ally-FG/",
                      "files": {**{name: sources[f"{DECKY}/{name}"] for name in
                                     ("plugin.json", "package.json", "main.py")},
                                "dist/index.js": dist}},
            "gamescope": {"layout": "gamescope-separate-existing-developer-bundle/",
                          "source_commit": game["ally_commit"], "upstream_commit": UPSTREAM,
                          "stage_profile": game["stage_profile"], "manifest": game_manifest,
                          "main_elf": game_exe},
        },
        "qualification": {name: False for name in (
            "binary_source_attested", "loader_resolved", "model_inference_verified",
            "physical_hardware_verified", "steam_integration_verified", "presentation_verified",
            "installed", "activated")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="exact source HEAD")
    parser.add_argument("--build-log", type=Path, required=True)
    parser.add_argument("--gamescope-bundle", type=Path, required=True)
    args = parser.parse_args()
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError("normal user required")
        result = collect(TOOLS.parent, args.commit, args.build_log, args.gamescope_bundle)
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        print("HOLD: retained diagnostic component or evidence invalid/unavailable", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
