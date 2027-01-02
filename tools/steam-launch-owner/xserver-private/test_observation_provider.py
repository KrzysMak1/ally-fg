"""Pinned actual refusal hook plus neutral provider; no Xserver launch."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from test_accept import PINS

HERE=Path(__file__).resolve().parent


class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=Path(os.environ['XWAYLAND_SOURCE_DIR'])
        for name,digest in PINS.items():
            if hashlib.sha256((source/name).read_bytes()).hexdigest()!=digest:
                raise ValueError('exact Xwayland source mismatch')
        temp=tempfile.TemporaryDirectory();cls.addClassCleanup(temp.cleanup)
        root=Path(temp.name);(root/'os').mkdir()
        original=(source/'os/connection.c').read_bytes()
        (root/'os/connection.c').write_bytes(original)
        subprocess.run(['git','apply','--check',HERE/'xserver-private-accept.patch'],cwd=root,check=True)
        subprocess.run(['git','apply',HERE/'xserver-private-accept.patch'],cwd=root,check=True)
        patched=(root/'os/connection.c').read_bytes()
        guard=rb'#ifdef ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY\n(.*?)#endif\n'
        if re.sub(guard,b'',patched,flags=re.S)!=original:raise ValueError('stock source changed')
        blocks=re.findall(guard,patched,re.S);assert len(blocks)==2
        hook=blocks[1]
        if b'AllocNewConnection(' in hook or b'_XSERVTransClose(new_trans_conn)' not in hook:
            raise ValueError('hook must always refuse')
        (root/'hook.inc').write_bytes(hook)
        common=['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic','-pthread','-I',HERE,'-I',root]
        # Compile production provider source separately without test interposition.
        subprocess.run([*common,'-c',HERE/'observation_provider.c','-o',root/'provider.o'],check=True)
        cls.binary=root/'provider-fixture'
        subprocess.run([*common,HERE/'test_observation_provider.c','-o',cls.binary],check=True)

    def run_case(self,mode,strict=False):
        result=subprocess.run([self.binary,'strict' if strict else 'neutral',mode],timeout=5,capture_output=True)
        if strict and result.returncode==77 and os.getenv('ALLYFG_REQUIRE_PATHNAME_TESTS')!='1':
            self.skipTest('actual pathname AF_UNIX creation denied; neutral shape fixture covered')
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))

    def test_exact_hook_observation_still_refuses(self):self.run_case('normal')
    def test_actual_path_refuses_even_observed(self):self.run_case('normal',True)
    def test_bad_listener_identity_one_shot(self):self.run_case('listener')
    def test_bad_creator_credentials_one_shot(self):self.run_case('creator')
    def test_bad_control_identity_one_shot(self):self.run_case('control')
    def test_wrong_sender_identity_one_shot(self):self.run_case('sender')
    def test_foreign_thread_and_fork_no_effect(self):self.run_case('foreign')
    def test_explicit_revoke_no_observation(self):self.run_case('revoke')
    def test_failed_send_terminal_no_retry(self):self.run_case('sendfail')
    def test_changed_listener_flags_refused_without_repair(self):self.run_case('flags')
    def test_changed_creator_pidfd_quarantined_without_foreign_close(self):self.run_case('creatorfd')
    def test_changed_creator_flags_closed_but_not_clean(self):self.run_case('creatorflags')


if __name__=='__main__':unittest.main()
