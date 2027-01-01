"""Check actual Meson-generated compiler argv, never execute a compositor."""
import json
from pathlib import Path
import shlex
import sys

profile, source, build = sys.argv[1:]
if profile not in ("viewport-metadata-only", "drm-passive-macro-only"):
    raise SystemExit("HOLD: unsupported experimental compile profile")
source = Path(source).resolve(strict=True)
build = Path(build).resolve(strict=True)
expected = source / "src/Backends/DRMBackend.cpp"
commands = json.loads((build / "compile_commands.json").read_text())
if not isinstance(commands, list):
    raise SystemExit("HOLD: invalid Meson compiler command database")
found = []
for entry in commands:
    path = (Path(entry["directory"]) / entry["file"]).resolve()
    if path == expected:
        argv = entry.get("arguments")
        if argv is None:
            argv = shlex.split(entry["command"])
        found.append(argv)
if len(found) != 1:
    raise SystemExit("HOLD: absent/ambiguous DRMBackend.cpp compile command")
macro = "-DALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT"
want = int(profile == "drm-passive-macro-only")
if found[0].count(macro) != want:
    raise SystemExit("HOLD: wrong actual DRM compile profile macro")
# Refuse contradictory definition or undefinition, including value forms.
if any(x != macro and "ALLYFG_EXPERIMENTAL_DRM_PASSIVE_CONTEXT" in x for x in found[0]):
    raise SystemExit("HOLD: conflicting actual DRM compile profile macro")
print(f"Actual Meson DRMBackend.cpp compile argv: {profile}, macro occurrences={want}")
