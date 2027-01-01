"""Neutral GNU version-name ABI tests; never execute the shared objects."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from elf_audit import inspect
from elf_versions import audit_versions


class VersionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("cc"):
            raise unittest.SkipTest("local C compiler required")
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name).resolve()
        source=cls.root/"provider.c";source.write_text("int neutral(void){return 1;}\n")
        for dirname,ver in (("current","NEUTRAL_2"),("old","NEUTRAL_1")):
            folder=cls.root/dirname;folder.mkdir()
            script=folder/"version.map";script.write_text(f"{ver} {{ global: neutral; local: *; }};\n")
            subprocess.run(["cc","-fPIC","-shared","-nostdlib",str(source),
                            "-Wl,-soname,libneutral.so.1",f"-Wl,--version-script={script}",
                            "-o",str(folder/"libneutral.so.1")],check=True)
        consumer=cls.root/"consumer.c";consumer.write_text("extern int neutral(void); int use(void){return neutral();}\n")
        cls.consumer=cls.root/"consumer.so"
        subprocess.run(["cc","-fPIC","-shared","-nostdlib",str(consumer),
                        str(cls.root/"current/libneutral.so.1"),"-o",str(cls.consumer)],check=True)
    def candidate(self,name):
        return {"libneutral.so.1":self.root/name/"libneutral.so.1"}
    def test_exact_available_and_missing(self):
        required=inspect(self.consumer,versions=True)["version_needed"]
        self.assertEqual(required,{"libneutral.so.1":["NEUTRAL_2"]})
        good=audit_versions(self.consumer,self.candidate("current"))
        self.assertEqual(good["status"],"version_names_present")
        self.assertFalse(good["loader_resolution_verified"])
        self.assertFalse(good["npu_inference_verified"])
        bad=audit_versions(self.consumer,self.candidate("old"))
        self.assertEqual(bad["status"],"hold")
        self.assertEqual(bad["dependencies"]["libneutral.so.1"]["missing"],["NEUTRAL_2"])
    def test_missing_extra_or_symlink(self):
        with self.assertRaises(ValueError):audit_versions(self.consumer,{})
        with self.assertRaises(ValueError):audit_versions(self.consumer,{"fake.so":self.candidate("current")["libneutral.so.1"]})
        alias=self.root/"alias";alias.symlink_to(self.candidate("current")["libneutral.so.1"])
        with self.assertRaises(ValueError):audit_versions(self.consumer,{"libneutral.so.1":alias})
    def test_bad_version_chain_and_hash(self):
        blob=bytearray(self.consumer.read_bytes())
        phoff=struct.unpack_from("<Q",blob,32)[0]
        phnum=struct.unpack_from("<H",blob,56)[0]
        segments=[struct.unpack_from("<IIQQQQQQ",blob,phoff+56*i) for i in range(phnum)]
        dynamic=next(seg for seg in segments if seg[0]==2)
        tags={struct.unpack_from("<qQ",blob,o)[0]:o
              for o in range(dynamic[2],dynamic[2]+dynamic[5],16)}
        verneed_addr=struct.unpack_from("<Q",blob,tags[0x6ffffffe]+8)[0]
        seg=next(s for s in segments if s[0]==1 and s[3]<=verneed_addr<s[3]+s[5])
        need=seg[2]+verneed_addr-seg[3]
        aux=need+struct.unpack_from("<I",blob,need+8)[0]
        for offset,fmt,value in ((tags[0x6fffffff]+8,"<Q",4097),
                                 (need+8,"<I",1),
                                 (need+12,"<I",16),
                                 (aux,"<I",0),
                                 (aux+12,"<I",16)):
            bad=bytearray(blob)
            struct.pack_into(fmt,bad,offset,value)
            corrupt=self.root/"corrupt.so";corrupt.write_bytes(bad)
            with self.assertRaises(ValueError):inspect(corrupt,versions=True)

if __name__=="__main__":unittest.main()
