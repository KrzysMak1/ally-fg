"""Exact Xtrans1.6.0 function-only neutral Linux reopen regression."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

SHA = "bc444f17ac712460c2bdabaae1aab4b5ee48ac5e2d29b72716af7e4d76b9fa6a"

# Minimal test-only declarations matching fields used by the exact upstream
# function. No full Xtrans server, bind, X11 client, auth or actual DISPLAY.
PREFIX = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <ctype.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef SOCK_MAXADDRLEN
#error "Expected exact Linux SocketReopen short-port branch"
#endif
#define TRANS(name) name
#define _X_UNUSED __attribute__((unused))
#define TRANS_LOCAL (1<<1)
#define TRANS_NOUNLINK (1<<4)
#define TRANS_NOXAUTH (1<<6)
struct _XtransConnInfo {
    int flags, fd;
    char *port;
    int family;
    char *addr;
    int addrlen;
    char *peeraddr;
    int peeraddrlen;
};
typedef struct _XtransConnInfo *XtransConnInfo;
static void prmsg(int level,const char *format,...){(void)level;(void)format;}
'''
SUFFIX = r'''
int main(void){
    int sockets[2];
    assert(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,sockets)==0);
    struct stat before, after;
    assert(fstat(sockets[0],&before)==0);
    int flags=fcntl(sockets[0],F_GETFD);
    /* Actual former fixture path shape; no pathname socket opened. */
    assert(SocketReopen(0,SOCK_STREAM,sockets[0],"/tmp/ally-xwl-12345678/x-only")==NULL);
    /* Actual stock ListenOnOpenFD short fallback when DISPLAY is absent. */
    XtransConnInfo info=SocketReopen(0,SOCK_STREAM,sockets[0],":42");
    assert(info && info->fd==sockets[0] && info->family==AF_UNIX);
    assert(info->flags==(TRANS_LOCAL|TRANS_NOUNLINK) && !(info->flags&TRANS_NOXAUTH));
    assert(strcmp(info->port,"42")==0);
    assert(fstat(sockets[0],&after)==0);
    assert(before.st_dev==after.st_dev && before.st_ino==after.st_ino);
    assert(fcntl(sockets[0],F_GETFD)==flags);
    free(info->peeraddr);free(info->addr);free(info);
    assert(close(sockets[0])==0 && close(sockets[1])==0);
    return 0;
}
'''


def verify(source):
    with open(source, "rb") as f:
        data = f.read(256 * 1024 + 1)
    if len(data) > 256 * 1024 or hashlib.sha256(data).hexdigest() != SHA:
        raise SystemExit("HOLD: exact installed Xtrans 1.6.0 source mismatch")
    text = data.decode("utf-8")
    # The pinned digest binds the whole source before compiling these exact
    # bodies. Only minimal declarations above are test-adapted.
    def function(start):
        if text.count(start) != 1:
            raise SystemExit("HOLD: exact Xtrans function not found")
        begin = text.index(start)
        end = text.index("\n}\n", begin) + 3
        return text[begin:end]

    numeric = function("static int\nis_numeric (const char *str)")
    reopen = function("static XtransConnInfo\nTRANS(SocketReopen) (")
    with tempfile.TemporaryDirectory(prefix="ally-xtrans-neutral-") as work:
        source_path = Path(work) / "probe.c"
        binary = Path(work) / "probe"
        source_path.write_text(PREFIX + numeric + reopen + SUFFIX)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        str(source_path), "-o", str(binary)], check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=5)
    print("PASS: exact Xtrans long port refused; short :42 retains original socket and auth flags")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    verify(parser.parse_args().source)
