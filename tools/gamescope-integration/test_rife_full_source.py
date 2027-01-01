"""Actual stock API-shaped full native retention, no Vulkan driver or desktop."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from test_stock_snapshot_api import RENDER,TIMELINE,HEADERS,HAS_COMPILER
HERE=Path(__file__).resolve().parent
@unittest.skipUnless(HAS_COMPILER,"requires GCC and Vulkan headers")
class RifeFullSourceTest(unittest.TestCase):
    def test_exact_copy_ownership(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);ally=root/"AllyFG";ally.mkdir()
            for name in ("stock_rife_full_source.hpp","rife_stage4_adapter.hpp","raw_image_capability.hpp","raw_sdr_admission.hpp","snapshot_slots.hpp","pair_gate.hpp"):
                shutil.copyfile(HERE/name,ally/name)
            render=RENDER.replace('#include "Timeline.h"','#include "Timeline.h"\n#include "AllyFG/raw_image_capability.hpp"\n#include "AllyFG/raw_sdr_admission.hpp"')
            render=render.replace("VkImage vkImage(); void* GetBackendFb();", """VkImage vkImage(); void* GetBackendFb(); VkImageView srgbView();
    std::optional<allyfg::gamescope_integration::RawSampleCapability> proof;
    const auto& AllyRawSampleCapability() const { return proof; }""")
            render=render.replace("enum {GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB=1};", "enum GamescopeAppTextureColorspace { GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR=0, GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB, GAMESCOPE_APP_TEXTURE_COLORSPACE_SCRGB, GAMESCOPE_APP_TEXTURE_COLORSPACE_HDR10_PQ, GAMESCOPE_APP_TEXTURE_COLORSPACE_PASSTHRU };")
            render=render.replace("        std::weak_ptr<gamescope::CReleaseTimelinePoint> release;", "        std::weak_ptr<gamescope::CReleaseTimelinePoint> release;\n        allyfg::gamescope_integration::RawSdrEvidence color{};")
            render=render.replace("        int colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB;", "        GamescopeAppTextureColorspace colorspace=GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR;\n        std::shared_ptr<void> hdr_metadata_blob;")
            (root/"rendervulkan.hpp").write_text(render);(root/"Timeline.h").write_text(TIMELINE)
            main=root/"mock.cpp";shutil.copyfile(HERE/"test_rife_full_source_mock.cpp",main)
            binary=root/"mock"
            subprocess.run(["g++","-std=c++23","-fno-exceptions","-ffast-math","-pthread","-Wall","-Wextra","-Werror","-pedantic","-I",HEADERS,str(main),"-o",str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=10)
    @unittest.skipUnless(os.environ.get("GAMESCOPE_SOURCE_DIR"),"requires exact pinned source")
    def test_pinned_stock_source_contract(self):
        import test_raw_sdr_source as sdr
        import test_rife_stage7_source as stage7
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            sdr.prepare(root,stage7.PATCHES)
            raw=(root/"src/rendervulkan.cpp").read_text()
            barrier=raw[raw.index("void CVulkanCmdBuffer::insertBarrier("):raw.index("CVulkanDevice g_device;")]
            self.assertIn("VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_TRANSFER_READ_BIT",barrier)
            self.assertIn(".dstAccessMask = flush ? 0u : read_bits | write_bits",barrier)
            self.assertIn("VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT",barrier)
            end=raw[raw.index("void CVulkanCmdBuffer::end()"):raw.index("void CVulkanCmdBuffer::bindColorMgmtLuts")]
            self.assertIn("insertBarrier(true)",end);self.assertIn("m_textureRefs.emplace_back(std::move(texture))",end)
            reset=raw[raw.index("void CVulkanCmdBuffer::reset()"):raw.index("void CVulkanCmdBuffer::begin()")]
            self.assertLess(reset.index("ResetCommandBuffer"),reset.index("m_releasePoints.clear()"))
            self.assertIn("m_ExternalDependencies.clear()",reset)
            # Actual applied Stage7 template, not the top-level historical
            # Stage4 mirror with its unreachable old SRGB-view check.
            applied=(root/"src/AllyFG/stock_downscale.hpp").read_text()
            self.assertIn("template<bool Rife>",applied)
            source=applied[applied.index("static bool source_admitted("):applied.index("std::optional<SnapshotSlots::Ticket> record(")]
            predicate="raw_sdr_admitted(src->format(),layer.colorspace==GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR,tag.color)"
            self.assertIn(predicate,source);self.assertIn("!layer.hdr_metadata_blob",source)
            self.assertNotIn("GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB",source)
            self.assertLess(applied.index("cmd.AddDependency"),applied.index("cmd.insertBarrier()"))
            self.assertLess(applied.index("cmd.AddReleasePoint"),applied.index("cmd.insertBarrier()"))
            self.assertIn("cmd.allyFgTransferWait=true",applied)
            self.assertLess(raw.index("resetCmdBuffers(currentSeqNo)"),raw.index("downscale_note_completed(currentSeqNo)"))
            i=raw.index("allyDownscale = allyfg::gamescope_integration::rife_record(*cmdBuffer")
            seq=raw.index("uint64_t sequence = g_device.submit(std::move(cmdBuffer));",i)
            self.assertLess(seq,raw.index("downscale_submitted(*allyDownscale,sequence)",seq))
            render=(root/"src/rendervulkan.hpp").read_text()
            self.assertIn("allyfg::gamescope_integration::RawSdrEvidence color{};",render)
            self.assertIn("std::shared_ptr<gamescope::BackendBlob> hdr_metadata_blob;",render)
            enum=(Path(os.environ["GAMESCOPE_SOURCE_DIR"])/"src/gamescope_shared.h").read_text()
            self.assertIn("GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR = 0,",enum)
            self.assertIn("GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB,",enum)
            mapping=(root/"src/commit.cpp").read_text()
            self.assertIn("return VkColorSpaceToGamescopeAppTextureColorSpace(vulkanTex->format(), colorspace);",mapping)
            self.assertIn("lastCommit->AllyRawSourceColor()",(root/"src/steamcompmgr.cpp").read_text())
        h=(HERE/"stock_rife_full_source.hpp").read_text()
        self.assertIn("!"+predicate,h);self.assertIn("||layer.hdr_metadata_blob||",h)
        self.assertNotIn("GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB",h)
        for forbidden in ("QueueSubmit(","WaitForFences(","WaitSemaphores(","AllocateCommandBuffers(","vkCmdBlitImage"):
            self.assertNotIn(forbidden,h)
if __name__=="__main__":unittest.main()
