"""Exact separate post-auth startup source; no local Xserver build/runtime."""
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import prepare_post_auth_source as prep

ARCHIVE_SHA='3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850'
class Startup(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    archive=Path(os.environ['XWAYLAND_ARCHIVE']);assert hashlib.sha256(archive.read_bytes()).hexdigest()==ARCHIVE_SHA
    tmp=tempfile.TemporaryDirectory(prefix='ally-postauth-startup-');cls.addClassCleanup(tmp.cleanup);cls.root=Path(tmp.name)
    with tarfile.open(archive) as tar:
        for name in prep.PREIMAGES:
            path=cls.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(tar.extractfile('xwayland-26.1.0/'+name).read())
    prep.apply(cls.root);prep.test_guard(cls.root)
    cls.binary=cls.root/'neutral';flags=['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic','-I'+str(cls.root/'os'),'-I'+str(cls.root/'include')]
    subprocess.run(flags+['-c',str(cls.root/'os/post_auth_bootstrap.c'),'-o',str(cls.root/'bootstrap.o')],check=True,timeout=15)
    subprocess.run(flags+[str(prep.HERE/'test_post_auth_bootstrap.c'),'-o',str(cls.binary)],check=True,timeout=15)
 def test_exact_scope_and_drain_wire(self):
    source=(self.root/'os/post_auth_bootstrap.c').read_text();dix=(self.root/'dix/dispatch.c').read_text();meson=(self.root/'meson_options.txt').read_text()
    self.assertIn("option('ally_post_auth_observation', type: 'boolean', value: false",meson)
    self.assertNotIn('sendmsg(',source.replace('not sendmsg();',''))
    self.assertIn('send(AXP_CONTROL,wire,sizeof(wire),MSG_DONTWAIT|MSG_NOSIGNAL)',source)
    self.assertNotIn('axo_offer(',source)
    self.assertEqual(dix.count('ally_post_auth_drain();'),1)
    setup=dix[dix.index('SendConnSetup(ClientPtr'):dix.index('ProcEstablishConnection(ClientPtr')]
    self.assertNotIn('ally_post_auth_drain',setup)
 def test_actual_neutral_metadata_wire_full_queue(self):
    subprocess.run([str(self.binary),'neutral'],check=True,timeout=5)
 def test_actual_pathname_direct_child_bootstrap(self):
    result=subprocess.run([str(self.binary),'pathname'],timeout=5)
    if result.returncode==77 and os.environ.get('ALLYFG_REQUIRE_PATHNAME_TESTS')!='1':self.skipTest('pathname fixture unavailable in restricted environment')
    self.assertEqual(result.returncode,0)

if __name__=='__main__':unittest.main()
