"""Neutral validation for opt-in software-only probe, no Vulkan/session use."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("nested_software_probe",here/"nested_software_probe.py")
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ManifestTest(unittest.TestCase):
    def test_only_software_manifest_and_isolated_environment(self):
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"icd.json"
            path.write_text(json.dumps({"file_format_version":"1.0.0","ICD":{"library_path":"libvulkan_lvp.so","api_version":"1.4.305"}}))
            resolved=probe.software_manifest(path)
            self.assertEqual(resolved,path.resolve())
            source={"VK_DRIVER_FILES":"another-gpu.json","VK_ICD_FILENAMES":"gpu.json","VK_ADD_DRIVER_FILES":"other.json",
                    "DISPLAY":":0","WAYLAND_DISPLAY":"real","VK_INSTANCE_LAYERS":"test",
                    "LD_LIBRARY_PATH":"/trusted"}
            env=probe.probe_environment(resolved,source)
            self.assertEqual(env["VK_DRIVER_FILES"],str(resolved))
            self.assertEqual(env["VK_ICD_FILENAMES"],str(resolved))
            self.assertEqual(env["VK_LOADER_LAYERS_DISABLE"],"~implicit~")
            self.assertEqual(env["LD_LIBRARY_PATH"],"/trusted")
            self.assertEqual(env["ALLYFG_EXPLICIT_SOFTWARE_PROBE"],"1")
            for key in ("VK_ADD_DRIVER_FILES","DISPLAY",
                        "WAYLAND_DISPLAY","VK_INSTANCE_LAYERS"):
                self.assertNotIn(key,env)

    def test_reject_other_driver_or_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"icd.json"
            def config(**driver):
                return {"file_format_version":"1.0.0","ICD":{"library_path":"libvulkan_lvp.so",
                        "api_version":"1.4.305",**driver}}
            for value in (None,{"ICD":{}},config(library_path="libvulkan_radeon.so"),
                          config(library_path="libvulkan_lvp.so;libvulkan_intel.so"),
                          config(api_version=None),config(api_version="not-a-version"),
                          config(is_portability_driver="false"),config(library_arch=64),
                          {"file_format_version":"x","ICD":{}},config(unknown_field=1)):
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    probe.software_manifest(path)
            path.write_bytes(b" "*65537)
            with self.assertRaises(ValueError):
                probe.software_manifest(path)

    def test_duplicate_keys_invalid_constants_and_fifo_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"icd.json"
            for malformed in (
                '{"file_format_version":"1.0.0","ICD":{},"ICD":{"api_version":"1.0.0","library_path":"libvulkan_lvp.so"}}',
                '{"file_format_version":"1.0.0","ICD":{"api_version":"1.0.0","library_path":"libvulkan_radeon.so","library_path":"libvulkan_lvp.so"}}',
                '{"file_format_version":"1.0.0","ICD":{"library_path":"libvulkan_lvp.so","api_version":NaN}}'):
                path.write_text(malformed)
                with self.assertRaises(ValueError):
                    probe.software_manifest(path)
            fifo=Path(work)/"fifo.json"
            os.mkfifo(fifo)
            # Separate process so the old blocking-open bug cannot hang tests.
            code=(
                "import sys; sys.path.insert(0,sys.argv[1]); "
                "from nested_software_probe import software_manifest\n"
                "try:\n software_manifest(sys.argv[2])\n"
                "except ValueError as exc:\n print(exc); sys.exit(2)\n"
                "sys.exit(1)\n")
            result=subprocess.run([sys.executable,"-c",code,str(here),str(fifo)],
                                  capture_output=True,text=True,timeout=2)
            self.assertEqual(result.returncode,2,result.stdout+result.stderr)
            self.assertIn("regular file",result.stdout)

    @unittest.skipUnless(os.environ.get("GAMESCOPE_SOURCE_DIR"),"optional pinned source")
    def test_exact_unconditional_requirements(self):
        tree=Path(os.environ["GAMESCOPE_SOURCE_DIR"])
        source=(tree/"src/rendervulkan.cpp").read_text()
        start=source.index("enabledExtensions.push_back( VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME )")
        end=source.index("#if 0",start)
        required=("VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME","VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME",
                  "VK_KHR_EXTERNAL_SEMAPHORE_FD_EXTENSION_NAME","VK_EXT_ROBUSTNESS_2_EXTENSION_NAME")
        for ext in required:
            self.assertIn(f"enabledExtensions.push_back( {ext} )",source[start:end])
            self.assertIn(ext,(here/"nested_software_probe.c").read_text())
        self.assertIn("drmSyncobjFDToHandle( g_device.drmRenderFd()", (tree/"src/Timeline.cpp").read_text())
        headless=(tree/"src/Backends/HeadlessBackend.cpp").read_text()
        self.assertIn("virtual int Present( const FrameInfo_t *pFrameInfo, bool bAsync ) override",headless)
        self.assertNotIn("vulkan_composite(",headless)


    @unittest.skipUnless(os.environ.get("GAMESCOPE_SOURCE_DIR"),"optional pinned source")
    def test_exact_dedicated_output_allocation_blockers(self):
        tree=Path(os.environ["GAMESCOPE_SOURCE_DIR"])
        source=(tree/"src/rendervulkan.cpp").read_text()
        self.assertIn("{ DRM_FORMAT_ARGB8888, VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_B8G8R8A8_SRGB",source)
        output=source[source.index("static bool vulkan_make_output_images("):]
        for field in ("bFlippable","bStorage","bTransferSrc","bSampled"):
            self.assertIn(f"outputImageflags.{field} = true", output[:1000])
        query=source[source.index("static VkResult getModifierProps"):source.index("static VkImageViewType VulkanImageTypeToViewType")]
        for term in ("VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT",
                     "VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT","VkImageFormatListCreateInfo",
                     "GetPhysicalDeviceImageFormatProperties2"):
            self.assertIn(term,query)
        init=source[source.index("bool CVulkanTexture::BInit("):]
        for term in ("assert( modifiers.size() > 0 )",
                     "uint32_t(g_device.findMemoryType(properties, memRequirements.memoryTypeBits))",
                     "m_pBackendFb = GetBackend()->ImportDmabufToBackend( &m_dmabuf )"):
            self.assertIn(term,init)
        self.assertLess(init.index("GetMemoryFdKHR(g_device.device()"),init.index("GetImageDrmFormatModifierPropertiesEXT( g_device.device()"))
        backend=(tree/"src/Backends/WaylandBackend.cpp").read_text()
        self.assertIn("wl_registry_bind( pRegistry, uName, &zwp_linux_dmabuf_v1_interface, 3u )",backend)
        self.assertIn("zwp_linux_buffer_params_v1_create_immed(",backend)
        self.assertNotIn("zwp_linux_buffer_params_v1_create(",backend)


if __name__=="__main__":
    unittest.main()
