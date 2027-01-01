"""Read exact pinned API and check source-only patch, not production build."""
import hashlib,os,subprocess,tempfile,shutil
from pathlib import Path
HERE=Path(__file__).resolve().parent
PINS={'include/wlr/types/wlr_compositor.h':'aff42aea63a1c44eec939e9606b8d74091550658','types/wlr_compositor.c':'75faed190b11e7941bb3bc0e9a8f758d2d6788e1','types/wlr_viewporter.c':'4a755113aa1ddf56216413a5bde5ab425fe8dc93','include/wlr/types/wlr_viewporter.h':'55773724afd0ea23bea4b6322d61a38976d25dc0'}
def check(ok,msg):
 if not ok:raise SystemExit('HOLD: '+msg)
a=os.environ.get('WLR_SOURCE_DIR');b=os.environ.get('GAMESCOPE_VIEWPORT_BASE')
check(a and b,'exact pinned wlroots and Stage9 source base required')
xs={}
for p,sha in PINS.items():
 data=(Path(a)/p).read_bytes();check(hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==sha,p);xs[p]=data.decode()
h=xs['include/wlr/types/wlr_compositor.h'];c=xs['types/wlr_compositor.c'];v=xs['types/wlr_viewporter.c']
for phrase in ('uint32_t seq;','enum wl_output_transform transform;','int32_t scale;','int width, height;','int buffer_width, buffer_height;','bool has_src, has_dst;','struct wlr_fbox src;','int dst_width, dst_height;','void wlr_surface_get_buffer_source_box('):check(phrase in h,phrase)
for phrase in ('box->width = surface->current.buffer_width;','surface->current.viewport.src.x * surface->current.scale','wlr_output_transform_invert(surface->current.transform)'):check(phrase in c,phrase)
check('pending->viewport.has_src = true;' in v and 'pending->viewport.has_dst = true;' in v,'actual protocol flags')
with tempfile.TemporaryDirectory() as d:
 root=Path(d);(root/'src').mkdir()
 for name in ('wlserver.cpp','wlserver.hpp','commit.h','commit.cpp','steamcompmgr.cpp'):shutil.copyfile(Path(b)/'src'/name,root/'src'/name)
 subprocess.run(['git','apply','--check',str(HERE/'gamescope-viewport-metadata.patch')],cwd=root,check=True)
 subprocess.run(['git','apply',str(HERE/'gamescope-viewport-metadata.patch')],cwd=root,check=True)
 check((root/'src/AllyFG/viewport_commit_metadata.hpp').read_bytes()==(HERE/'viewport_commit_metadata.hpp').read_bytes(),'embedded helper mismatch')
 w=(root/'src/wlserver.cpp').read_text();s=(root/'src/steamcompmgr.cpp').read_text();ch=(root/'src/commit.h').read_text()
 check('snapshot_viewport( surf->current, buf->width, buf->height' in w and 'wlr_surface_get_buffer_source_box( surf, &box );' in w,'actual commit capture')
 check('wlr_viewporter_create' not in w,'must not advertise viewporter')
 check('const allyfg::gamescope_integration::ViewportCommitMetadata allyFgViewport;' in ch,'immutable top-level commit')
 check('reslistentry.allyFgViewport );' in s and 'commit.allyFgViewport = entry.allyFgViewport;' in s,'top/non-top propagation')
 check('if (existing_commit->buf == buf)' in s,'duplicate remains unchanged')
print('Pinned wlroots API, actual Stage9 patch apply and metadata-only propagation PASS')
