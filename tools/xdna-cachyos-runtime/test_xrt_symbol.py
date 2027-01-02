"""Neutral ELF shared libraries only, never load or invoke their code."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import xrt_symbol as x


def pin(p):return hashlib.sha256(p.read_bytes()).hexdigest()


class TestXrtSymbol(unittest.TestCase):
    def test_exact_name_and_versions(self):
        def row(bind=b"GLOBAL",vis=b"DEFAULT",ndx=b"UND",mark=None,version=None):
            return (b"FUNC",bind,vis,ndx,mark,version)
        req=row()
        for candidate in (row(ndx=b"1"),row(ndx=b"1",mark=b"@@",version=b"XRT_2")):
            self.assertEqual(x.assess([req],[candidate]),"known_symbol_candidate_present")
        for candidate in (row(ndx=b"1",mark=b"@",version=b"XRT_2"),row(ndx=b"1",vis=b"HIDDEN"),
                          row(ndx=b"1",bind=b"LOCAL"),row()):
            self.assertEqual(x.assess([req],[candidate]),"known_symbol_candidate_missing")
        versioned=row(mark=b"@",version=b"XRT_1")
        self.assertEqual(x.assess([versioned],[row(ndx=b"1",mark=b"@",version=b"XRT_1")]),"known_symbol_candidate_present")
        self.assertEqual(x.assess([versioned],[row(ndx=b"1",mark=b"@@",version=b"XRT_2")]),"known_symbol_candidate_missing")
        self.assertEqual(x.assess([],[]),"known_reference_absent")
        with self.assertRaises(ValueError):x.assess([row(bind=b"WEAK")],[])

    def test_complete_table_and_no_prefix_match(self):
        header=b"\nSymbol table for image contains 2 entries:\n Num: Value Size Type Bind Vis Ndx Name\n"
        zero=b"0: 000000 0 NOTYPE LOCAL DEFAULT UND\n"
        one=b"1: 000000 0 FUNC GLOBAL DEFAULT UND "+x.SYMBOL+b"@XRT_2 (4)\n"
        self.assertEqual(x.symbol_rows(header+zero+one),[(b"FUNC",b"GLOBAL",b"DEFAULT",b"UND",b"@",b"XRT_2")])
        self.assertEqual(x.symbol_rows(header+zero+one.replace(x.SYMBOL,x.SYMBOL+b"_different")),[])
        for malformed in (header,header+zero,header+zero+one+one,header+zero+one.replace(b"1:",b"2:")):
            with self.assertRaises(ValueError):x.symbol_rows(malformed)

    def test_explicit_readelf_output_policy(self):
        def run(code,**opts):
            return x.sdk.run_bounded([sys.executable,"-I","-B","-c",code],
                                    {"LANG":"C","LC_ALL":"C"},2,**opts)
        self.assertEqual(len(run("print('x'*70000)",max_output=100000,reject_stderr=True)),70001)
        with self.assertRaises(ValueError):run("print('x'*70000)")
        with self.assertRaises(ValueError):run("print('x'*100)",max_output=20)
        with self.assertRaises(ValueError):run("import sys;print('warning',file=sys.stderr)",reject_stderr=True)
        with self.assertRaises(ValueError):run("pass",max_output=(16<<20)+1)

    @unittest.skipUnless(shutil.which("cc") and shutil.which("readelf"),"neutral C/ELF toolchain unavailable")
    def test_actual_linked_neutral_old_new_missing_symbol(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/"old";new=root/"new";old.mkdir();new.mkdir()
            soname="libxrt_coreutil.so.2"
            source=root/"core.c";source.write_text("int sample(void){return 1;}\nint "+x.SYMBOL.decode()+"(void){return 2;}\n")
            subprocess.run(["cc","-shared","-fPIC","-Wl,-soname,"+soname,str(source),"-o",str(old/soname)],check=True)
            source.write_text("int sample(void){return 1;}\nint _ZNK3xrt3elf18get_partition_sizeEv(void){return 2;}\n")
            subprocess.run(["cc","-shared","-fPIC","-Wl,-soname,"+soname,str(source),"-o",str(new/soname)],check=True)
            shim=root/"libxrt_driver_xdna.so.2";source.write_text("extern int "+x.SYMBOL.decode()+"(void); int use(void){return "+x.SYMBOL.decode()+"();}\n")
            subprocess.run(["cc","-shared","-fPIC",str(source),"-L"+str(old),"-l:"+soname,"-o",str(shim)],check=True)
            tool=Path(shutil.which("readelf")).resolve()
            def check(src,dst):return x.check(str(tool),pin(tool),str(src),pin(src),str(dst),pin(dst))
            good=check(shim,old/soname);bad=check(shim,new/soname)
            self.assertEqual(good["status"],"known_symbol_candidate_present")
            self.assertEqual(bad["status"],"known_symbol_candidate_missing")
            for report in (good,bad):
                for field in ("loader_resolution_verified","full_abi_verified","runtime_loaded","device_verified","hardware_verified"):
                    self.assertIs(report[field],False)
            source.write_text("extern int sample(void); int use(void){return sample();}\n")
            subprocess.run(["cc","-shared","-fPIC",str(source),"-L"+str(new),"-l:"+soname,"-o",str(shim)],check=True)
            self.assertEqual(check(shim,new/soname)["status"],"known_reference_absent")
            with patch.object(x.sdk,"run_bounded") as run:
                with self.assertRaises(ValueError):x.check(str(tool),pin(tool),str(shim),"a"*64,str(new/soname),pin(new/soname))
                run.assert_not_called()


if __name__=="__main__":unittest.main()
