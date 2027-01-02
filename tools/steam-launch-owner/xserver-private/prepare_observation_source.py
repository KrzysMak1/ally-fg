"""Apply the exact pinned Xwayland diagnostic-only startup/source overlays."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

PREIMAGES = {
    "dix/main.c": "264b95cd2fdc590b21b25c836f46c94aaf1b4db10a793fa02a67d5c2fbcd6261",
    "hw/xwayland/xwayland.c": "39957b7d09ac850c80c42d14f38cba983bb9b7c1ab9e876d6f5bfaa22d0099d5",
    "os/connection.c": "5672fabc575a9c5091cd0fb34bf45848a3059499d326194adc257ff871ea358f",
    "os/meson.build": "78ac2060a3c3987113d3f36bb8108d03daf13bfa0f062be874e69a3965c0fec9",
    "meson.build": "e4588aefe67f77aea22a96bc184861f1d241708bac5d1eacb457d57e0ddfd6c7",
    "meson_options.txt": "181ef251ca338ede965cfe396d8121a0b9fc2d5b53144af91b0e5e4ba355c8e9",
}
HERE = Path(__file__).resolve().parent
MACRO = "#ifdef ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY"
COPIES = ("ally_private_accept.h", "accepted_observation.h", "observation_provider.h",
          "observation_provider.c", "observation_bootstrap.h", "observation_bootstrap.c")


def read(path):
    with path.open("rb") as stream:
        data = stream.read(262145)
    if len(data) > 262144:
        raise ValueError("bounded source file exceeded")
    return data


def strip_diagnostic(data):
    """Only our nonnested explicit guard, preserve #else stock side."""
    result = []
    state = "stock"
    for line in data.splitlines(keepends=True):
        token = line.strip()
        if token == MACRO.encode():
            if state != "stock":
                raise ValueError("nested diagnostic guard")
            state = "diagnostic"
        elif state != "stock" and token == b"#else":
            if state != "diagnostic":
                raise ValueError("duplicate diagnostic else")
            state = "fallback"
        elif state != "stock" and token == b"#endif":
            state = "stock"
        elif state != "stock" and token.startswith(b"#if"):
            raise ValueError("unexpected nested diagnostic directive")
        elif state != "diagnostic":
            result.append(line)
    if state != "stock":
        raise ValueError("unterminated diagnostic guard")
    return b"".join(result)


def apply(source):
    pristine = {}
    for name, digest in PREIMAGES.items():
        data = read(source / name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("exact stock Xwayland source mismatch")
        pristine[name] = data
    for name in COPIES:
        if (source / "os" / name).exists():
            raise ValueError("diagnostic source destination already occupied")
    for patch in ("xserver-private-accept.patch", "xserver-private-observation-startup.patch"):
        subprocess.run(["git", "apply", "--check", str(HERE / patch)],
                       cwd=source, check=True, timeout=10)
        subprocess.run(["git", "apply", str(HERE / patch)],
                       cwd=source, check=True, timeout=10)
    for name in ("dix/main.c", "hw/xwayland/xwayland.c", "os/connection.c"):
        if strip_diagnostic(read(source / name)) != pristine[name]:
            raise ValueError("macro-OFF stock source changed")
    for name in COPIES:
        with (source / "os" / name).open("xb") as target:
            target.write(read(HERE / name))
    # Exact ordering/guards independently check actual postimage.
    dix = (source / "dix/main.c").read_text()
    connection = (source / "os/connection.c").read_text()
    if not (dix.index("ally_private_observation_validate_arguments(argc, argv);") <
            dix.index("ProcessCommandLine(argc, argv);") <
            dix.index("ally_private_observation_validate_parsed();") <
            dix.index("CreateWellKnownSockets();")):
        raise ValueError("diagnostic startup ordering changed")
    reopen = connection[connection.index("ListenOnOpenFD(int fd, int noxauth)"):]
    if not (reopen.index("_XSERVTransReopenCOTSServer(5, fd, port)") <
            reopen.index("axb_child_init(fd)") <
            reopen.index("SetNotifyFd(fd, EstablishNewConnections")):
        raise ValueError("diagnostic reopen/bootstrap/registration ordering changed")
    print("PASS: exact stock source preimages and macro-OFF C equality; guarded startup/reopen/bootstrap")


def test_guard(source):
    text = (source / "hw/xwayland/xwayland.c").read_text()
    begin = text.index("static Bool ally_private_observation_option = FALSE;")
    end = text.index("\n#endif", begin)
    exact = text[begin:end]
    harness = r'''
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
''' + exact + r'''
static void check_args(int n,char **v,bool expected){
    if(setjmp(failure)==0){ally_private_observation_validate_arguments(n,v);assert(expected);}
    else assert(!expected);
}
static void check_parsed(bool expected){
    if(setjmp(failure)==0){ally_private_observation_validate_parsed();assert(expected);}
    else assert(!expected);
}
int main(void){
    char *args[]={"diag",":42","-listenfd","201","-displayfd","204","-auth",
        "/proc/self/fd/203","-nolisten","tcp","-noreset","-shm","-geometry","640x480",
        "-ally-private-observation-only"};
    int n=(int)ARRAY_SIZE(args);
    check_args(n,args,true);check_args(n-1,args,false);check_args(n+1,args,false);
    for(int i=1;i<n;++i){char *old=args[i];args[i]="wrong";check_args(n,args,false);args[i]=old;}
    char *version[]={"diag","-version"};check_args(2,version,true);
    ally_private_observation_option=TRUE;NoListenAll=TRUE;listen_fd_count=1;listen_fds[0]=201;
    check_parsed(true);
    NoListenAll=FALSE;check_parsed(false);NoListenAll=TRUE;
    wm_fd=3;check_parsed(false);wm_fd=-1;init_fd=3;check_parsed(false);init_fd=-1;
    listen_fds[0]=202;check_parsed(false);listen_fds[0]=201;
    listen_fd_count=2;check_parsed(false);listen_fd_count=1;
    ally_private_observation_option=FALSE;check_parsed(false);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="ally-xwl-guard-") as work:
        path = Path(work) / "guard.c"
        binary = Path(work) / "guard"
        path.write_text(harness)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        str(path), "-o", str(binary)], check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=5)
    print("PASS: exact extracted raw and parsed diagnostic startup guards")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    apply(args.source.resolve())
    test_guard(args.source.resolve())
