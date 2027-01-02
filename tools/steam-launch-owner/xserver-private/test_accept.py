"""Exact Xwayland source boundary, actual neutral pidfd/FD tests only."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
PINS={
    "os/connection.c":"5672fabc575a9c5091cd0fb34bf45848a3059499d326194adc257ff871ea358f",
    "hw/xwayland/xwayland.c":"39957b7d09ac850c80c42d14f38cba983bb9b7c1ab9e876d6f5bfaa22d0099d5",
    "os/access.c":"50efe89604e5a235cd565dd317109664029a8a941089f1e16852cda72cb53e6e",
    "os/auth.c":"990488c386bb8d64b92b4e984bb580cf747b0885aeae9c85ea3fd66246b5cfd8",
}


class Accepted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=Path(os.environ["XWAYLAND_SOURCE_DIR"])
        for name,digest in PINS.items():
            if hashlib.sha256((source/name).read_bytes()).hexdigest()!=digest:
                raise RuntimeError("exact Xwayland source mismatch: "+name)
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root=Path(temp.name);(root/"os").mkdir()
        old=(source/"os/connection.c").read_text()
        shutil.copyfile(source/"os/connection.c",root/"os/connection.c")
        subprocess.run(["git","apply","--check",HERE/"xserver-private-accept.patch"],cwd=root,check=True)
        subprocess.run(["git","apply",HERE/"xserver-private-accept.patch"],cwd=root,check=True)
        new=(root/"os/connection.c").read_text()
        guard=r"#ifdef ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY\n(.*?)#endif\n"
        assert re.sub(guard,"",new,flags=re.S)==old
        blocks=re.findall(guard,new,re.S);assert len(blocks)==2
        hook=blocks[1]
        assert new.index("_XSERVTransAccept(trans_conn")<new.index(hook)<new.index("_XSERVTransSetOption(new_trans_conn")
        assert "_XSERVTransClose(new_trans_conn)" in hook and "AllocNewConnection(" not in hook
        xwl=(source/"hw/xwayland/xwayland.c").read_text()
        assert "NoListenAll = TRUE;" in xwl and "ListenOnOpenFD(listen_fds[i], FALSE)" in xwl
        assert "AddClientOnOpenFD(wm_fd)" in xwl and "LocalAccessScopeUser();" in xwl
        assert "ciptr->flags |= TRANS_NOXAUTH;" in old and "InvalidHost(" in old
        (root/"hook.inc").write_text(hook)
        cls.bin=root/"fixture";cls.missing=root/"missing"
        for binary,flags in ((cls.bin,[]),(cls.missing,["-DALLY_TEST_MISSING_PIDFD"])):
            subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror","-pedantic",
                            "-I",root,"-I",HERE,*flags,HERE/"fixture.c","-o",binary],check=True)
    def run_case(self,mode,missing=False):
        result=subprocess.run([self.missing if missing else self.bin,mode],capture_output=True,timeout=5)
        if result.returncode==77 and mode!="peer" and os.getenv("ALLYFG_REQUIRE_PATHNAME_TESTS")!="1":
            self.skipTest("actual pathname AF_UNIX creation denied; peer-only evidence")
        self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))
    def test_kernel_peer_pidfd_and_inherited_holder(self):self.run_case("peer")
    def test_unavailable_kernel_option_fails_closed(self):self.run_case("peer",True)
    def test_nonpath_hook_closes_only_new_transport(self):self.run_case("nonpath")
    def test_uncertain_alias_is_not_closed(self):self.run_case("alias")
    def test_actual_accepted_transport_refused_even_observed(self):self.run_case("0")
    def test_actual_accepted_fd_replacement_quarantine(self):self.run_case("1")
    def test_actual_peer_fd_replacement_quarantine(self):self.run_case("2")


if __name__=="__main__":
    unittest.main()
