import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import launch


def fake(code):
    return [sys.executable, "-c", "import sys,time; " + code]


class Launcher(unittest.TestCase):
    def test_pipes(self):
        source = fake("sys.stdout.buffer.write(b'a'*200000)")
        native = fake("assert sys.stdin.buffer.read()==b'a'*200000; print('b')")
        sink = fake("assert sys.stdin.read()=='b\\n'")
        launch.pipeline(source, native, sink, 5)

    def test_failures(self):
        for i, stage in enumerate(("source", "controller", "receiver")):
            commands = [fake("print(1)"), fake("sys.stdin.read(); print(2)"),
                        fake("sys.stdin.read()")]
            commands[i] = fake("sys.stdin.read(); sys.exit(7)")
            with self.subTest(stage=stage), self.assertRaisesRegex(RuntimeError, stage):
                launch.pipeline(*commands, timeout=5)

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            launch.pipeline(fake("time.sleep(30)"), fake("sys.stdin.read()"), None, 0.1)

    def test_refusal(self):
        with self.assertRaises(RuntimeError):
            launch.gate(fake("print('{}')"), "sessions_admitted", 2)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "tools"
            def put(name, contents):
                path = tools / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents)
                path.chmod(0o700)
                return path
            put("npu-preflight/preflight.py", 'print(\'{"accessible_by_mode_and_acl":true}\')')
            provider = put("npu-preflight/validate_provider.py", "print('{}')")
            put("npu-preflight/dualpyr_worker.py", "")
            put("dualpyr-native-pipeline/target/release/ally-dualpyr-native-pipeline",
                "#!/usr/bin/env python3\nimport sys\nassert sys.stdin.read()=='fixture\\n'")
            marker = root / "started"
            put("linux-capture/frame_stream.py",
                f"import pathlib,sys\npathlib.Path({str(marker)!r}).touch()\nprint(sys.argv[1])")
            src = put("../src/shaders_dualpyr.hlsl", "test")
            modules = {n: {"sha256": launch.digest(put(n+".spv", "x"*20))}
                       for n in launch.MODULES}
            put("manifest.json", json.dumps(dict(target="vulkan1.1", modules=modules,
                                                 source_sha256=launch.digest(src))))
            args = ["--python", sys.executable, "--models", tmp, "--shaders", str(tools),
                    "--run-trusted-linux-contexts", "--trust-shaders"]
            with patch.object(launch, "TOOLS", tools):
                with self.assertRaises(RuntimeError):
                    launch.main(args+["--portal"])
                self.assertFalse(marker.exists())
                provider.write_text('print(\'{"sessions_admitted":true}\')')
                launch.main(args)
                self.assertTrue(marker.exists())
                put("vs_main.spv", "y"*20)
                with self.assertRaisesRegex(ValueError, "digest"):
                    launch.main(args)
                for flags in (["--portal", "--window"], ["--count", "121"]):
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        launch.main(args+flags)
