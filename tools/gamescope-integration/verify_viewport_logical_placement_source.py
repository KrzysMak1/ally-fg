"""Pinned stock coordinate and direct-path audit; no stock mutation or dispatch."""
import hashlib
from pathlib import Path
import sys

# Actual Stage9 + metadata + sample overlay tree, plus unchanged upstream files.
# Full compile checkout supplies all eight. A local sparse source audit may pass
# the exact pinned upstream checkout separately for the three unchanged files.
root=Path(sys.argv[1]) / "src"
upstream=Path(sys.argv[2]) / "src" if len(sys.argv)==3 else root
pins={
    "steamcompmgr.cpp":(root,"b96be98a069895088504a9c62e60399a0bd507a9"),
    "rendervulkan.hpp":(root,"a7476f6b5edde6f73372d324a1d759004aad6549"),
    "rendervulkan.cpp":(root,"f501669e12b9186edd45914892bccb68ed75df70"),
    "Backends/DRMBackend.cpp":(root,"e88a4aa08c5afdbe4495a5623ac9956235df4796"),
    "Backends/WaylandBackend.cpp":(root,"02d475f2989cec0c47164aa0c6a3edf8c5ec27ad"),
    "main.hpp":(upstream,"b2a169f1168c99ff747854afef1fbd940c243e0d"),
    "shaders/composite.h":(upstream,"7f3645e4d8111e877753e869ac9cbbeebe77f05d"),
    "shaders/cs_composite_blit.comp":(upstream,"4d974dcb15896c59d4afdfbe382b2ee84aff78ff"),
}
source={}
for path,(directory,pin) in pins.items():
    raw=(directory/path).read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=pin:
        raise ValueError(f"{path}: unexpected source")
    source[path]=raw.decode()

def ordered(text,*needles):
    pos=0
    for needle in needles:
        pos=text.index(needle,pos)+len(needle)

steam=source["steamcompmgr.cpp"]
ordered(source["main.hpp"],"enum class GamescopeUpscaleScaler", "AUTO,", "INTEGER,", "FIT,", "FILL,", "STRETCH,")
scale=steam[steam.index("void calc_scale_factor_scaler("):steam.index("MouseCursor::MouseCursor(")]
ordered(scale,"currentOutputWidth / (float)g_nNestedWidth", "currentOutputHeight / (float)g_nNestedHeight",
        "float XRatio = (float)g_nNestedWidth / sourceWidth", "float YRatio = (float)g_nNestedHeight / sourceHeight",
        "eScaler != GamescopeUpscaleScaler::FILL", "std::min(XRatio, YRatio)",
        "std::max(XRatio, YRatio)", "out_scale_x *= outputScaleRatio", "out_scale_x *= globalScaleRatio")
transform=steam[steam.index("static WindowTransform_t compute_window_transform("):steam.index("static void paint_surface_layer(")]
ordered(transform,"if (w == scaleW)","sourceWidth = tex->width()", "sourceHeight = tex->height()",
        "baseWidth = lastCommit->vulkanTex->width()", "baseHeight = lastCommit->vulkanTex->height()",
        "calc_scale_factor(frameInfo->eUpscaleScaler, currentScaleRatio_x, currentScaleRatio_y, sourceWidth, sourceHeight)",
        "truncf( flOffset )", "drawXOffset = snap(", "drawYOffset = snap(",
        "transform.scale = { float( 1.0 / currentScaleRatio_x ), float( 1.0 / currentScaleRatio_y ) }",
        "transform.offset = { float( -drawXOffset ), float( -drawYOffset ) }")
ordered(steam[steam.index("paint_window_commit("):],"compute_window_transform(", "layer->scale = transform.scale", "layer->offset = transform.offset")
ordered(source["rendervulkan.hpp"],"vec2_t offsetPixelCenter() const", "offset.x + 0.5f / scale.x", "offset.y + 0.5f / scale.y")
rv=source["rendervulkan.cpp"]
ordered(rv[rv.index("struct BlitPushData_t"):],"scale[i] = layer->scale", "offset[i] = layer->offsetPixelCenter()")
ordered(rv[rv.index("std::optional<uint64_t> vulkan_composite("):],"if ( pOutputOverride )", "else if ( partial )",
        "const uint32_t uOutputRotation", "const bool bPreemptiveUpscale", "cmdBuffer->AddDependency(",
        "frameInfo->layers.count() == 1", "!partial && !pPipewireTexture && !pOutputOverride && !bPreemptiveUpscale")
ordered(source["shaders/cs_composite_blit.comp"],"outputLogicalSize(u_rotation)","coord.x >= outSize.x || coord.y >= outSize.y",
        "vec2 uv = vec2(coord)","sampleLayer(0, uv) * u_opacity[0]", "BlendLayer(","encodeOutputColor(", "imageStore(dst, rotateOutputCoord(")
ordered(source["shaders/composite.h"],"vec2 coord = ((uv + u_offset[offsetLayerIdx]) * u_scale[offsetLayerIdx])",
        "vec2 texSize = textureSize(layerSampler, 0)", "coord.x >= texSize.x || coord.y >= texSize.y",
        "u_borderMask", "sampleBandLimited(","sampleBilinear(","sampleRegular(","apply_layer_color_mgmt(")
backend=source["Backends/WaylandBackend.cpp"]
ordered(backend,"bool bNeedsFullComposite = false", "if ( !bNeedsFullComposite )", "m_Planes[uCurrentPlane++].Present(", "vulkan_composite(")
plane=backend[backend.index("void CWaylandPlane::Present( const FrameInfo_t::Layer_t"):]
ordered(plane,"EnsureImported()", "OnCompositorAcquire()", "ClipPlane( WaylandPlaneState", "-pLayer->offset.x",
        ".flSrcX      = 0.0", ".flSrcY      = 0.0", "pLayer->tex->width()", "pLayer->tex->height()",
        "ceil( pLayer->tex->width() / double( pLayer->scale.x ) )")
drm=source["Backends/DRMBackend.cpp"]
ordered(drm[drm.index("LiftoffStateCacheEntry FrameInfoToLiftoffStateCacheEntry("):],
        "srcWidth  = frameInfo->layers.get( i ).tex->width()", "srcHeight = frameInfo->layers.get( i ).tex->height()",
        "crtcX = -frameInfo->layers.get( i ).offset.x", "std::lround( srcWidth / double( frameInfo->layers.get( i ).scale.x ) )",
        "srcW  = srcWidth  << 16", "srcH  = srcHeight << 16")
ordered(drm[drm.index("drm_prepare_liftoff("):], '"SRC_X", 0', '"SRC_Y", 0', '"SRC_W", entry.layerState[i].srcW', '"SRC_H", entry.layerState[i].srcH', '"CRTC_X", entry.layerState[i].crtcX')
ordered(drm[drm.index("bool bNeedsFullComposite = false;"):],
        "if ( !bNeedsFullComposite && !bWantsPartialComposite )", "int ret = drm_prepare( &g_DRM, bAsync, pFrameInfo )",
        "if ( ret == 0 )", "bDoComposite = false", "if ( !bDoComposite )", "return Commit( pFrameInfo )",
        "FrameInfo_t compositeFrameInfo = *pFrameInfo", "vulkan_composite( &compositeFrameInfo, nullptr, !bNeedsFullComposite )")
print("Exact stock raw placement, center sampling, output clipping and independent direct-plane path audit PASS; inactive diagnostic only.")
