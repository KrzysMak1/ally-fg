"""RIFE tensor ABI and optional genuine offscreen Vulkan integration tests."""
from array import array
import importlib.util
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MODEL_W, MODEL_H = 384, 256
N = MODEL_W * MODEL_H


class FieldPackingTest(unittest.TestCase):
    def module(self):
        spec = importlib.util.spec_from_file_location("rife_fields", HERE / "pack_fields.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_interleaves_planes_in_backward_gather_lane_order(self):
        pack = self.module().pack_fields
        planes = [bytearray(struct.pack("<f", v) * N) for v in (1, -2, 3, -4)]
        for p, value in zip(planes, (-5, 6, -7, 8)):
            struct.pack_into("<f", p, (N-1)*4, value)
        mask = struct.pack("<f", 0.25) * N
        flow_rgba, actual_mask = pack(b"".join(planes), mask)
        self.assertEqual(len(flow_rgba), N * 16)
        self.assertEqual(struct.unpack_from("<4f", flow_rgba, 0), (1, -2, 3, -4))
        self.assertEqual(struct.unpack_from("<4f", flow_rgba, (N-1)*16), (-5, 6, -7, 8))
        self.assertEqual(actual_mask, mask)

    def test_rejects_malformed_or_nonfinite_tensors(self):
        pack = self.module().pack_fields
        flow = b"\0" * (N * 16)
        mask = b"\0" * (N * 4)
        for a,b in [(flow[:-4], mask), (flow, mask+b"\0"), (flow+b"\0", mask)]:
            with self.assertRaises(ValueError):
                pack(a,b)
        for value in (float("inf"), float("nan"), -float("inf"), 1e30):
            with self.assertRaises(ValueError):
                pack(struct.pack("<f", value)+flow[4:], mask)
        for value in (float("inf"), float("nan"), -0.01, 1.01):
            with self.assertRaises(ValueError):
                pack(flow, struct.pack("<f", value)+mask[4:])


TOOLS = ("glslangValidator", "spirv-val", "spirv-dis")
HAS_TOOLS = all(shutil.which(x) for x in TOOLS)


@unittest.skipUnless(HAS_TOOLS, "requires shader tools")
class ShaderTest(unittest.TestCase):
    def test_actual_rife_shader_compiles_and_validates(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)/"out"
            result = subprocess.run([sys.executable, str(HERE/"compile_rife.py"),
                                     "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run(["spirv-val","--target-env","vulkan1.1",
                            str(output/"rife_compose.spv")], check=True)

    def test_descriptor_drift_fails_closed(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            changed=root/"changed.frag"
            source=(HERE/"rife_compose.frag").read_text()
            self.assertIn("binding = 3",source)
            changed.write_text(source.replace("binding = 3","binding = 4",1))
            output=root/"out"
            result=subprocess.run([sys.executable,str(HERE/"compile_rife.py"),
                                   "--source",str(changed),"--output",str(output)],
                                  capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("descriptor contract",result.stderr)
            self.assertFalse(output.exists())


BINARY = os.environ.get("ALLY_RIFE_SMOKE_BIN")
VERTEX = os.environ.get("ALLY_RIFE_VERTEX_DIR")
FRAGMENT = os.environ.get("ALLY_RIFE_FRAGMENT_DIR")


@unittest.skipUnless(BINARY and VERTEX and FRAGMENT,
                     "set ALLY_RIFE_SMOKE_BIN, ALLY_RIFE_VERTEX_DIR, ALLY_RIFE_FRAGMENT_DIR")
class VulkanTest(unittest.TestCase):
    def run_smoke(self,fragment):
        return subprocess.run([BINARY,VERTEX,str(fragment)],capture_output=True,text=True,timeout=60)

    def test_actual_model_and_native_size_render(self):
        result=self.run_smoke(FRAGMENT)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertNotIn("Validation Error",result.stderr+result.stdout)
        for name in ("model mask A", "model mask B", "model midpoint", "model shifted",
                     "native shifted", "native varying fields", "native corners"):
            self.assertIn("PASS RIFE "+name,result.stdout)

    def test_external_packed_nchw_fixture_reaches_gpu(self):
        def planar(lane):
            values=array("f")
            for y in range(MODEL_H):
                for x in range(MODEL_W):
                    v=((3*x+2*y)%11-5, (x+3*y)%9-4, (2*x+5*y)%13-6,
                       (x+2*y)%7-3, ((3*x+5*y)%9)/8.0)[lane]
                    values.append(v)
            if sys.byteorder!="little":
                values.byteswap()
            return values.tobytes()
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            flow=root/"flow.nchw"
            mask=root/"mask.nchw"
            flow.write_bytes(b"".join(planar(i) for i in range(4)))
            mask.write_bytes(planar(4))
            output=root/"packed"
            subprocess.run([sys.executable,str(HERE/"pack_fields.py"),"--flow",str(flow),
                            "--mask",str(mask),"--output",str(output)],
                           capture_output=True,text=True,check=True)
            result=subprocess.run([BINARY,VERTEX,FRAGMENT,str(output)],
                                  capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertIn("Loaded packed external fixture fields",result.stdout)
            self.assertIn("PASS RIFE native varying fields",result.stdout)
            self.assertNotIn("Validation Error",result.stderr+result.stdout)

    @unittest.skipUnless(HAS_TOOLS,"requires shader tools for mutation")
    def test_reversed_gather_direction_is_detected(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            changed=root/"changed.frag"
            source=(HERE/"rife_compose.frag").read_text()
            original="nativeIndex + flow.xy * nativePerModel"
            self.assertIn(original,source)
            changed.write_text(source.replace(original,"nativeIndex - flow.xy * nativePerModel",1))
            output=root/"out"
            subprocess.run([sys.executable,str(HERE/"compile_rife.py"),
                            "--source",str(changed),"--output",str(output)],
                           capture_output=True,text=True,check=True)
            result=self.run_smoke(output)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("model shifted",result.stderr)
            self.assertIn("pixel mismatch",result.stderr)

    @unittest.skipUnless(HAS_TOOLS,"requires shader tools for mutation")
    def test_wrong_grid_alignment_is_detected(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            changed=root/"changed.frag"
            source=(HERE/"rife_compose.frag").read_text()
            original="nativeIndex * modelLast / nativeLast"
            self.assertIn(original,source)
            changed.write_text(source.replace(original,
                "(nativeIndex + vec2(0.5)) * (modelLast + vec2(1.0)) / (nativeLast + vec2(1.0)) - vec2(0.5)",1))
            output=root/"out"
            subprocess.run([sys.executable,str(HERE/"compile_rife.py"),
                            "--source",str(changed),"--output",str(output)],
                           capture_output=True,text=True,check=True)
            result=self.run_smoke(output)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("native varying fields",result.stderr)
            self.assertIn("pixel mismatch",result.stderr)


if __name__=="__main__":
    unittest.main()
