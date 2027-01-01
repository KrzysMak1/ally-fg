"""Stage4 stock-command compute source/mock qualification, not actual GPU execution."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from test_stock_snapshot_api import RENDER, TIMELINE, HEADERS, HAS_COMPILER

HERE = Path(__file__).resolve().parent
SOURCE = os.environ.get("GAMESCOPE_SOURCE_DIR")


@unittest.skipUnless(HAS_COMPILER, "requires GCC and actual Vulkan headers")
class DownscaleMockTest(unittest.TestCase):
    def test_api_shaped_stock_command_lifetime(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "AllyFG").mkdir()
            for name in ("stock_downscale.hpp", "stock_snapshot.hpp", "snapshot_slots.hpp", "observer.hpp",
                         "latest_worker.hpp", "raw_image_capability.hpp"):
                shutil.copyfile(HERE / name, root / "AllyFG" / name)
            extra_functions = "".join(f"        PFN_vk{n} {n};\n" for n in (
                "GetPhysicalDeviceProperties", "GetPhysicalDeviceQueueFamilyProperties", "CreateShaderModule",
                "CreateComputePipelines", "DestroyPipeline", "CreateDescriptorSetLayout", "DestroyDescriptorSetLayout",
                "CreatePipelineLayout", "DestroyPipelineLayout", "CreateDescriptorPool", "DestroyDescriptorPool",
                "AllocateDescriptorSets", "UpdateDescriptorSets", "CreateSampler", "DestroySampler", "DestroySemaphore",
                "CmdBindPipeline", "CmdBindDescriptorSets", "CmdDispatch"))
            render = RENDER.replace('#include "Timeline.h"', '#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"')
            render = render.replace("VkImage vkImage(); void* GetBackendFb();", """VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
            render = render.replace("        PFN_vkMapMemory MapMemory;", extra_functions+"        PFN_vkMapMemory MapMemory;")
            (root / "rendervulkan.hpp").write_text(render)
            (root / "Timeline.h").write_text(TIMELINE)
            main = root / "mock.cpp"
            shutil.copyfile(HERE / "test_stock_downscale_mock.cpp", main)
            binary = root / "mock"
            subprocess.run(["g++", "-std=c++23", "-fno-exceptions", "-ffast-math", "-pthread", "-Wall", "-Wextra",
                            "-Wmisleading-indentation", "-Werror", "-I", HEADERS, str(main), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)
            for mode in ("conflict", "native", "raw-off"):
                subprocess.run([str(binary), mode], check=True, timeout=5)

    @unittest.skipUnless(SOURCE and shutil.which("git"), "requires pristine pinned source and Git")
    def test_proposed_stage4_applies_and_uses_same_stock_sequence(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("steamcompmgr.cpp", "rendervulkan.cpp", "rendervulkan.hpp", "commit.h", "meson.build", "Backends/WaylandBackend.cpp"):
                dest = root / "src" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((Path(SOURCE) / "src" / name).read_bytes())
            for name in ("gamescope-stage0-observer.patch", "gamescope-stage1-stock-snapshot.patch",
                         "gamescope-stage2-wayland-identity.patch", "gamescope-stage3-raw-sample-capability.patch",
                         "gamescope-stage4-stock-downscale.patch"):
                p = HERE / name
                subprocess.run(["git", "apply", "--check", str(p)], cwd=root, check=True)
                subprocess.run(["git", "apply", str(p)], cwd=root, check=True)
            self.assertEqual((root / "src/AllyFG/stock_downscale.hpp").read_bytes(), (HERE / "stock_downscale.hpp").read_bytes())
            self.assertEqual((root / "src/shaders/cs_allyfg_diagnostic_downscale.comp").read_bytes(), (HERE / "diagnostic_downscale.comp").read_bytes())
            source = (root / "src/rendervulkan.cpp").read_text()
            self.assertLess(source.index("resetCmdBuffers(currentSeqNo)"), source.index("downscale_note_completed(currentSeqNo)"))
            self.assertLess(source.index("downscale_record(*cmdBuffer"), source.index("CompositeTimingBegin( cmdBuffer.get() )", source.index("downscale_record(*cmdBuffer")))
            i = source.index("uint64_t sequence = g_device.submit(std::move(cmdBuffer));", source.index("downscale_record(*cmdBuffer"))
            self.assertLess(i, source.index("downscale_submitted(*allyDownscale,sequence)", i))
            self.assertIn("shaders/cs_allyfg_diagnostic_downscale.comp", (root / "src/meson.build").read_text())
            header = (HERE / "stock_downscale.hpp").read_text()
            for forbidden in ("QueueSubmit(", "WaitForFences(", "WaitSemaphores(", "AllocateCommandBuffers(", "vkCmdBlitImage"):
                self.assertNotIn(forbidden, header)


if __name__ == "__main__":
    unittest.main()
