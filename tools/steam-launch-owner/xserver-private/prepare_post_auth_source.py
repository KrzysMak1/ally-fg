"""Prepare only the exact pinned private post-stock-auth diagnostic source."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent
PREIMAGES={
 'os/connection.c':'5672fabc575a9c5091cd0fb34bf45848a3059499d326194adc257ff871ea358f',
 'os/osdep.h':'afcca2594bfcb193cc3654397862227c48452dcefdb40268bbcad68ecc387fbc',
 'include/os.h':'1df4c49200b7fe2cbd4f1369094c450b16206c869503f14ff764f492a9a9ba2a',
 'dix/dispatch.c':'23e4d2de1bb7dbbf8217bafffce6ef2ea8192faa63978382b433a6196d5c3740',
 'dix/main.c':'264b95cd2fdc590b21b25c836f46c94aaf1b4db10a793fa02a67d5c2fbcd6261',
 'hw/xwayland/xwayland.c':'39957b7d09ac850c80c42d14f38cba983bb9b7c1ab9e876d6f5bfaa22d0099d5',
 'os/meson.build':'78ac2060a3c3987113d3f36bb8108d03daf13bfa0f062be874e69a3965c0fec9',
 'meson.build':'e4588aefe67f77aea22a96bc184861f1d241708bac5d1eacb457d57e0ddfd6c7',
 'meson_options.txt':'181ef251ca338ede965cfe396d8121a0b9fc2d5b53144af91b0e5e4ba355c8e9',
}
MACRO=b'ALLY_XSERVER_POST_AUTH_OBSERVATION_ONLY'
COPIES={'ally_private_accept.h':'826698dd82301a6b5fe3497eeb8e757a8a754bcfe1521595fe27d8ed8cea5ecc', 'accepted_observation.h':'a8f84759cf7a950a5b1b4fd7d01a43985cad7c0b91c3f1c13108d43908910e6e'}


def read(path):
    with path.open('rb') as f:data=f.read(262145)
    if len(data)>262144:raise ValueError('bounded source file exceeded')
    return data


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


def apply(source):
    pristine={}
    for name,digest in PREIMAGES.items():
        data=read(source/name)
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('exact pristine source mismatch')
        pristine[name]=data
    for name,digest in COPIES.items():
        if (source/'os'/name).exists() or hashlib.sha256(read(HERE/name)).hexdigest()!=digest:
            raise ValueError('reviewed helper identity mismatch')
    for patch in ('xserver-post-auth-observation.patch','xserver-post-auth-startup.patch'):
        subprocess.run(['git','apply','--check',str(HERE/patch)],cwd=source,check=True,timeout=10)
        subprocess.run(['git','apply',str(HERE/patch)],cwd=source,check=True,timeout=10)
    for name,old in pristine.items():
        if name.endswith(('.c','.h')) and strip_macro_off(read(source/name))!=old:
            raise ValueError('macro-off stock source changed')
    for name in COPIES:
        with (source/'os'/name).open('xb') as f:f.write(read(HERE/name))
    main=(source/'dix/main.c').read_text();osrc=(source/'os/connection.c').read_text();dix=(source/'dix/dispatch.c').read_text()
    if not (main.index('ally_post_auth_validate_arguments(argc, argv);')<main.index('ProcessCommandLine(argc, argv);')<
            main.index('ally_post_auth_validate_parsed();')<main.index('CreateWellKnownSockets();')):
        raise ValueError('post-auth startup ordering changed')
    reopen=osrc[osrc.index('ListenOnOpenFD(int fd, int noxauth)'):]
    if not (reopen.index('_XSERVTransReopenCOTSServer(5, fd, port)')<reopen.index('ally_post_auth_bootstrap(fd)')<
            reopen.index('SetNotifyFd(fd, EstablishNewConnections')):
        raise ValueError('post-auth listener bootstrap ordering changed')
    dispatch=dix[dix.index('Dispatch(void)'):dix.index('SendConnSetup(ClientPtr')]
    if not (dispatch.index('(*client->requestVector[client->majorOp]) (client);')<dispatch.index('currentClient = NULL;')<
            dispatch.index('ally_post_auth_drain();')):raise ValueError('post-auth drain must be outside request handler')
    print('PASS: exact stock source preimages, macro-OFF equality, guarded startup and post-handler drain')


def test_guard(source):
    text=(source/'hw/xwayland/xwayland.c').read_text();begin=text.index('static Bool ally_post_auth_option = FALSE;');end=text.index('\n#endif',begin)
    harness=r'''
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <string.h>
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
typedef bool Bool;
#define FALSE false
#define TRUE true
static jmp_buf failure;
static void FatalError(const char *s){(void)s;longjmp(failure,1);}
static Bool NoListenAll;
static int listen_fd_count,listen_fds[1],wm_fd=-1,init_fd=-1;
'''+text[begin:end]+r'''
static void args_test(int n,char **v,bool expected){if(setjmp(failure)==0){ally_post_auth_validate_arguments(n,v);assert(expected);}else assert(!expected);}
static void parsed_test(bool expected){if(setjmp(failure)==0){ally_post_auth_validate_parsed();assert(expected);}else assert(!expected);}
int main(void){
 char *a[]={"diag",":42","-listenfd","201","-displayfd","204","-auth","/proc/self/fd/203","-nolisten","tcp","-noreset","-shm","-geometry","640x480","-ally-post-auth-observation-only"};
 int n=(int)ARRAY_SIZE(a);args_test(n,a,true);args_test(n-1,a,false);args_test(n+1,a,false);
 for(int i=1;i<n;++i){char *old=a[i];a[i]="wrong";args_test(n,a,false);a[i]=old;}
 char *version[]={"diag","-version"};args_test(2,version,true);
 ally_post_auth_option=TRUE;NoListenAll=TRUE;listen_fd_count=1;listen_fds[0]=201;parsed_test(true);
 wm_fd=3;parsed_test(false);wm_fd=-1;init_fd=3;parsed_test(false);init_fd=-1;NoListenAll=FALSE;parsed_test(false);NoListenAll=TRUE;
 listen_fds[0]=202;parsed_test(false);listen_fds[0]=201;listen_fd_count=2;parsed_test(false);listen_fd_count=1;
 ally_post_auth_option=FALSE;parsed_test(false);return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='ally-postauth-guard-') as tmp:
        path=Path(tmp)/'guard.c';binary=Path(tmp)/'guard';path.write_text(harness)
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic',str(path),'-o',str(binary)],check=True,timeout=15)
        subprocess.run([str(binary)],check=True,timeout=5)
    print('PASS: exact extracted post-auth raw/parsed startup guards')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source',type=Path,required=True);args=parser.parse_args()
    apply(args.source.resolve());test_guard(args.source.resolve())
