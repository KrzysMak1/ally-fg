"""Compile retirement owner fixture against exact pinned real Rc declarations."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
SOURCE=os.environ.get("GAMESCOPE_SOURCE_DIR")
PINNED={
    "src/Lilypad/Utils/Rc.h":"c1cc70e369dbe49caa4ee3eb40e385ca58027904c1dd42719f96fc21e2aad637",
    "src/Lilypad/Utils/NonCopyable.h":"5f72f5da7fc6246e91a9fb03132a52879c93ee9468af75e502ba053ad1934dde",
    "src/rendervulkan.cpp":"07e05254e4a7848c5327ff3078e708952ca3cd4702c3f5ddc16fc5bd4728c559",
    "src/Backends/WaylandBackend.cpp":"6e75ec904ed47d30b251828e735945a84d2220bb7fe19906be386c375c3fcfd6",
    "src/backend.cpp":"f206b5094488dd02ed31eb05117fd8cb1dc28c95e521aa0cabddafd35a3ae7b1",
}

@unittest.skipUnless(SOURCE and shutil.which("g++"),"requires pristine pinned Gamescope source and GCC")
class GeneratedOutputSourceTest(unittest.TestCase):
    def test_exact_pinned_private_owner_and_retirement(self):
        root=Path(SOURCE)
        for path,sha in PINNED.items():
            self.assertEqual(hashlib.sha256((root/path).read_bytes()).hexdigest(),sha,path)
        with tempfile.TemporaryDirectory() as work:
            exe=Path(work)/"generated-output-pool"
            subprocess.run(["g++","-std=c++23","-fno-exceptions","-ffast-math","-Wall","-Wextra",
                            "-Wmisleading-indentation","-Werror","-I",str(root/"src"),
                            str(HERE/"test_generated_output_pool.cpp"),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True,timeout=5)


if __name__=="__main__":unittest.main()
