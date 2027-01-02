"""Exact pinned source/cached-state prerequisite; never installs a global."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

SOURCES = {
    ("gamescope", "src/wlserver.cpp"): "490115da94abab8aa7c1cf6849e1a8b60bd86db90d7f8dc15857eab49aacd944",
    ("gamescope", "src/steamcompmgr.cpp"): "932b0d2250f84c06940ac6c795fab4b270a6de421cababa0d4d7a38a7a865e03",
    ("wlroots", "include/wlr/types/wlr_compositor.h"): "02b89e40725849031cdde61186e7bd1fd81458498b26610a6d270e72813d1dbd",
    ("wlroots", "types/wlr_compositor.c"): "5bca185e78b6ec3137f563f00bbd2238dab4fa3ea1f8f22796a374354e23d668",
}


def check(condition):
    if not condition:
        raise ValueError("exact stock serial prerequisite changed")


def source(root, name, digest):
    with (root/name).open("rb") as stream:
        raw = stream.read(1024*1024+1)
    check(len(raw) <= 1024*1024 and hashlib.sha256(raw).hexdigest() == digest)
    return raw.decode("utf-8")


def verify(gamescope, wlroots):
    roots = {"gamescope": gamescope, "wlroots": wlroots}
    files = {name: source(roots[tree], name, sha) for (tree,name),sha in SOURCES.items()}
    server = files["src/wlserver.cpp"]
    xwm = files["src/steamcompmgr.cpp"]
    header = files["include/wlr/types/wlr_compositor.h"]
    compositor = files["types/wlr_compositor.c"]
    delayed = server[server.index("static void wlserver_new_surface("):server.index("static struct wl_listener new_surface_listener")]
    check("if (s->wl_id == id && s->main_surface == nullptr)" in delayed and
          "wl_resource_get_client" not in delayed and "get_client()" not in delayed)
    immediate = server[server.index("void gamescope_xwayland_server_t::set_wl_id("):server.index("void gamescope_xwayland_server_t::link_override(")]
    check("wl_client_get_object( xwayland_server->client, id )" in immediate)
    check('"WL_SURFACE_ID"' in xwm and '"WL_SURFACE_SERIAL"' not in xwm)
    check("cached" in header[header.index("struct wlr_surface_synced_impl"):])
    check("surface_state_move(cached, &surface->pending, surface);" in compositor)
    start = compositor.index("static void surface_commit_state(")
    commit = compositor[start:compositor.index("static void", start+10)]
    check(commit.index("surface_state_move(&surface->current, next, surface);") <
          commit.index("synced->impl->commit(synced);") <
          commit.index("wl_signal_emit_mutable(&surface->events.commit, surface);"))
    destroy = compositor[compositor.index("static void surface_handle_resource_destroy("):]
    check(destroy.index("wl_signal_emit_mutable(&surface->events.destroy, surface);") <
          destroy.index("assert(wl_list_empty(&surface->synced));"))
    begin = compositor.index("static void surface_synced_move_state(")
    end = compositor.index("\n}\n", begin)+3
    return compositor[begin:end]


def regression(move):
    # Minimal neutral declarations for the exact upstream move helper,
    # no actual wlr_surface, role, compositor global or Xserver.
    harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
struct wlr_surface_synced_impl {size_t state_size;void (*move_state)(void *,void *);};
struct wlr_surface_synced {const struct wlr_surface_synced_impl *impl;};
''' + move + r'''
static void consume(void *dst,void *src){
    *(uint64_t *)dst=*(uint64_t *)src;*(uint64_t *)src=0;
}
int main(void){
    const struct wlr_surface_synced_impl copy={sizeof(uint64_t),NULL};
    const struct wlr_surface_synced_impl take={sizeof(uint64_t),consume};
    struct wlr_surface_synced synced={&copy};
    const uint64_t serial=UINT64_C(0x100000007);
    uint64_t pending=serial,cached=0,later=0,current=0,committed=0;
    /* Actual upstream default memcpy does NOT consume the pending
     * serial; a subsequent commit would carry it a second time. */
    surface_synced_move_state(&synced,&cached,&pending);
    assert(cached==serial&&pending==serial);
    surface_synced_move_state(&synced,&later,&pending);
    assert(later==serial); /* concrete replay risk for naive state payload */
    /* Explicit consuming move binds the new serial to one cached state.
     * An already cached empty commit applies first without association. */
    synced.impl=&take;
    pending=0;uint64_t older=0;
    surface_synced_move_state(&synced,&older,&pending);
    pending=serial;surface_synced_move_state(&synced,&cached,&pending);
    assert(cached==serial&&pending==0);
    surface_synced_move_state(&synced,&later,&pending);
    assert(later==0);
    surface_synced_move_state(&synced,&current,&older);
    assert(current==0&&committed==0);
    surface_synced_move_state(&synced,&current,&cached);
    assert(current==serial&&cached==0);
    committed=current;
    surface_synced_move_state(&synced,&current,&later);
    assert(current==0&&committed==serial); /* association separately retained */
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="ally-xwl-serial-state-") as work:
        path=Path(work)/"test.c"; binary=Path(work)/"test"
        path.write_text(harness)
        subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror","-pedantic",
                        str(path),"-o",str(binary)],check=True,timeout=30)
        subprocess.run([str(binary)],check=True,timeout=5)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gamescope",required=True,type=Path)
    parser.add_argument("--wlroots",required=True,type=Path)
    args=parser.parse_args()
    regression(verify(args.gamescope,args.wlroots))
    print("PASS: exact pinned legacy association/cached-state source and actual extracted move helper")
