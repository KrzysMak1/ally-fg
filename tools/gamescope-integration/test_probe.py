"""Offline diagnostic tests: no Wayland connection, PipeWire stream or capture."""
import importlib.util
import os
from pathlib import Path
import tempfile
import subprocess
import shutil
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("probe",HERE/"probe.py")
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

GLOBALS="""interface: 'wl_compositor', version: 6, name: 1
interface: 'gamescope_control', version: 7, name: 2
interface: 'gamescope_pipewire', version: 1, name: 3
interface: 'gamescope_swapchain_factory_v2', version: 2, name: 4
interface: 'wp_presentation', version: 1, name: 5
interface: 'zwp_linux_dmabuf_v1', version: 4, name: 6
interface: 'wp_linux_drm_syncobj_manager_v1', version: 1, name: 7
"""

def node(node_id,name,media="Video/Source"):
    return {"id":node_id,"type":"PipeWire:Interface:Node",
            "info":{"props":{"node.name":name,"media.class":media}}}


class RuntimeInventoryTest(unittest.TestCase):
    def test_stock_private_globals_do_not_enable_generated_ingress(self):
        report=probe.inspect_inventory(GLOBALS,[node(10,"gamescope")],None)
        self.assertTrue(report["gamescope_protocols_advertised"])
        self.assertTrue(report["private_pipewire_global_advertised"])
        self.assertTrue(report["presentation_time_global_advertised"])
        self.assertEqual(report["pipewire"]["named_candidates"],[10])
        self.assertIsNone(report["pipewire"]["selected_node"])
        self.assertFalse(report["stock_generated_frame_ingress"])
        self.assertFalse(report["full_integration_ready"])

    def test_only_explicit_verified_node_id_can_match_output_candidate(self):
        entries=[node(10,"gamescope"),node(11,"other"),node(12,"gamescope","Audio/Source")]
        report=probe.inspect_inventory(GLOBALS,entries,10)
        self.assertEqual(report["pipewire"]["selected_node"],10)
        self.assertFalse(report["pipewire"]["capture_authorized"])
        self.assertFalse(report["full_integration_ready"])
        for bad in [12,99,0,0xffffffff]:
            with self.assertRaises(ValueError):
                probe.inspect_inventory(GLOBALS,entries,bad)

    def test_duplicate_node_id_and_conflicting_global_are_rejected(self):
        with self.assertRaises(ValueError):
            probe.inspect_inventory(GLOBALS,[node(10,"gamescope"),node(10,"other")],10)
        with self.assertRaises(ValueError):
            probe.inspect_inventory(GLOBALS+"interface: 'gamescope_pipewire', version: 2, name: 8\n",[],None)

    def test_generic_wayland_and_node_name_are_not_gamescope_proof(self):
        report=probe.inspect_inventory("interface: 'wl_compositor', version: 5, name: 1\n",
                                       [node(5,"gamescope")],None)
        self.assertFalse(report["gamescope_protocols_advertised"])
        self.assertFalse(report["full_integration_ready"])
        self.assertFalse(report["vrr_active_verified"])

    def test_inventory_malformed_fails_closed(self):
        for bad in [None,{},[{"id":True,"type":"PipeWire:Interface:Node"}]]:
            with self.assertRaises(ValueError):
                probe.inspect_inventory(GLOBALS,bad,None)
        for text in ["", "random text", "interface: 'wl_compositor', version: 0, name: 1"]:
            with self.assertRaises(ValueError):
                probe.inspect_inventory(text,[],None)


SOURCE=os.environ.get("GAMESCOPE_SOURCE_DIR")


