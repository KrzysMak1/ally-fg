import struct
import tempfile
import unittest
from pathlib import Path
from elf_audit import inspect, audit

def fixture(path, needed=("libxrt.so",), runpath="$ORIGIN", soname="provider.so", machine=62):
    strings=bytearray(b"\0")
    def put(s):
        at=len(strings);strings.extend(s.encode()+b"\0");return at
    entries=[(1,put(x)) for x in needed]+[(29,put(runpath)),(14,put(soname))]
    entries.extend([(5,0x400300),(10,len(strings)),(0,0)])
    dyn=b"".join(struct.pack("<qQ",*e) for e in entries)
    data=bytearray(0x300+len(strings))
    data[:64]=struct.pack("<16sHHIQQQIHHHHHH",b"\x7fELF\x02\x01\x01"+bytes(9),3,machine,1,0,64,0,0,64,56,2,0,0,0)
    data[64:120]=struct.pack("<IIQQQQQQ",1,4,0,0x400000,0,len(data),len(data),4096)
    data[120:176]=struct.pack("<IIQQQQQQ",2,4,0x200,0x400200,0,len(dyn),len(dyn),8)
    data[0x200:0x200+len(dyn)]=dyn
    data[0x300:]=strings
    path.write_bytes(data)

class Tests(unittest.TestCase):
    def test_explicit_origin_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"provider.so"; dep=root/"libxrt.so"
            fixture(source);fixture(dep,needed=(),soname="libxrt.so")
            report=audit(source,[])
            self.assertEqual(report["dependencies"][0]["candidates"][0]["path"],str(dep))
            self.assertFalse(report["loader_resolution_verified"])
    def test_missing_and_ambiguity_and_wrong_machine(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/"provider.so";other=root/"other";other.mkdir()
            fixture(source,needed=("libxrt.so","missing.so"))
            fixture(root/"libxrt.so",needed=(),soname="libxrt.so")
            fixture(other/"libxrt.so",needed=(),soname="libxrt.so",machine=183)
            deps=audit(source,[other])["dependencies"]
            self.assertEqual(len(deps[0]["candidates"]),2)
            self.assertTrue(deps[0]["ambiguous"])
            self.assertIn("error",deps[0]["candidates"][0])
            self.assertFalse(deps[1]["candidates"])
    def test_bad_elf_and_unexpanded_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); file=root/"bad.so";file.write_bytes(b"not elf")
            with self.assertRaises(ValueError):inspect(file)
            fixture(file,runpath="$LIB:/relative")
            self.assertTrue(audit(file,[])["unresolved_search_entries"])
    def test_truncation(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"p.so";fixture(file);file.write_bytes(file.read_bytes()[:0x301])
            with self.assertRaises(ValueError):inspect(file)

    def test_empty_and_unknown_origin_suffix_not_resolved(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"p.so";fixture(file,runpath=":$ORIGIN_SUFFIX")
            self.assertEqual(len(audit(file,[])["unresolved_search_entries"]),2)

    def test_bounds_before_decoding_and_resolving(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); file=root/"p.so"
            fixture(file,needed=("a","b","c"))
            with patch("elf_audit.MAX_NEEDED",2),self.assertRaisesRegex(ValueError,"needed"):
                inspect(file)
            fixture(file,needed=("ab"*5,))
            with patch("elf_audit.MAX_STRING_LENGTH",8),self.assertRaisesRegex(ValueError,"string"):
                inspect(file)
            fixture(file,runpath="/a:/b:/c")
            with patch("elf_audit.MAX_SEARCH_ENTRIES",2),self.assertRaisesRegex(ValueError,"search"):
                audit(file,[])
            fixture(file,needed=("a","b"),runpath="/a:/b")
            with patch("elf_audit.MAX_PROBES",3),self.assertRaisesRegex(ValueError,"probe"):
                audit(file,[])

    def test_executable_and_pie_candidates_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"p.so"; a=root/"a"; b=root/"b"
            fixture(source,needed=("a","b"));fixture(a,needed=(),soname="a");fixture(b,needed=(),soname="b")
            data=bytearray(a.read_bytes());struct.pack_into("<H",data,16,2);a.write_bytes(data)
            data=bytearray(b.read_bytes())
            # Replace terminal DT_NULL with DF_1_PIE then extend dynamic segment.
            off=0x200
            while struct.unpack_from("<q",data,off)[0]!=0:off+=16
            struct.pack_into("<qQ",data,off,0x6ffffffb,0x08000000)
            struct.pack_into("<qQ",data,off+16,0,0)
            for dep_off in (120+32,120+40):
                n=struct.unpack_from("<Q",data,dep_off)[0];struct.pack_into("<Q",data,dep_off,n+16)
            b.write_bytes(data)
            report=audit(source,[])
            self.assertEqual(report["source"]["elf_type"],"ET_DYN")
            for dep in report["dependencies"]:
                self.assertIn("error",dep["candidates"][0])
            self.assertTrue(inspect(b)["df_1_pie"])

    def test_candidate_work_bound_and_symlink_loop(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"p.so"
            fixture(source,needed=("a","b"));fixture(root/"a",needed=());fixture(root/"b",needed=())
            with patch("elf_audit.MAX_CANDIDATES",1),self.assertRaisesRegex(ValueError,"candidate"):
                audit(source,[])
            (root/"a").unlink();(root/"a").symlink_to("a")
            with self.assertRaises((ValueError,OSError,RuntimeError)):
                audit(source,[])

    def test_expanded_origin_bound_before_substitution(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"p.so";fixture(file,runpath="$ORIGIN/$ORIGIN")
            with patch("elf_audit.MAX_STRING_LENGTH",25),self.assertRaisesRegex(ValueError,"expanded"):
                audit(file,[])
