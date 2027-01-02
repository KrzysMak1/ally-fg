"""Exact pinned stock source overlay, no real server build or display."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
ARCHIVE_SHA='3ae08c201dd7fcdb6bb4f34a9dda502431b3b4159fa5f7ddc5dd78af43445850'
SOURCES={
 'os/connection.c':'5672fabc575a9c5091cd0fb34bf45848a3059499d326194adc257ff871ea358f',
 'os/osdep.h':'afcca2594bfcb193cc3654397862227c48452dcefdb40268bbcad68ecc387fbc',
 'include/os.h':'1df4c49200b7fe2cbd4f1369094c450b16206c869503f14ff764f492a9a9ba2a',
 'dix/dispatch.c':'23e4d2de1bb7dbbf8217bafffce6ef2ea8192faa63978382b433a6196d5c3740',
}
MACRO=b'ALLY_XSERVER_POST_AUTH_OBSERVATION_ONLY'

def strip_macro_off(raw):
    out=[];inside=0;emit=False
    for line in raw.splitlines(keepends=True):
        if not inside and line.strip()==b'#ifdef '+MACRO:inside=1;emit=False;continue
        if inside:
            if re.match(rb'^\s*#\s*if(?:def|ndef)?\b',line):inside+=1
            elif re.match(rb'^\s*#\s*endif\b',line):
                inside-=1
                if inside==0:continue
            elif inside==1 and line.strip()==b'#else':emit=True;continue
            if emit:out.append(line)
        else:out.append(line)
    if inside:raise ValueError('unfinished optional preprocessor guard')
    return b''.join(out)

class PostAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive=Path(os.environ['XWAYLAND_ARCHIVE']);assert hashlib.sha256(archive.read_bytes()).hexdigest()==ARCHIVE_SHA
        temp=tempfile.TemporaryDirectory(prefix='ally-postauth-source-');cls.addClassCleanup(temp.cleanup)
        cls.root=Path(temp.name);cls.orig={}
        with tarfile.open(archive,'r:xz') as tar:
            for path,sha in SOURCES.items():
                data=tar.extractfile('xwayland-26.1.0/'+path).read();assert hashlib.sha256(data).hexdigest()==sha
                cls.orig[path]=data;dest=cls.root/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
        cmd=['git','-C',str(cls.root),'apply'];patch=HERE/'xserver-post-auth-observation.patch'
        subprocess.run(cmd+['--check',str(patch)],check=True,timeout=10);subprocess.run(cmd+[str(patch)],check=True,timeout=10)
        shutil.copyfile(HERE/'ally_private_accept.h',cls.root/'os/ally_private_accept.h')
        cls.binary=cls.root/'test';subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic',
          '-I'+str(cls.root/'include'),'-I'+str(cls.root/'os'),str(HERE/'test_post_auth_policy.c'),'-o',str(cls.binary)],check=True,timeout=15)

    def test_exact_macro_off_and_stock_auth_body(self):
        for path,old in self.orig.items():self.assertEqual(strip_macro_off((self.root/path).read_bytes()),old)
        old=self.orig['os/connection.c'];new=(self.root/'os/connection.c').read_bytes()
        begin=b'ClientAuthorized(ClientPtr client,';end=b'\nstatic void\nClientReady('
        self.assertEqual(old[old.index(begin):old.index(end,old.index(begin))],new[new.index(begin):new.index(end,new.index(begin))])

    def test_actual_hook_order_and_ordinary_other_client_exclusion(self):
        osrc=(self.root/'os/connection.c').read_text();dix=(self.root/'dix/dispatch.c').read_text()
        self.assertLess(osrc.index('newconn = _XSERVTransGetConnectionNumber(new_trans_conn);'),osrc.index('ally_post_auth_capture(curconn, newconn, &ally_stamp);'))
        self.assertLess(osrc.index('ally_post_auth_capture(curconn, newconn, &ally_stamp);'),osrc.index('AllocNewConnection(new_trans_conn, newconn, connect_time, &ally_stamp)'))
        self.assertIn('AllocNewConnection(ciptr, fd, connect_time, NULL)',osrc)
        self.assertIn('oc->auth_id != (XID)0 && oc->auth_id != (XID)~0L',osrc)
        self.assertIn('!(oc->trans_conn->flags & TRANS_NOXAUTH)',osrc)
        self.assertIn('clients[client->index] == client',osrc)
        self.assertIn('CLIENT_ID(client->clientAsMask) == client->index',osrc)
        setup=dix[dix.index('SendConnSetup(ClientPtr'):dix.index('ProcEstablishConnection(ClientPtr')]
        self.assertLess(setup.index('return client->noClientException = -1;'),setup.index('ally_post_auth_client_setup(client);'))
        self.assertLess(setup.index('client->clientState = ClientStateRunning;'),setup.index('ally_post_auth_client_setup(client);'))
        self.assertLess(setup.index('ally_post_auth_client_setup(client);'),setup.index('CallCallbacks((&ClientStateCallback)'))
        self.assertIn('ally_post_auth_close_stamp(&oc->ally_post_auth_stamp);',osrc)

    def test_actual_neutral_metadata_only(self):
        subprocess.run([str(self.binary),'neutral'],check=True,timeout=5)

    def test_actual_pathname_metadata_mailbox(self):
        result=subprocess.run([str(self.binary),'pathname'],timeout=5)
        if result.returncode==77 and os.environ.get('ALLYFG_REQUIRE_PATHNAME_TESTS')!='1':self.skipTest('pathname socket unavailable in restricted environment')
        self.assertEqual(result.returncode,0)

if __name__=='__main__':unittest.main()