@unittest.skipUnless(SOURCE,"set GAMESCOPE_SOURCE_DIR to unpacked pinned official source")
class PinnedSourceTest(unittest.TestCase):
    def test_exact_pinned_source(self):
        report=probe.verify_source(Path(SOURCE))
        self.assertTrue(report["source_matches_pinned_inputs"])
        self.assertEqual(report["commit"],"7b1e43e0d713808195b561b1544a9c37ad6ad2a0")
        self.assertEqual(report["pipewire_interface"]["requests"],["destroy"])
        self.assertEqual(report["pipewire_interface"]["events"],["stream_node"])
        self.assertFalse(report["stock_generated_frame_ingress"])

    @unittest.skipUnless(shutil.which("git"),"requires git apply")
    def test_stage0_patch_applies_and_embeds_exact_headers(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            (root/"src").mkdir()
            (root/"src/steamcompmgr.cpp").write_bytes((Path(SOURCE)/"src/steamcompmgr.cpp").read_bytes())
            patch=HERE/"gamescope-stage0-observer.patch"
            subprocess.run(["git","apply","--check",str(patch)],cwd=root,check=True)
            subprocess.run(["git","apply",str(patch)],cwd=root,check=True)
            for name in ("observer.hpp","latest_worker.hpp","pair_gate.hpp"):
                self.assertEqual((root/"src/AllyFG"/name).read_bytes(),(HERE/name).read_bytes())
            self.assertIn(b"observe_base_metadata", (root/"src/steamcompmgr.cpp").read_bytes())

    @unittest.skipUnless(shutil.which("git"),"requires git apply")
    def test_stock_stage1_patch_applies_and_embeds_exact_headers(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            (root/"src").mkdir()
            for name in ("steamcompmgr.cpp","rendervulkan.cpp","rendervulkan.hpp","commit.h"):
                (root/"src"/name).write_bytes((Path(SOURCE)/"src"/name).read_bytes())
            for name in ("gamescope-stage0-observer.patch","gamescope-stage1-stock-snapshot.patch"):
                patch=HERE/name
                subprocess.run(["git","apply","--check",str(patch)],cwd=root,check=True)
                subprocess.run(["git","apply",str(patch)],cwd=root,check=True)
            for name in ("stock_snapshot.hpp","snapshot_slots.hpp"):
                self.assertEqual((root/"src/AllyFG"/name).read_bytes(),(HERE/name).read_bytes())
            render=(root/"src/rendervulkan.cpp").read_text()
            self.assertIn("cmdBuffer->allyFgTransferWait ? VK_PIPELINE_STAGE_ALL_COMMANDS_BIT",render)
            self.assertIn("snapshot_submitted(*allySnapshot,sequence)",render)
            self.assertLess(render.index("resetCmdBuffers(currentSeqNo)"),render.index("snapshot_note_completed(currentSeqNo)"))
            header=(root/"src/AllyFG/stock_snapshot.hpp").read_text()
            for forbidden in ("QueueSubmit(","WaitForFences(","vkWaitSemaphores(","AllocateCommandBuffers("):
                self.assertNotIn(forbidden,header)

    @unittest.skipUnless(shutil.which("git") and shutil.which("g++"),"requires git and GCC")
    def test_stock_stage1_invalidation_indentation_and_scope(self):
        # Compile exact snippets from the patched pinned source (including the
        # following *stock* if line), not reformatted approximations. This
        # reproduces GCC's real -Werror=misleading-indentation diagnostic
        # without requiring all compositor dependencies.
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            (root/"src").mkdir()
            for name in ("steamcompmgr.cpp","rendervulkan.cpp","rendervulkan.hpp","commit.h"):
                (root/"src"/name).write_bytes((Path(SOURCE)/"src"/name).read_bytes())
            for name in ("gamescope-stage0-observer.patch","gamescope-stage1-stock-snapshot.patch"):
                subprocess.run(["git","apply",str(HERE/name)],cwd=root,check=True)
            source=(root/"src/steamcompmgr.cpp").read_text()
            def extract(start,following,offset=0):
                a=source.index(start,offset)
                a=source.rfind("\n",0,a)+1
                b=source.index(following,a)
                b=source.index("\n",b)+1
                return source[a:b]
            top=extract("// Even discarded/repeated submissions invalidate an older provenance.",
                        "if ( w == nullptr )")
            nested=extract("if ( allyfg::gamescope_integration::snapshot_target_app_id() )",
                           "if ( !s_BufferMemos.LookupVulkanTexture( import.buf.get() ) )",
                           source.index("for ( auto &import : imports )"))
            fixture=(
                '#include <cassert>\n'
                'namespace allyfg::gamescope_integration {\n'
                'int target=0;\nint snapshot_target_app_id(){ return target; }\n}\n'
                'struct Texture { int allyFgSourceCommit=7; } texture;\n'
                'struct Memo { Texture* LookupVulkanTexture(void* p){return p?&texture:nullptr;} } s_BufferMemos;\n'
                'struct Buffer { void* ptr; void* get() const{return ptr;} };\n'
                'struct Import { Buffer buf; };\nint stock=0;\n'
                'void update_wayland_res(void* buf, void* w) {\n'
                +top+'\t{ ++stock; }\n}\n'
                'void check_new_non_toplevel_res(Import (&imports)[1]) {\n'
                '\tfor ( auto &import : imports )\n\t{\n'
                +nested+'\t\t{ ++stock; }\n\t}\n}\n'
                'int main(){\n'
                ' update_wayland_res(&texture,nullptr); assert(stock==1 && texture.allyFgSourceCommit==7);\n'
                ' Import empty[1]{{{nullptr}}}; check_new_non_toplevel_res(empty); assert(stock==2);\n'
                ' allyfg::gamescope_integration::target=1;\n'
                ' update_wayland_res(&texture,nullptr); assert(stock==3 && texture.allyFgSourceCommit==0);\n'
                ' texture.allyFgSourceCommit=7; Import filled[1]{{{&texture}}};\n'
                ' check_new_non_toplevel_res(filled); assert(stock==3 && texture.allyFgSourceCommit==0);\n'
                ' check_new_non_toplevel_res(empty); assert(stock==4);\n'
                '}\n')
            test_source=root/"invalidation.cpp"
            test_source.write_text(fixture)
            output=root/"invalidation"
            subprocess.run(["g++","-std=c++23","-fno-exceptions","-ffast-math",
                "-Wall","-Wextra","-Wmisleading-indentation","-Werror",
                str(test_source),"-o",str(output)],check=True)
            subprocess.run([str(output)],check=True)

    @unittest.skipUnless(shutil.which("g++"),"requires C++20 compiler")
    def test_pinned_no_exceptions_observer_and_worker(self):
        meson=(Path(SOURCE)/"meson.build").read_text()
        self.assertIn("'-fno-exceptions'",meson)
        self.assertIn("'-ffast-math'",meson)
        with tempfile.TemporaryDirectory() as work:
            for name in ("latest_worker","observer"):
                output=Path(work)/name
                subprocess.run(["g++","-std=c++20","-fno-exceptions","-ffast-math",
                    "-pthread","-Wall","-Wextra","-Werror","-pedantic",
                    str(HERE/f"test_{name}.cpp"),"-o",str(output)],check=True)
                subprocess.run([str(output)],check=True)

    def test_changed_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            for relative in probe.SOURCE_FILES:
                target=root/relative
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes((Path(SOURCE)/relative).read_bytes())
            with (root/"src/pipewire.cpp").open("ab") as output:
                output.write(b"\n// drift\n")
            with self.assertRaisesRegex(ValueError,"src/pipewire.cpp"):
                probe.verify_source(root)


if __name__=="__main__":
    unittest.main()
