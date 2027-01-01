"""Pinned scheduler causality: Stage9 is post-stock-handoff, never early B."""
from pathlib import Path
import tempfile
import unittest
import test_raw_sdr_source as sdr
from test_rife_stage9_source import PATCHES


def ordered(body, *markers):
    """Check concrete source order, not actual GPU/host execution or time."""
    positions = [body.index(marker) for marker in markers]
    if positions != sorted(set(positions)):
        raise AssertionError(f"source order differs: {markers!r}")


@unittest.skipUnless(sdr.SOURCE, "requires actual pinned pristine Gamescope source")
class EarlyCaptureCausality(unittest.TestCase):
    def test_stage9_owned_pair_is_after_same_b_stock_handoff_attempt(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            sdr.prepare(root, PATCHES)
            steam = (root / "src/steamcompmgr.cpp").read_text()
            vk = (root / "src/rendervulkan.cpp").read_text()
            stock = (root / "src/AllyFG/stock_downscale.hpp").read_text()
            wayland = (root / "src/Backends/WaylandBackend.cpp").read_text()
            drm = (Path(sdr.SOURCE) / "src/Backends/DRMBackend.cpp").read_text()
            self.assertFalse(any("src/Backends/DRMBackend.cpp" in (sdr.HERE / p).read_text()
                                 for p in PATCHES))

            # The actual selected ready commit is tagged and passed into the
            # ordinary paint path; no generated source or second submit here.
            self.assertIn("frameInfo->allyFgBase.rife = rife_observe_selected_base(pFocus,w,lastCommit.get());", steam)
            paint = steam[steam.index("\npaint_all( global_focus_t"):steam.index("pConnector->Present( &frameInfo, async )") + len("pConnector->Present( &frameInfo, async )")]
            self.assertIn("struct FrameInfo_t frameInfo = {};", paint)
            loop = steam[steam.index("// Handle presentation-time stuff"):]
            ordered(loop, "handle_presented_xdg();", "paint_all( pPaintFocus,", "vulkan_garbage_collect();",
                    "rife_observe_selected_base(focus,window,", "capture_poll(window->appID,")
            self.assertEqual(steam.count("vulkan_garbage_collect();"), 1)

            # The reduced and native copies share B's stock Vulkan command,
            # not a pre-handoff acquire job. Actual wait(reset=true) alone
            # does not notify the diagnostic slots; only later GC does.
            composite = vk[vk.index("std::optional<uint64_t> vulkan_composite("):vk.index("void vulkan_wait(")]
            ordered(composite, "rife_record(*cmdBuffer,", "g_device.submit(std::move(cmdBuffer))",
                    "downscale_submitted(*allyDownscale,sequence)")
            self.assertEqual(vk.count("rife_record(*cmdBuffer,"), 1)
            gc = vk[vk.index("void CVulkanDevice::garbageCollect("):vk.index("VulkanTimelineSemaphore_t::~")]
            ordered(gc, "GetSemaphoreCounterValue", "resetCmdBuffers(currentSeqNo)", "downscale_note_completed(currentSeqNo)")
            self.assertEqual(vk.count("downscale_note_completed("), 1)
            wait = vk[vk.index("void CVulkanDevice::wait("):vk.index("void CVulkanDevice::waitIdle(")]
            ordered(wait, "WaitSemaphores", "resetCmdBuffers(sequence)")
            self.assertNotIn("note_completed", wait)
            poll = stock[stock.index("void poll(uint32_t"):stock.index("uint64_t diagnostic_count()")]
            ordered(poll, "s.sequence>completed_", "full_copy_->seal", "states_.completed(*s.ticket,publish)")
            worker = stock[stock.index("full_pairs_->accept"):]
            ordered(worker, "full_pairs_->accept", "states_.worker_finished(*ticket)")
            self.assertIn("full_copy_->record_prepared", stock)

            # Neither successful stock path returns to main-loop GC before
            # its B backend handoff attempt. This does not claim B displayed.
            nested = wayland[wayland.index("int CWaylandConnector::Present("):wayland.index("GamescopeScreenType CWaylandConnector::GetScreenType()")]
            ordered(nested, "vulkan_composite(", "vulkan_wait( *oCompositeResult, true )", "m_Planes[0].Present(",
                    "m_Planes[i].Commit();", "wl_display_flush(")
            embedded = drm[drm.index("// Composition Path"):drm.index("virtual void DirtyState", drm.index("// Composition Path"))]
            ordered(embedded, "vulkan_composite(", "vulkan_wait( *oCompositeResult, true )", "return Commit( &compositeFrameInfo );")
            # A second stock Present call is not a bounded reservation.
            self.assertIn("drm->uPendingFlipCount.wait( uNewPendingFlipCount )", drm)

    def test_pre_handoff_candidate_boundary_is_not_an_owner_today(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            sdr.prepare(root, PATCHES)
            steam = (root / "src/steamcompmgr.cpp").read_text()
            vk = (root / "src/rendervulkan.cpp").read_text()
            commit = (root / "src/commit.cpp").read_text()
            signal = commit[commit.index("void commit_t::Signal()"):commit.index("void commit_t::OnPollHangUp()")]
            ordered(signal, "present_time = now", "listCommitsDoneLock", "listCommitsDone.push_back")
            done = steam[steam.index("static gamescope::CommitQueue::SelectionResult handle_done_commit("):steam.index("void handle_done_commits_xwayland(")]
            ordered(done, "CommitQueue::Select", "hold_done_commit(", "(*selected)->done = true", "HeldCommits[ HELD_COMMIT_BASE ] = (*selected)", "w->commit_queue.erase(")
            loop = steam[steam.index("// Import can add ready commits to the done list."):]
            ordered(loop, "handle_done_commits_xwayland(", "steamcompmgr_check_xdg(", "handle_presented_xdg();", "paint_all( pPaintFocus,")
            # Stock command infrastructure may allocate, wait indefinitely
            # and submit into the one stock queue; not an early nonblocking
            # capture owner which can be called from the acquire worker.
            allocate = vk[vk.index("std::unique_ptr<CVulkanCmdBuffer> CVulkanDevice::commandBuffer()"):vk.index("uint64_t CVulkanDevice::submitInternal(")]
            self.assertIn("AllocateCommandBuffers", allocate)
            descriptor = vk[vk.index("VkDescriptorSet CVulkanDevice::descriptorSet("):vk.index("uint64_t CVulkanDevice::submit(")]
            self.assertIn("WaitSemaphores( device(), &waitInfo, ~0ull )", descriptor)
            submit = vk[vk.index("uint64_t CVulkanDevice::submitInternal("):vk.index("VkDescriptorSet CVulkanDevice::descriptorSet(")]
            self.assertIn("we only have one queue", submit)
            self.assertIn("vk.QueueSubmit(", submit)


if __name__ == "__main__":
    unittest.main()
