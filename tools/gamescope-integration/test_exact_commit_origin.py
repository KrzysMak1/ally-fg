import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(sdr.SOURCE, "requires pristine Gamescope pin")
class Origin(unittest.TestCase):
    def test_pinned(self):
        pin = Path(sdr.SOURCE) / "src"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdr.prepare(root, PATCHES)
            src = root / "src"
            files = [src/"commit.h", src/"steamcompmgr.cpp"]
            before = [f.read_text() for f in files]
            subprocess.run(["git", "apply", "--unidiff-zero",
                            str(HERE/"gamescope-exact-commit-origin.patch")], cwd=root, check=True)
            guard = r"#ifdef ALLYFG_EXACT_COMMIT_ORIGIN\n(.*?)#endif\n"
            for f, original in zip(files, before):
                self.assertEqual(re.sub(guard, "", f.read_text(), flags=re.S), original)
            commit, steam = [f.read_text() for f in files]
            _, member = re.findall(guard, commit, re.S)
            check, bind = re.findall(guard, steam, re.S)
            self.assertLess(steam.index("pBackendFb->SetReleasePoint( reslistentry.pReleasePoint )"),
                            steam.index(bind))
            self.assertLess(steam.index(check), steam.index("pConnector->Present("))
            self.assertIn("wlr_buffer_unlock( buf )", (src/"commit.cpp").read_text())
            self.assertIn("m_pReleasePoint = nullptr", (pin/"backend.cpp").read_text())
            self.assertIn("g_device.ImportTimelineSemaphore", (pin/"Timeline.cpp").read_text())
            self.assertIn(".flags = 0, // not temporary", (src/"rendervulkan.cpp").read_text())
            entry = (pin/"wlserver.hpp").read_text().split("struct ResListEntry_t {")[1].split("};")[0]
            fields = "\n".join(line for line in entry.splitlines()
                               if "TimelinePoint>" in line or "struct wlr_" in line)
            api = (src/"rendervulkan.hpp").read_text()
            base = api[api.index("struct AllyFgBase {"):api.index("} allyFgBase;")+len("} allyFgBase;")]
            mock = (HERE/"test_early_acquire_readiness.cpp").read_text().split("int main()")[0]
            mock = mock.replace("early_acquire_readiness.hpp", "rife_reduced_pair.hpp")
            mock = mock.replace("struct Texture {", """struct Texture {
    int fb=0,image=1,view=2;
    int* GetBackendFb(){return &fb;}
    int vkImage(){return image;}
    int linearView(){return view;}""")
            prefix = """
#include "exact_commit_origin.hpp"
#include <functional>
using u32=uint32_t;
#include <Lilypad/Utils/Rc.h>
using VkImage=int;
using VkImageView=int;
struct wlr_surface {};
struct wlr_buffer {};
namespace allyfg::gamescope_integration {struct RawSdrEvidence {};}
struct Entry {""" + fields + "};\n"
            mock = mock.replace("struct Commit {", prefix + "struct Commit : lilypad::RcObject {\n"
                                 + member + "wlr_buffer* buf=nullptr;")
            fixture = (HERE/"exact_commit_fixture.inc").read_text()
            cpp = mock + "using CVulkanTexture=Texture; struct Frame {" + base + "};\n"
            cpp += fixture.replace("// BIND", bind).replace("// CHECK", check)
            (root/"test.cpp").write_text(cpp)
            subprocess.run(["g++", "-std=c++23", "-Wall", "-Wextra", "-Werror", "-fno-exceptions",
                            "-I", str(HERE), "-I", str(pin), str(root/"test.cpp"),
                            "-o", str(root/"test")], check=True)
            subprocess.run([str(root/"test")], timeout=5, check=True)
