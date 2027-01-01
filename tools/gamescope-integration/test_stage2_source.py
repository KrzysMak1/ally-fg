"""Source-only checks for proposed Stage2; not a compositor translation unit build."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SOURCE = os.environ.get("GAMESCOPE_SOURCE_DIR")


@unittest.skipUnless(SOURCE and shutil.which("git") and shutil.which("g++"),
                     "requires pinned pristine GAMESCOPE_SOURCE_DIR, Git and GCC")
class Stage2SourceTest(unittest.TestCase):
    def test_patch_and_exact_paint_scope(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            paths = ("steamcompmgr.cpp", "rendervulkan.cpp", "rendervulkan.hpp",
                     "commit.h", "Backends/WaylandBackend.cpp")
            for name in paths:
                dest = root / "src" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((Path(SOURCE) / "src" / name).read_bytes())
            for name in ("gamescope-stage0-observer.patch",
                         "gamescope-stage1-stock-snapshot.patch",
                         "gamescope-stage2-wayland-identity.patch"):
                subprocess.run(["git", "apply", "--check", str(HERE / name)], cwd=root, check=True)
                subprocess.run(["git", "apply", str(HERE / name)], cwd=root, check=True)
            source = (root / "src/steamcompmgr.cpp").read_text()
            header = (root / "src/rendervulkan.hpp").read_text()
            self.assertEqual((root / "src/AllyFG/present_identity.hpp").read_bytes(),
                             (HERE / "present_identity.hpp").read_bytes())
            a = source.rfind("\n", 0, source.index("const uint32_t allyPresentTarget")) + 1
            b = source.index("if ( layer && ( flags & ( PaintWindowFlag::BasePlane | PaintWindowFlag::SurfaceTree ) ) && lastCommit )", a)
            b = source.index("\n", b) + 1
            # Exact native tabs, braces, continuation, and following STOCK if.
            paint = source[a:b]
            a = header.rfind("\n", 0, header.index("// Optional nested diagnostics only")) + 1
            b = header.index("} allyFgPresent;", a) + len("} allyFgPresent;")
            member = header[a:b]
            fixture = r'''
#include "src/AllyFG/present_identity.hpp"
#include <cassert>
#include <memory>
struct CVulkanTexture {};
struct FrameInfo_t {
''' + member + r'''
    bool bFadingOut=false,bRepeatFrame=false;
};
struct Window {
    uint32_t appID=42;
    bool isOverlay=false,isExternalOverlay=false,isSteamStreamingClient=false;
    uint64_t seq=7;
    int surface=0;
    void* main_surface(){return &surface;}
};
struct Commit {
    uint32_t appID=42;
    bool done=true,is_steam=false,bOverrideContent=false;
    std::atomic<bool> abandoned{false};
    void* surf=nullptr;
    uint64_t win_seq=7,commitID=9;
    std::shared_ptr<CVulkanTexture> vulkanTex;
};
struct Focus { Window* focusWindow;Window* overrideWindow=nullptr; };
Focus* current;
Focus* GetCurrentFocus(){return current;}
bool window_is_steam(Window*){return false;}
constexpr int g_zposBase=0;
bool cv_paint_debug_pause_base_plane=false;
struct Layer {std::shared_ptr<CVulkanTexture> tex;int zpos=0;};
namespace PaintWindowFlag { constexpr unsigned BasePlane=1,SurfaceTree=2; }
int stock=0;
void paint(bool allyFgLiveBase,Focus* pFocus,Window* w,Commit* lastCommit,Layer* layer,FrameInfo_t* frameInfo,unsigned flags){
''' + paint + r'''
    { ++stock; }
}
int main(){
    Window w;
    Commit c;
    c.surf=w.main_surface();c.vulkanTex=std::make_shared<CVulkanTexture>();
    Focus f{&w};current=&f;Layer l{c.vulkanTex};
    FrameInfo_t off{};paint(false,&f,&w,&c,&l,&off,1);
    assert(!off.allyFgPresent.identity&&stock==1);
    FrameInfo_t on{};paint(true,&f,&w,&c,&l,&on,1);
    assert(on.allyFgPresent.identity.commit==9&&on.allyFgPresent.texture==l.tex.get()&&stock==2);
    FrameInfo_t repeated{};repeated.bRepeatFrame=true;paint(true,&f,&w,&c,&l,&repeated,1);
    assert(!repeated.allyFgPresent.identity&&stock==3);
}
'''
            cpp = root / "stage2-exact.cpp"
            cpp.write_text(fixture)
            binary = root / "stage2-exact"
            subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math", "-Wall", "-Wextra",
                            "-Wmisleading-indentation", "-Werror", str(cpp), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], env={**os.environ, "ALLYFG_PRESENT_APPID": "42"}, check=True)


if __name__ == "__main__":
    unittest.main()
