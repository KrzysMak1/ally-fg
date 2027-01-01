use crate::motion::{classify_motion, frame_metrics};
#[cfg(test)]
use crate::motion::is_scene_cut;
use libloading::{Library, Symbol};
use std::ffi::{c_char, c_void, CStr, CString};
use std::ptr;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex};

#[repr(C)]
struct OrtApiBase {
    get_api: unsafe extern "system" fn(version: u32) -> *const *const c_void,
    get_version_string: unsafe extern "system" fn() -> *const c_char,
}

type OrtStatusPtr = *mut c_void;
type OrtEnvPtr = *mut c_void;
type OrtSessionOptionsPtr = *mut c_void;
type OrtSessionPtr = *mut c_void;
type OrtMemoryInfoPtr = *mut c_void;
type OrtValuePtr = *mut c_void;
type OrtTensorTypeAndShapeInfoPtr = *mut c_void;
type OrtEpDevicePtr = *const c_void;

// Exact 0-based vtable indices verified from official onnxruntime_c_api.h (ORT 1.25)
const IDX_GET_ERROR_MESSAGE: usize = 2;
const IDX_CREATE_ENV: usize = 3;
const IDX_CREATE_SESSION: usize = 7;
const IDX_RUN: usize = 9;
const IDX_CREATE_SESSION_OPTIONS: usize = 10;
const IDX_SET_INTRA_OP_NUM_THREADS: usize = 24;
const IDX_SET_INTER_OP_NUM_THREADS: usize = 25;
const IDX_CREATE_TENSOR_WITH_DATA: usize = 49;
const IDX_IS_TENSOR: usize = 50;
const IDX_GET_TENSOR_MUTABLE_DATA: usize = 51;
const IDX_GET_TENSOR_ELEMENT_TYPE: usize = 60;
const IDX_GET_TENSOR_SHAPE_ELEMENT_COUNT: usize = 64;
const IDX_GET_TENSOR_TYPE_AND_SHAPE: usize = 65;
const IDX_CREATE_CPU_MEMORY_INFO: usize = 69;
const IDX_RELEASE_ENV: usize = 92;
const IDX_RELEASE_STATUS: usize = 93;
const IDX_RELEASE_MEMORY_INFO: usize = 94;
const IDX_RELEASE_SESSION: usize = 95;
const IDX_RELEASE_VALUE: usize = 96;
const IDX_RELEASE_TENSOR_TYPE_AND_SHAPE_INFO: usize = 99;
const IDX_RELEASE_SESSION_OPTIONS: usize = 100;
const IDX_ADD_SESSION_CONFIG_ENTRY: usize = 130;
const IDX_REGISTER_EP_LIBRARY: usize = 301;
const IDX_GET_EP_DEVICES: usize = 303;
const IDX_APPEND_EP_V2: usize = 304;
const IDX_EP_DEVICE_NAME: usize = 312;

const ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT: i32 = 1;

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

pub const ENC_W: usize = 384;
pub const ENC_H: usize = 256;
pub const OUT_W: usize = 192;
pub const OUT_H: usize = 128;
pub const OUT_HW: usize = OUT_W * OUT_H; // 24,576
pub const OUT_PACK_LEN: usize = 3 * OUT_HW * 4; // flowA(RGBA) + flowB(RGBA) + c_logits(RGBA)

const H4: usize = ENC_H / 4;   // 64
const W4: usize = ENC_W / 4;   // 96
const HW4: usize = H4 * W4;    // 6,144
const H8: usize = ENC_H / 8;   // 32
const W8: usize = ENC_W / 8;   // 48
const HW8: usize = H8 * W8;    // 1,536
const H16: usize = ENC_H / 16; // 16
const W16: usize = ENC_W / 16; // 24
const HW16: usize = H16 * W16; // 384

const FLOW_SCALE_PX: f32 = 64.0;

pub const DUALPYR_MODEL_FILES: [&str; 3] = [
    "v4_enc_ctx.onnx",
    "v4_coarse_ctx.onnx",
    "v4_ref4_ctx.onnx",
];

// =========================================================================
// Persistent 4-Thread Scoped Pool (0% idle CPU, dynamic work stealing)
// =========================================================================
struct PoolTask {
    func: unsafe fn(*const c_void, usize),
    ctx: *const c_void,
}
unsafe impl Send for PoolTask {}

struct PoolState {
    gen: u64,
    total_chunks: usize,
    task: Option<PoolTask>,
    shutdown: bool,
}

struct PoolShared {
    lock: Mutex<PoolState>,
    cvar: Condvar,
    next_chunk: AtomicUsize,
    done_workers: AtomicUsize,
}

pub struct CpuPool {
    n_threads: usize,
    shared: Arc<PoolShared>,
    handles: Vec<std::thread::JoinHandle<()>>,
}

impl CpuPool {
    pub fn new(n_threads: usize) -> Self {
        let n_threads = n_threads.max(1);
        let shared = Arc::new(PoolShared {
            lock: Mutex::new(PoolState { gen: 0, total_chunks: 0, task: None, shutdown: false }),
            cvar: Condvar::new(),
            next_chunk: AtomicUsize::new(0),
            done_workers: AtomicUsize::new(0),
        });
        let mut handles = Vec::with_capacity(n_threads.saturating_sub(1));
        for _ in 1..n_threads {
            let sh = Arc::clone(&shared);
            handles.push(std::thread::spawn(move || {
                let mut seen_gen = 0u64;
                loop {
                    let (task, total) = {
                        let mut st = sh.lock.lock().unwrap();
                        while st.gen == seen_gen && !st.shutdown {
                            st = sh.cvar.wait(st).unwrap();
                        }
                        if st.shutdown { return; }
                        seen_gen = st.gen;
                        (st.task.as_ref().map(|t| (t.func, t.ctx)), st.total_chunks)
                    };
                    if let Some((f, ctx)) = task {
                        loop {
                            let c = sh.next_chunk.fetch_add(1, Ordering::Relaxed);
                            if c >= total { break; }
                            unsafe { f(ctx, c); }
                        }
                    }
                    sh.done_workers.fetch_add(1, Ordering::Release);
                }
            }));
        }
        Self { n_threads, shared, handles }
    }

    pub fn parallel_for<F: Fn(usize) + Sync>(&self, n_chunks: usize, f: F) {
        if self.n_threads == 1 || n_chunks <= 1 {
            for c in 0..n_chunks { f(c); }
            return;
        }
        unsafe fn trampoline<F: Fn(usize) + Sync>(ctx: *const c_void, chunk: usize) {
            let rf = &*(ctx as *const F);
            rf(chunk);
        }
        self.shared.next_chunk.store(0, Ordering::Relaxed);
        self.shared.done_workers.store(0, Ordering::Release);
        {
            let mut st = self.shared.lock.lock().unwrap();
            st.task = Some(PoolTask { func: trampoline::<F>, ctx: (&f as *const F) as *const c_void });
            st.total_chunks = n_chunks;
            st.gen += 1;
            self.shared.cvar.notify_all();
        }
        loop {
            let c = self.shared.next_chunk.fetch_add(1, Ordering::Relaxed);
            if c >= n_chunks { break; }
            f(c);
        }
        let target = self.n_threads - 1;
        let mut spins = 0u32;
        while self.shared.done_workers.load(Ordering::Acquire) < target {
            if spins < 64 {
                std::hint::spin_loop();
                spins += 1;
            } else {
                std::thread::yield_now();
            }
        }
    }
}

impl Drop for CpuPool {
    fn drop(&mut self) {
        {
            let mut st = self.shared.lock.lock().unwrap();
            st.shutdown = true;
            st.task = None;
            self.shared.cvar.notify_all();
        }
        for h in self.handles.drain(..) {
            let _ = h.join();
        }
    }
}

#[derive(Copy, Clone)]
struct MutPtr(*mut f32);
unsafe impl Send for MutPtr {}
unsafe impl Sync for MutPtr {}
impl MutPtr {
    #[inline(always)]
    fn ptr(self) -> *mut f32 { self.0 }
}

/// Fast IEEE-754 f32 -> f16 (u16) conversion for RGBA16F GPU textures (cuts upload & VRAM bandwidth 2x!).
#[inline(always)]
pub fn f32_to_f16(v: f32) -> u16 {
    let bits = v.to_bits();
    let sign = ((bits >> 16) & 0x8000) as u16;
    let exp = ((bits >> 23) & 0xFF) as i32;
    let mant = bits & 0x007F_FFFF;
    if exp == 255 {
        return sign | 0x7C00 | if mant != 0 { 0x0200 } else { 0 };
    }
    let new_exp = exp - 112; // 127 - 15
    if new_exp >= 31 {
        return sign | 0x7BFF; // Clamp finite overflow to max finite f16 (65504.0)
    }
    if new_exp <= 0 {
        if new_exp < -10 {
            return sign;
        }
        let m = (mant | 0x0080_0000) >> (14 - new_exp);
        return sign | ((m + 1) >> 1) as u16;
    }
    let rounded = mant + 0x0000_1000;
    if (rounded & 0x0080_0000) != 0 {
        let e2 = new_exp + 1;
        if e2 >= 31 { return sign | 0x7BFF; }
        sign | ((e2 as u16) << 10)
    } else {
        sign | ((new_exp as u16) << 10) | ((rounded >> 13) as u16)
    }
}

/// Exact PyTorch `F.interpolate(scale_factor=2.0, mode="bilinear", align_corners=False)` on planar `[C, h, w]`, single-thread zero-alloc.
pub fn bilinear_up2_seq(src: &[f32], ch: usize, h: usize, w: usize, dst: &mut [f32]) {
    let oh = h * 2;
    let ow = w * 2;
    debug_assert!(ow <= 256);
    let splane = h * w;
    let dplane = oh * ow;

    let mut x0_t = [0usize; 256];
    let mut x1_t = [0usize; 256];
    let mut wx_t = [0.0f32; 256];
    let mut wx0_t = [0.0f32; 256];
    for ox in 0..ow {
        let fx = (ox as f32 + 0.5) * 0.5 - 0.5;
        let xfl = fx.floor() as isize;
        let wx = (fx - xfl as f32).clamp(0.0, 1.0);
        x0_t[ox] = xfl.clamp(0, w as isize - 1) as usize;
        x1_t[ox] = (xfl + 1).clamp(0, w as isize - 1) as usize;
        wx_t[ox] = wx;
        wx0_t[ox] = 1.0 - wx;
    }

    for c in 0..ch {
        let s = &src[c * splane..(c + 1) * splane];
        let d = &mut dst[c * dplane..(c + 1) * dplane];
        unsafe {
            for oy in 0..oh {
                let fy = (oy as f32 + 0.5) * 0.5 - 0.5;
                let yfl = fy.floor() as isize;
                let wy = (fy - yfl as f32).clamp(0.0, 1.0);
                let wy0 = 1.0 - wy;
                let y0 = yfl.clamp(0, h as isize - 1) as usize;
                let y1 = (yfl + 1).clamp(0, h as isize - 1) as usize;
                let r0 = s.as_ptr().add(y0 * w);
                let r1 = s.as_ptr().add(y1 * w);
                let out_row = d.as_mut_ptr().add(oy * ow);
                for ox in 0..ow {
                    let x0 = x0_t[ox];
                    let x1 = x1_t[ox];
                    let wx0 = wx0_t[ox];
                    let wx = wx_t[ox];
                    let top = *r0.add(x0) * wx0 + *r0.add(x1) * wx;
                    let bot = *r1.add(x0) * wx0 + *r1.add(x1) * wx;
                    *out_row.add(ox) = top * wy0 + bot * wy;
                }
            }
        }
    }
}

/// Exact nearest 2x upsample on planar `[C, h, w]`, single-thread zero-alloc.
pub fn nearest_up2_seq(src: &[f32], ch: usize, h: usize, w: usize, dst: &mut [f32]) {
    let oh = h * 2;
    let ow = w * 2;
    let splane = h * w;
    let dplane = oh * ow;
    for c in 0..ch {
        let s = &src[c * splane..(c + 1) * splane];
        let d = &mut dst[c * dplane..(c + 1) * dplane];
        unsafe {
            for y in 0..h {
                let sr = s.as_ptr().add(y * w);
                let d0 = d.as_mut_ptr().add(y * 2 * ow);
                let d1 = d.as_mut_ptr().add((y * 2 + 1) * ow);
                for x in 0..w {
                    let v = *sr.add(x);
                    *d0.add(x * 2) = v;
                    *d0.add(x * 2 + 1) = v;
                    *d1.add(x * 2) = v;
                    *d1.add(x * 2 + 1) = v;
                }
            }
        }
    }
}

/// Zero-alloc L1-resident single-thread exact PyTorch `warp_feat` (`grid_sample`, bilinear, border clamp).
pub fn warp_feat_seq(
    feat: &[f32],
    fx_plane: &[f32],
    fy_plane: &[f32],
    flow_scale: f32,
    ch: usize,
    h: usize,
    w: usize,
    dst: &mut [f32],
) {
    debug_assert!(w <= 256);
    let hw = h * w;
    let max_x = (w - 1) as f32;
    let max_y = (h - 1) as f32;
    let mut i00 = [0usize; 256];
    let mut i10 = [0usize; 256];
    let mut i01 = [0usize; 256];
    let mut i11 = [0usize; 256];
    let mut w00 = [0.0f32; 256];
    let mut w10 = [0.0f32; 256];
    let mut w01 = [0.0f32; 256];
    let mut w11 = [0.0f32; 256];

    unsafe {
        for y in 0..h {
            let yf = y as f32;
            let row = y * w;
            for x in 0..w {
                let idx = row + x;
                let qx = (x as f32 + *fx_plane.get_unchecked(idx) * flow_scale).clamp(0.0, max_x);
                let qy = (yf + *fy_plane.get_unchecked(idx) * flow_scale).clamp(0.0, max_y);
                let x0 = qx as usize;
                let y0 = qy as usize;
                let x1 = (x0 + 1).min(w - 1);
                let y1 = (y0 + 1).min(h - 1);
                let wx = qx - x0 as f32;
                let wy = qy - y0 as f32;
                let wx0 = 1.0 - wx;
                let wy0 = 1.0 - wy;
                i00[x] = y0 * w + x0;
                i10[x] = y0 * w + x1;
                i01[x] = y1 * w + x0;
                i11[x] = y1 * w + x1;
                w00[x] = wx0 * wy0;
                w10[x] = wx * wy0;
                w01[x] = wx0 * wy;
                w11[x] = wx * wy;
            }
            for c in 0..ch {
                let s = feat.as_ptr().add(c * hw);
                let d = dst.as_mut_ptr().add(c * hw + row);
                for x in 0..w {
                    *d.add(x) = *s.add(i00[x]) * w00[x]
                        + *s.add(i10[x]) * w10[x]
                        + *s.add(i01[x]) * w01[x]
                        + *s.add(i11[x]) * w11[x];
                }
            }
        }
    }
}

/// Exact PyTorch `F.interpolate(scale_factor=2.0, mode="bilinear", align_corners=False)` on planar `[C, h, w]`.
#[cfg(test)]
pub fn bilinear_up2(_pool: &CpuPool, src: &[f32], ch: usize, h: usize, w: usize, dst: &mut [f32]) {
    bilinear_up2_seq(src, ch, h, w, dst);
}

/// Wrapper kept for unit tests.
#[cfg(test)]
pub fn warp_feat_parallel(
    _pool: &CpuPool,
    feat: &[f32],
    fx_plane: &[f32],
    fy_plane: &[f32],
    flow_scale: f32,
    ch: usize,
    h: usize,
    w: usize,
    dst: &mut [f32],
) {
    warp_feat_seq(feat, fx_plane, fy_plane, flow_scale, ch, h, w, dst);
}

struct EncCache {
    f4: Vec<f32>,  // [20, 64, 96]
    f8: Vec<f32>,  // [24, 32, 48]
    f16: Vec<f32>, // [48, 16, 24]
}

impl EncCache {
    fn new() -> Self {
        Self {
            f4: vec![0.0; 20 * HW4],
            f8: vec![0.0; 24 * HW8],
            f16: vec![0.0; 48 * HW16],
        }
    }
}

pub struct NpuFlowEngine {
    _lib: Library,
    api: *const *const c_void,
    env: OrtEnvPtr,
    mem_info: OrtMemoryInfoPtr,
    sess_enc: OrtSessionPtr,
    sess_coarse: OrtSessionPtr,
    sess_ref4: OrtSessionPtr,
    pool: CpuPool,

    // 3-frame ring for UI detector (m1 = t-2, prev = t-1, curr = t)
    x_prev: Vec<f32>,
    x_curr: Vec<f32>,
    enc_m1: EncCache,
    enc_0: EncCache,
    enc_1: EncCache,

    // Coarse / Ref4+PixelShuffle(2) intermediate tensors (zero per-frame heap allocs!)
    alpha_8: Vec<f32>,
    ab_8: Vec<f32>,
    c_8: Vec<f32>,
    ctx_8: Vec<f32>,
    ui_8: Vec<f32>,

    ab_4_in: Vec<f32>,
    c_4_in: Vec<f32>,
    ctx_4_in: Vec<f32>,
    ui_4: Vec<f32>,
    alpha_4: Vec<f32>,
    w0a_4: Vec<f32>,
    w1a_4: Vec<f32>,
    w0b_4: Vec<f32>,
    w1b_4: Vec<f32>,

    ab_out: Vec<f32>,   // [8, 128, 192] directly from v4_ref4 PixelShuffle(2)!
    c_logits: Vec<f32>, // [4, 128, 192] directly from v4_ref4 PixelShuffle(2)!

    /// Packed FP32 for --verify-dualpyr bit-exact checks, and packed FP16 (u16) for 2x lighter live GPU RGBA16F upload!
    pub out_pack: Vec<f32>,
    pub out_pack_f16: Vec<u16>,
    pub last_scene_cut: bool,
    pub last_is_static: bool,
    pub last_mean_diff: f32,
    pub last_pair_a: u64,
    pub last_pair_b: u64,
    pub last_npu_only_ms: f64,
    pub last_cpu_glue_ms: f64,
    primed: u8, // 0=empty, 1=have 1 frame (m1=0=first), 2=steady 3-frame ring
    static_streak: u32,
    prev_gen: u64,
    prev_frame_id: u64,

    // Cached CStrings for zero-alloc ORT Run calls
    nm_img: CString,
    nm_f4: CString, nm_f8: CString, nm_f16: CString,
    nm_f8_m1: CString, nm_f8_0: CString, nm_f8_1: CString, nm_f16_0: CString, nm_f16_1: CString, nm_alpha_8: CString,
    nm_ab_8: CString, nm_c_8: CString, nm_ctx_8: CString, nm_ui_8: CString,
    nm_f4_0: CString, nm_f4_1: CString,
    nm_w0a: CString, nm_w1a: CString, nm_w0b: CString, nm_w1b: CString,
    nm_ab_in: CString, nm_c_in: CString, nm_ctx_in: CString, nm_ui_4: CString, nm_alpha_4: CString,
    nm_ab_out: CString, nm_c_logits: CString,
}

impl NpuFlowEngine {
    unsafe fn check_api(api: *const *const c_void, status: OrtStatusPtr, ctx: &str) -> Result<(), String> {
        if status.is_null() { return Ok(()); }
        let get_msg: unsafe extern "system" fn(OrtStatusPtr) -> *const c_char =
            std::mem::transmute(*api.add(IDX_GET_ERROR_MESSAGE));
        let rel_status: unsafe extern "system" fn(OrtStatusPtr) =
            std::mem::transmute(*api.add(IDX_RELEASE_STATUS));
        let msg = CStr::from_ptr(get_msg(status)).to_string_lossy().into_owned();
        rel_status(status);
        Err(format!("{ctx}: {msg}"))
    }

    pub fn new(
        ort_dll: &str,
        vitis_dll: &str,
        model_dir: &std::path::Path,
        _iters_s8: usize,
        _unidir: bool,
    ) -> Result<Self, String> {
        unsafe {
            let lib = Library::new(ort_dll).map_err(|e| format!("LoadLibrary({ort_dll}): {e}"))?;
            let get_base: Symbol<unsafe extern "system" fn() -> *const OrtApiBase> =
                lib.get(b"OrtGetApiBase\0").map_err(|e| format!("OrtGetApiBase: {e}"))?;
            let base = &*get_base();
            let ver = CStr::from_ptr((base.get_version_string)()).to_string_lossy();
            eprintln!("[NPU] Loaded ONNX Runtime {ver}");

            let api = (base.get_api)(22);
            if api.is_null() {
                return Err("OrtGetApiBase()->GetApi(22) returned null".into());
            }

            let mut engine = Self {
                _lib: lib,
                api,
                env: ptr::null_mut(),
                mem_info: ptr::null_mut(),
                sess_enc: ptr::null_mut(),
                sess_coarse: ptr::null_mut(),
                sess_ref4: ptr::null_mut(),
                pool: CpuPool::new(4),

                x_prev: vec![0.0; 3 * ENC_H * ENC_W],
                x_curr: vec![0.0; 3 * ENC_H * ENC_W],
                enc_m1: EncCache::new(),
                enc_0: EncCache::new(),
                enc_1: EncCache::new(),

                alpha_8: vec![0.5; HW8],
                ab_8: vec![0.0; 8 * HW8],
                c_8: vec![0.0; 4 * HW8],
                ctx_8: vec![0.0; 16 * HW8],
                ui_8: vec![0.0; HW8],

                ab_4_in: vec![0.0; 8 * HW4],
                c_4_in: vec![0.0; 4 * HW4],
                ctx_4_in: vec![0.0; 16 * HW4],
                ui_4: vec![0.0; HW4],
                alpha_4: vec![0.5; HW4],
                w0a_4: vec![0.0; 20 * HW4],
                w1a_4: vec![0.0; 20 * HW4],
                w0b_4: vec![0.0; 20 * HW4],
                w1b_4: vec![0.0; 20 * HW4],

                ab_out: vec![0.0; 8 * OUT_HW],
                c_logits: vec![0.0; 4 * OUT_HW],

                out_pack: vec![0.0; OUT_PACK_LEN],
                out_pack_f16: vec![0; OUT_PACK_LEN],
                last_scene_cut: false,
                last_is_static: false,
                last_mean_diff: 0.0,
                last_pair_a: 0,
                last_pair_b: 0,
                last_npu_only_ms: 0.0,
                last_cpu_glue_ms: 0.0,
                primed: 0,
                static_streak: 0,
                prev_gen: 0,
                prev_frame_id: 0,

                nm_img: CString::new("img").unwrap(),
                nm_f4: CString::new("f4").unwrap(),
                nm_f8: CString::new("f8").unwrap(), nm_f16: CString::new("f16").unwrap(),
                nm_f8_m1: CString::new("f8_m1").unwrap(), nm_f8_0: CString::new("f8_0").unwrap(),
                nm_f8_1: CString::new("f8_1").unwrap(), nm_f16_0: CString::new("f16_0").unwrap(),
                nm_f16_1: CString::new("f16_1").unwrap(), nm_alpha_8: CString::new("alpha_8").unwrap(),
                nm_ab_8: CString::new("ab_8").unwrap(), nm_c_8: CString::new("c_8").unwrap(),
                nm_ctx_8: CString::new("ctx_8").unwrap(), nm_ui_8: CString::new("ui_8").unwrap(),
                nm_f4_0: CString::new("f4_0").unwrap(), nm_f4_1: CString::new("f4_1").unwrap(),
                nm_w0a: CString::new("w0a").unwrap(), nm_w1a: CString::new("w1a").unwrap(),
                nm_w0b: CString::new("w0b").unwrap(), nm_w1b: CString::new("w1b").unwrap(),
                nm_ab_in: CString::new("ab_in").unwrap(), nm_c_in: CString::new("c_in").unwrap(),
                nm_ctx_in: CString::new("ctx_in").unwrap(), nm_ui_4: CString::new("ui_4").unwrap(),
                nm_alpha_4: CString::new("alpha_4").unwrap(),
                nm_ab_out: CString::new("ab_out").unwrap(), nm_c_logits: CString::new("c_logits").unwrap(),
            };

            let create_env: unsafe extern "system" fn(i32, *const c_char, *mut OrtEnvPtr) -> OrtStatusPtr =
                std::mem::transmute(*api.add(IDX_CREATE_ENV));
            let log_id = CString::new("ally_fg_dualpyr").unwrap();
            Self::check_api(api, create_env(2, log_id.as_ptr(), &mut engine.env), "CreateEnv")?;

            let reg_ep: unsafe extern "system" fn(OrtEnvPtr, *const c_char, *const u16) -> OrtStatusPtr =
                std::mem::transmute(*api.add(IDX_REGISTER_EP_LIBRARY));
            let ep_reg_name = CString::new("VitisAIExecutionProvider").unwrap();
            let vitis_w = to_wide(vitis_dll);
            Self::check_api(api, reg_ep(engine.env, ep_reg_name.as_ptr(), vitis_w.as_ptr()), "RegisterExecutionProviderLibrary")?;

            let get_devs: unsafe extern "system" fn(OrtEnvPtr, *mut *const OrtEpDevicePtr, *mut usize) -> OrtStatusPtr =
                std::mem::transmute(*api.add(IDX_GET_EP_DEVICES));
            let dev_name_fn: unsafe extern "system" fn(OrtEpDevicePtr) -> *const c_char =
                std::mem::transmute(*api.add(IDX_EP_DEVICE_NAME));

            let mut devs_ptr: *const OrtEpDevicePtr = ptr::null();
            let mut num_devs: usize = 0;
            Self::check_api(api, get_devs(engine.env, &mut devs_ptr, &mut num_devs), "GetEpDevices")?;
            if num_devs == 0 || devs_ptr.is_null() {
                return Err("No ONNX Runtime EP devices returned by GetEpDevices.".into());
            }
            let devs_slice = std::slice::from_raw_parts(devs_ptr, num_devs);
            let mut npu_dev: OrtEpDevicePtr = ptr::null();
            for &d in devs_slice {
                if d.is_null() { continue; }
                let nm_ptr = dev_name_fn(d);
                if nm_ptr.is_null() { continue; }
                if CStr::from_ptr(nm_ptr).to_string_lossy() == "VitisAIExecutionProvider" {
                    npu_dev = d;
                    break;
                }
            }
            if npu_dev.is_null() {
                return Err("VitisAIExecutionProvider device not found.".into());
            }
            eprintln!("[NPU] Found AMD XDNA 2 NPU (VitisAIExecutionProvider)!");

            let create_mem: unsafe extern "system" fn(i32, i32, *mut OrtMemoryInfoPtr) -> OrtStatusPtr =
                std::mem::transmute(*api.add(IDX_CREATE_CPU_MEMORY_INFO));
            Self::check_api(api, create_mem(1, 0, &mut engine.mem_info), "CreateCpuMemoryInfo")?;

            let env_ptr = engine.env;
            let create_ctx_session = |fname: &str| -> Result<OrtSessionPtr, String> {
                let model_path = model_dir.join(fname);
                let model_str = model_path.to_string_lossy();
                let create_so: unsafe extern "system" fn(*mut OrtSessionOptionsPtr) -> OrtStatusPtr =
                    std::mem::transmute(*api.add(IDX_CREATE_SESSION_OPTIONS));
                let append_v2: unsafe extern "system" fn(
                    OrtSessionOptionsPtr, OrtEnvPtr, *const OrtEpDevicePtr, usize,
                    *const *const c_char, *const *const c_char, usize
                ) -> OrtStatusPtr = std::mem::transmute(*api.add(IDX_APPEND_EP_V2));
                let create_sess: unsafe extern "system" fn(OrtEnvPtr, *const u16, OrtSessionOptionsPtr, *mut OrtSessionPtr) -> OrtStatusPtr =
                    std::mem::transmute(*api.add(IDX_CREATE_SESSION));
                let rel_so: unsafe extern "system" fn(OrtSessionOptionsPtr) =
                    std::mem::transmute(*api.add(IDX_RELEASE_SESSION_OPTIONS));

                let mut so: OrtSessionOptionsPtr = ptr::null_mut();
                Self::check_api(api, create_so(&mut so), "CreateSessionOptions")?;

                // CRITICAL for handheld APU TDP: disable ORT's default 16-thread spinning pool per session!
                // Without this, 4 sessions spawn 32+ busy-spinning CPU threads that steal 8-10W from iGPU!
                let set_intra: unsafe extern "system" fn(OrtSessionOptionsPtr, i32) -> OrtStatusPtr =
                    std::mem::transmute(*api.add(IDX_SET_INTRA_OP_NUM_THREADS));
                let set_inter: unsafe extern "system" fn(OrtSessionOptionsPtr, i32) -> OrtStatusPtr =
                    std::mem::transmute(*api.add(IDX_SET_INTER_OP_NUM_THREADS));
                let add_cfg: unsafe extern "system" fn(OrtSessionOptionsPtr, *const c_char, *const c_char) -> OrtStatusPtr =
                    std::mem::transmute(*api.add(IDX_ADD_SESSION_CONFIG_ENTRY));
                let _ = set_intra(so, 4);
                let _ = set_inter(so, 1);
                let k_intra_spin = CString::new("session.intra_op.allow_spinning").unwrap();
                let k_inter_spin = CString::new("session.inter_op.allow_spinning").unwrap();
                let v_zero = CString::new("0").unwrap();
                let _ = add_cfg(so, k_intra_spin.as_ptr(), v_zero.as_ptr());
                let _ = add_cfg(so, k_inter_spin.as_ptr(), v_zero.as_ptr());

                let dev_arr = [npu_dev];
                let r = append_v2(so, env_ptr, dev_arr.as_ptr(), 1, ptr::null(), ptr::null(), 0);
                if !r.is_null() {
                    rel_so(so);
                    Self::check_api(api, r, "AppendEP_V2")?;
                }

                let mut sess: OrtSessionPtr = ptr::null_mut();
                let mp = to_wide(&model_str);
                let r2 = create_sess(env_ptr, mp.as_ptr(), so, &mut sess);
                rel_so(so);
                Self::check_api(api, r2, &format!("CreateSession({fname})"))?;
                Ok(sess)
            };

            engine.sess_enc    = create_ctx_session(DUALPYR_MODEL_FILES[0])?;
            engine.sess_coarse = create_ctx_session(DUALPYR_MODEL_FILES[1])?;
            engine.sess_ref4   = create_ctx_session(DUALPYR_MODEL_FILES[2])?;

            eprintln!("[NPU] AllyFG-DualPyr v4-Fast (3 monolithic EPContext=1 calls, 384x256 -> 192x128 PixelShuffle) ready!");
            Ok(engine)
        }
    }

    fn bgra_to_planar_rgb(bgra: &[u8], row_pitch: usize, dst: &mut [f32]) {
        // DualPyr v4-Fast is natively trained & calibrated on monochromatic/dark lighting (raw CTRL = 28.03 dB vs 27.54 dB with mono_EQ),
        // so direct zero-branch BGRA -> planar RGB is both cleaner AND faster!
        let plane = ENC_H * ENC_W;
        let (r_plane, rest) = dst.split_at_mut(plane);
        let (g_plane, b_plane) = rest.split_at_mut(plane);
        const INV255: f32 = 1.0 / 255.0;
        for y in 0..ENC_H {
            let src_row = &bgra[y * row_pitch..y * row_pitch + ENC_W * 4];
            let dst_off = y * ENC_W;
            let r_row = &mut r_plane[dst_off..dst_off + ENC_W];
            let g_row = &mut g_plane[dst_off..dst_off + ENC_W];
            let b_row = &mut b_plane[dst_off..dst_off + ENC_W];
            for (((px, r), g), b) in src_row
                .chunks_exact(4)
                .zip(r_row.iter_mut())
                .zip(g_row.iter_mut())
                .zip(b_row.iter_mut())
            {
                *b = px[0] as f32 * INV255;
                *g = px[1] as f32 * INV255;
                *r = px[2] as f32 * INV255;
            }
        }
    }

    unsafe fn run_multi_raw(
        api: *const *const c_void,
        mem_info: OrtMemoryInfoPtr,
        sess: OrtSessionPtr,
        inputs: &[(&CStr, *mut f32, usize, &[i64])],
        outputs: &mut [(&CStr, &mut [f32])],
    ) -> Result<(), String> {
        debug_assert!(inputs.len() <= 16 && outputs.len() <= 8);
        let create_tensor: unsafe extern "system" fn(
            OrtMemoryInfoPtr, *mut c_void, usize, *const i64, usize, i32, *mut OrtValuePtr
        ) -> OrtStatusPtr = std::mem::transmute(*api.add(IDX_CREATE_TENSOR_WITH_DATA));
        let run_fn: unsafe extern "system" fn(
            OrtSessionPtr, *const c_void, *const *const c_char, *const OrtValuePtr, usize,
            *const *const c_char, usize, *mut OrtValuePtr
        ) -> OrtStatusPtr = std::mem::transmute(*api.add(IDX_RUN));
        let is_tensor_fn: unsafe extern "system" fn(OrtValuePtr, *mut i32) -> OrtStatusPtr =
            std::mem::transmute(*api.add(IDX_IS_TENSOR));
        let get_type_shape: unsafe extern "system" fn(OrtValuePtr, *mut OrtTensorTypeAndShapeInfoPtr) -> OrtStatusPtr =
            std::mem::transmute(*api.add(IDX_GET_TENSOR_TYPE_AND_SHAPE));
        let get_elem_type: unsafe extern "system" fn(OrtTensorTypeAndShapeInfoPtr, *mut i32) -> OrtStatusPtr =
            std::mem::transmute(*api.add(IDX_GET_TENSOR_ELEMENT_TYPE));
        let get_elem_count: unsafe extern "system" fn(OrtTensorTypeAndShapeInfoPtr, *mut usize) -> OrtStatusPtr =
            std::mem::transmute(*api.add(IDX_GET_TENSOR_SHAPE_ELEMENT_COUNT));
        let rel_info: unsafe extern "system" fn(OrtTensorTypeAndShapeInfoPtr) =
            std::mem::transmute(*api.add(IDX_RELEASE_TENSOR_TYPE_AND_SHAPE_INFO));
        let get_data: unsafe extern "system" fn(OrtValuePtr, *mut *mut c_void) -> OrtStatusPtr =
            std::mem::transmute(*api.add(IDX_GET_TENSOR_MUTABLE_DATA));
        let rel_val: unsafe extern "system" fn(OrtValuePtr) =
            std::mem::transmute(*api.add(IDX_RELEASE_VALUE));

        let mut in_names: [*const c_char; 16] = [ptr::null(); 16];
        let mut in_vals: [OrtValuePtr; 16] = [ptr::null_mut(); 16];
        let mut created_ins = 0usize;
        for (idx, &(nm, data_ptr, len, shape)) in inputs.iter().enumerate() {
            in_names[idx] = nm.as_ptr();
            let st = create_tensor(
                mem_info,
                data_ptr as *mut c_void,
                len * std::mem::size_of::<f32>(),
                shape.as_ptr(),
                shape.len(),
                ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,
                &mut in_vals[idx],
            );
            if !st.is_null() {
                for j in 0..created_ins { rel_val(in_vals[j]); }
                Self::check_api(api, st, "CreateTensor")?;
            }
            created_ins += 1;
        }

        let mut out_names: [*const c_char; 8] = [ptr::null(); 8];
        let mut out_vals: [OrtValuePtr; 8] = [ptr::null_mut(); 8];
        for (idx, (nm, _)) in outputs.iter().enumerate() {
            out_names[idx] = nm.as_ptr();
        }

        let st = run_fn(
            sess, ptr::null(),
            in_names.as_ptr(), in_vals.as_ptr(), inputs.len(),
            out_names.as_ptr(), outputs.len(), out_vals.as_mut_ptr(),
        );
        for j in 0..created_ins { rel_val(in_vals[j]); }
        if !st.is_null() {
            for ov in &out_vals[..outputs.len()] { if !ov.is_null() { rel_val(*ov); } }
            Self::check_api(api, st, "Session::Run")?;
        }

        let mut err: Option<String> = None;
        for (idx, (nm, dst)) in outputs.iter_mut().enumerate() {
            let ov = out_vals[idx];
            if ov.is_null() {
                err = Some(format!("Session::Run returned null for '{}'", nm.to_string_lossy()));
                break;
            }
            let r = (|| -> Result<(), String> {
                let mut is_t: i32 = 0;
                Self::check_api(api, is_tensor_fn(ov, &mut is_t), "IsTensor")?;
                let mut info: OrtTensorTypeAndShapeInfoPtr = ptr::null_mut();
                Self::check_api(api, get_type_shape(ov, &mut info), "GetTensorTypeAndShape")?;
                let mut elem_type: i32 = 0;
                let mut elem_count: usize = 0;
                let meta_res = (|| -> Result<(), String> {
                    Self::check_api(api, get_elem_type(info, &mut elem_type), "GetTensorElementType")?;
                    Self::check_api(api, get_elem_count(info, &mut elem_count), "GetTensorShapeElementCount")?;
                    Ok(())
                })();
                if !info.is_null() { rel_info(info); }
                meta_res?;
                let mut raw_ptr: *mut c_void = ptr::null_mut();
                Self::check_api(api, get_data(ov, &mut raw_ptr), "GetTensorMutableData")?;
                if is_t == 0 || elem_type != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT || elem_count != dst.len() || raw_ptr.is_null() {
                    return Err(format!("Output '{}' meta mismatch (is_t={is_t}, ty={elem_type}, cnt={elem_count}, exp={})", nm.to_string_lossy(), dst.len()));
                }
                let slice = std::slice::from_raw_parts(raw_ptr as *const f32, dst.len());
                dst.copy_from_slice(slice);
                Ok(())
            })();
            if let Err(e) = r { err = Some(e); break; }
        }
        for ov in &out_vals[..outputs.len()] { if !ov.is_null() { rel_val(*ov); } }
        match err { Some(e) => Err(e), None => Ok(()) }
    }

    pub fn process_planar_rgb(&mut self, gen: u64, frame_id: u64, skip_static_check: bool) -> Result<bool, String> {
        let t_total = std::time::Instant::now();
        let mut npu_ns: u128 = 0;

        if !skip_static_check && self.primed >= 1 {
            let metrics = frame_metrics(&self.x_prev, &self.x_curr, ENC_H * ENC_W);
            self.last_mean_diff = metrics.mean_diff;
            let classification = classify_motion(metrics.mean_diff, metrics.rgb_hist_l1, self.static_streak);
            self.last_scene_cut = classification.scene_cut;
            self.last_is_static = classification.is_static;
            self.static_streak = classification.static_streak;
            if self.last_is_static {
                self.last_pair_a = self.prev_frame_id;
                self.last_pair_b = frame_id;
                self.last_npu_only_ms = 0.0;
                self.last_cpu_glue_ms = 0.0;
                return Ok(true);
            }
        } else {
            self.last_scene_cut = false;
            self.last_is_static = false;
            self.last_mean_diff = 0.0;
            self.static_streak = 0;
        }

        // 1. v4_enc on current frame (1x per real frame, cached across ring; NO f2 tensor!)
        unsafe {
            let t0 = std::time::Instant::now();
            let s_img = [1i64, 3, ENC_H as i64, ENC_W as i64];
            let ins = [(self.nm_img.as_c_str(), self.x_curr.as_mut_ptr(), self.x_curr.len(), &s_img[..])];
            let mut outs = [
                (self.nm_f4.as_c_str(), self.enc_1.f4.as_mut_slice()),
                (self.nm_f8.as_c_str(), self.enc_1.f8.as_mut_slice()),
                (self.nm_f16.as_c_str(), self.enc_1.f16.as_mut_slice()),
            ];
            Self::run_multi_raw(self.api, self.mem_info, self.sess_enc, &ins, &mut outs)?;
            npu_ns += t0.elapsed().as_nanos();
        }

        if self.primed == 0 || self.last_scene_cut {
            let was_cut = self.primed >= 1 && self.last_scene_cut;
            let prev_id = self.prev_frame_id;
            std::mem::swap(&mut self.x_prev, &mut self.x_curr);
            std::mem::swap(&mut self.enc_0, &mut self.enc_1);
            // Reset 3-frame UI history cleanly on cold-start or scene/menu cut!
            self.enc_m1.f8.copy_from_slice(&self.enc_0.f8);
            self.prev_gen = gen;
            self.prev_frame_id = frame_id;
            self.primed = 1;
            if was_cut {
                self.last_pair_a = prev_id;
                self.last_pair_b = frame_id;
                let total_ms = t_total.elapsed().as_secs_f64() * 1000.0;
                self.last_npu_only_ms = npu_ns as f64 / 1_000_000.0;
                self.last_cpu_glue_ms = (total_ms - self.last_npu_only_ms).max(0.0);
                return Ok(true);
            }
            return Ok(false);
        }

        // 2. v4_coarse (ON-NPU Distance-Biased 1/16 Global Match + 3-Frame UI + Coarse C_8!)
        unsafe {
            let t0 = std::time::Instant::now();
            let s8 = [1i64, 24, H8 as i64, W8 as i64];
            let s16 = [1i64, 48, H16 as i64, W16 as i64];
            let sa8 = [1i64, 1, H8 as i64, W8 as i64];
            let ins = [
                (self.nm_f8_m1.as_c_str(), self.enc_m1.f8.as_mut_ptr(), self.enc_m1.f8.len(), &s8[..]),
                (self.nm_f8_0.as_c_str(), self.enc_0.f8.as_mut_ptr(), self.enc_0.f8.len(), &s8[..]),
                (self.nm_f8_1.as_c_str(), self.enc_1.f8.as_mut_ptr(), self.enc_1.f8.len(), &s8[..]),
                (self.nm_f16_0.as_c_str(), self.enc_0.f16.as_mut_ptr(), self.enc_0.f16.len(), &s16[..]),
                (self.nm_f16_1.as_c_str(), self.enc_1.f16.as_mut_ptr(), self.enc_1.f16.len(), &s16[..]),
                (self.nm_alpha_8.as_c_str(), self.alpha_8.as_mut_ptr(), self.alpha_8.len(), &sa8[..]),
            ];
            let mut outs = [
                (self.nm_ab_8.as_c_str(), self.ab_8.as_mut_slice()),
                (self.nm_c_8.as_c_str(), self.c_8.as_mut_slice()),
                (self.nm_ctx_8.as_c_str(), self.ctx_8.as_mut_slice()),
                (self.nm_ui_8.as_c_str(), self.ui_8.as_mut_slice()),
            ];
            Self::run_multi_raw(self.api, self.mem_info, self.sess_coarse, &ins, &mut outs)?;
            npu_ns += t0.elapsed().as_nanos();
        }

        // 3. Upsample 1/8 -> 1/4 & warp ONLY 4 small 64x96x20 f4 maps in ONE single 4-thread pool dispatch (~0.6ms CPU)!
        bilinear_up2_seq(&self.ab_8, 8, H8, W8, &mut self.ab_4_in);
        {
            let s4 = FLOW_SCALE_PX / 4.0;
            let p_w0a = MutPtr(self.w0a_4.as_mut_ptr());
            let p_w1a = MutPtr(self.w1a_4.as_mut_ptr());
            let p_w0b = MutPtr(self.w0b_4.as_mut_ptr());
            let p_w1b = MutPtr(self.w1b_4.as_mut_ptr());
            let p_c4 = MutPtr(self.c_4_in.as_mut_ptr());
            let p_ctx4 = MutPtr(self.ctx_4_in.as_mut_ptr());
            let p_ui4 = MutPtr(self.ui_4.as_mut_ptr());
            let f4_0 = &self.enc_0.f4;
            let f4_1 = &self.enc_1.f4;
            let ab4 = &self.ab_4_in;
            let c8 = &self.c_8;
            let ctx8 = &self.ctx_8;
            let ui8 = &self.ui_8;
            self.pool.parallel_for(4, |k| unsafe {
                match k {
                    0 => {
                        let out = std::slice::from_raw_parts_mut(p_w0a.ptr(), 20 * HW4);
                        warp_feat_seq(f4_0, &ab4[0..HW4], &ab4[HW4..2 * HW4], s4, 20, H4, W4, out);
                        let c_out = std::slice::from_raw_parts_mut(p_c4.ptr(), 4 * HW4);
                        bilinear_up2_seq(c8, 4, H8, W8, c_out);
                    }
                    1 => {
                        let out = std::slice::from_raw_parts_mut(p_w1a.ptr(), 20 * HW4);
                        warp_feat_seq(f4_1, &ab4[2 * HW4..3 * HW4], &ab4[3 * HW4..4 * HW4], s4, 20, H4, W4, out);
                        let ctx_out = std::slice::from_raw_parts_mut(p_ctx4.ptr(), 8 * HW4);
                        nearest_up2_seq(&ctx8[0..8 * HW8], 8, H8, W8, ctx_out);
                    }
                    2 => {
                        let out = std::slice::from_raw_parts_mut(p_w0b.ptr(), 20 * HW4);
                        warp_feat_seq(f4_0, &ab4[4 * HW4..5 * HW4], &ab4[5 * HW4..6 * HW4], s4, 20, H4, W4, out);
                        let ctx_out = std::slice::from_raw_parts_mut(p_ctx4.ptr().add(8 * HW4), 8 * HW4);
                        nearest_up2_seq(&ctx8[8 * HW8..16 * HW8], 8, H8, W8, ctx_out);
                    }
                    _ => {
                        let out = std::slice::from_raw_parts_mut(p_w1b.ptr(), 20 * HW4);
                        warp_feat_seq(f4_1, &ab4[6 * HW4..7 * HW4], &ab4[7 * HW4..8 * HW4], s4, 20, H4, W4, out);
                        let ui_out = std::slice::from_raw_parts_mut(p_ui4.ptr(), HW4);
                        nearest_up2_seq(ui8, 1, H8, W8, ui_out);
                    }
                }
            });
        }

        // 4. v4_ref4 (A16W8 96x64 Refiner + Native On-NPU PixelShuffle(2) -> direct 192x128 ab_out & c_logits!)
        unsafe {
            let t0 = std::time::Instant::now();
            let sf4 = [1i64, 20, H4 as i64, W4 as i64];
            let sab4 = [1i64, 8, H4 as i64, W4 as i64];
            let sc4 = [1i64, 4, H4 as i64, W4 as i64];
            let sctx4 = [1i64, 16, H4 as i64, W4 as i64];
            let s1_4 = [1i64, 1, H4 as i64, W4 as i64];
            let ins = [
                (self.nm_f4_0.as_c_str(), self.enc_0.f4.as_mut_ptr(), self.enc_0.f4.len(), &sf4[..]),
                (self.nm_f4_1.as_c_str(), self.enc_1.f4.as_mut_ptr(), self.enc_1.f4.len(), &sf4[..]),
                (self.nm_w0a.as_c_str(), self.w0a_4.as_mut_ptr(), self.w0a_4.len(), &sf4[..]),
                (self.nm_w1a.as_c_str(), self.w1a_4.as_mut_ptr(), self.w1a_4.len(), &sf4[..]),
                (self.nm_w0b.as_c_str(), self.w0b_4.as_mut_ptr(), self.w0b_4.len(), &sf4[..]),
                (self.nm_w1b.as_c_str(), self.w1b_4.as_mut_ptr(), self.w1b_4.len(), &sf4[..]),
                (self.nm_ab_in.as_c_str(), self.ab_4_in.as_mut_ptr(), self.ab_4_in.len(), &sab4[..]),
                (self.nm_c_in.as_c_str(), self.c_4_in.as_mut_ptr(), self.c_4_in.len(), &sc4[..]),
                (self.nm_ctx_in.as_c_str(), self.ctx_4_in.as_mut_ptr(), self.ctx_4_in.len(), &sctx4[..]),
                (self.nm_ui_4.as_c_str(), self.ui_4.as_mut_ptr(), self.ui_4.len(), &s1_4[..]),
                (self.nm_alpha_4.as_c_str(), self.alpha_4.as_mut_ptr(), self.alpha_4.len(), &s1_4[..]),
            ];
            let mut outs = [
                (self.nm_ab_out.as_c_str(), self.ab_out.as_mut_slice()),
                (self.nm_c_logits.as_c_str(), self.c_logits.as_mut_slice()),
            ];
            Self::run_multi_raw(self.api, self.mem_info, self.sess_ref4, &ins, &mut outs)?;
            npu_ns += t0.elapsed().as_nanos();
        }

        // 5. Pack planar [8, 128, 192] + [4, 128, 192] -> 3 interleaved RGBA16F textures (plus FP32 for verify)
        if skip_static_check {
            let (pack_a, rest) = self.out_pack.split_at_mut(OUT_HW * 4);
            let (pack_b, pack_c) = rest.split_at_mut(OUT_HW * 4);
            for i in 0..OUT_HW {
                let d = i * 4;
                pack_a[d]     = self.ab_out[i];
                pack_a[d + 1] = self.ab_out[OUT_HW + i];
                pack_a[d + 2] = self.ab_out[2 * OUT_HW + i];
                pack_a[d + 3] = self.ab_out[3 * OUT_HW + i];
                pack_b[d]     = self.ab_out[4 * OUT_HW + i];
                pack_b[d + 1] = self.ab_out[5 * OUT_HW + i];
                pack_b[d + 2] = self.ab_out[6 * OUT_HW + i];
                pack_b[d + 3] = self.ab_out[7 * OUT_HW + i];
                pack_c[d]     = self.c_logits[i];
                pack_c[d + 1] = self.c_logits[OUT_HW + i];
                pack_c[d + 2] = self.c_logits[2 * OUT_HW + i];
                pack_c[d + 3] = self.c_logits[3 * OUT_HW + i];
            }
        } else {
            let (pack_a, rest) = self.out_pack_f16.split_at_mut(OUT_HW * 4);
            let (pack_b, pack_c) = rest.split_at_mut(OUT_HW * 4);
            for i in 0..OUT_HW {
                let d = i * 4;
                pack_a[d]     = f32_to_f16(self.ab_out[i]);
                pack_a[d + 1] = f32_to_f16(self.ab_out[OUT_HW + i]);
                pack_a[d + 2] = f32_to_f16(self.ab_out[2 * OUT_HW + i]);
                pack_a[d + 3] = f32_to_f16(self.ab_out[3 * OUT_HW + i]);
                pack_b[d]     = f32_to_f16(self.ab_out[4 * OUT_HW + i]);
                pack_b[d + 1] = f32_to_f16(self.ab_out[5 * OUT_HW + i]);
                pack_b[d + 2] = f32_to_f16(self.ab_out[6 * OUT_HW + i]);
                pack_b[d + 3] = f32_to_f16(self.ab_out[7 * OUT_HW + i]);
                pack_c[d]     = f32_to_f16(self.c_logits[i]);
                pack_c[d + 1] = f32_to_f16(self.c_logits[OUT_HW + i]);
                pack_c[d + 2] = f32_to_f16(self.c_logits[2 * OUT_HW + i]);
                pack_c[d + 3] = f32_to_f16(self.c_logits[3 * OUT_HW + i]);
            }
        }

        let total_ms = t_total.elapsed().as_secs_f64() * 1000.0;
        self.last_npu_only_ms = npu_ns as f64 / 1_000_000.0;
        self.last_cpu_glue_ms = (total_ms - self.last_npu_only_ms).max(0.0);

        // Rotate 3-frame ring: m1 <- 0 <- 1 (O(1) pointer swaps, ZERO memcpy!)
        self.last_pair_a = self.prev_frame_id;
        self.last_pair_b = frame_id;
        std::mem::swap(&mut self.x_prev, &mut self.x_curr);
        std::mem::swap(&mut self.enc_m1, &mut self.enc_0);
        std::mem::swap(&mut self.enc_0, &mut self.enc_1);
        self.primed = 2;
        self.prev_gen = gen;
        self.prev_frame_id = frame_id;
        Ok(true)
    }

    pub fn process_frame(&mut self, gen: u64, frame_id: u64, bgra: &[u8], row_pitch: usize) -> Result<bool, String> {
        if gen != self.prev_gen {
            self.primed = 0;
            self.static_streak = 0;
            self.prev_gen = gen;
            self.prev_frame_id = 0;
        } else if self.primed >= 1 && frame_id <= self.prev_frame_id {
            return Ok(false);
        }
        Self::bgra_to_planar_rgb(bgra, row_pitch, &mut self.x_curr);
        self.process_planar_rgb(gen, frame_id, false)
    }

    pub fn process_raw_planar(&mut self, gen: u64, frame_id: u64, rgb_chw: &[f32]) -> Result<bool, String> {
        if gen != self.prev_gen {
            self.primed = 0;
            self.static_streak = 0;
            self.prev_gen = gen;
            self.prev_frame_id = 0;
        }
        self.x_curr.copy_from_slice(rgb_chw);
        self.process_planar_rgb(gen, frame_id, true)
    }
}

impl Drop for NpuFlowEngine {
    fn drop(&mut self) {
        unsafe {
            let rel_sess: unsafe extern "system" fn(OrtSessionPtr) = std::mem::transmute(*self.api.add(IDX_RELEASE_SESSION));
            let rel_mem: unsafe extern "system" fn(OrtMemoryInfoPtr) = std::mem::transmute(*self.api.add(IDX_RELEASE_MEMORY_INFO));
            let rel_env: unsafe extern "system" fn(OrtEnvPtr) = std::mem::transmute(*self.api.add(IDX_RELEASE_ENV));
            for s in [self.sess_enc, self.sess_coarse, self.sess_ref4] {
                if !s.is_null() { rel_sess(s); }
            }
            if !self.mem_info.is_null() { rel_mem(self.mem_info); }
            if !self.env.is_null() { rel_env(self.env); }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scene_cut_ignores_bin_boundary_dwm_flicker_but_catches_menu_cuts() {
        // Tiny 0.0027 DWM tint flicker crossing a 1/16 histogram bin boundary -> NOT a scene cut!
        assert!(!is_scene_cut(0.0027, 0.85));
        // Real fast whip pan in Death Stranding (high SAD, low histogram shift) -> NOT a scene cut!
        assert!(!is_scene_cut(0.11, 0.18));
        // Real dark menu open / scene cut -> detected immediately!
        assert!(is_scene_cut(0.045, 0.45));
        assert!(is_scene_cut(0.20, 0.10));
    }

    #[test]
    fn bilinear_up2_preserves_constant_and_linear_ramp() {
        let pool = CpuPool::new(4);
        let src = vec![0.0f32, 1.0, 2.0, 3.0]; // 1x2x2
        let mut dst = vec![0.0f32; 16];
        bilinear_up2(&pool, &src, 1, 2, 2, &mut dst);
        assert!((dst[0] - 0.0).abs() < 1e-6);
        assert!((dst[1] - 0.25).abs() < 1e-6);
        assert!((dst[2] - 0.75).abs() < 1e-6);
        assert!((dst[3] - 1.0).abs() < 1e-6);
        assert!((dst[15] - 3.0).abs() < 1e-6);
    }

    #[test]
    fn warp_feat_parallel_matches_identity_and_integer_shift() {
        let pool = CpuPool::new(4);
        let (c, h, w) = (4, 8, 12);
        let feat: Vec<f32> = (0..c * h * w).map(|i| i as f32 * 0.1).collect();
        let fx = vec![2.0f32; h * w];
        let fy = vec![-1.0f32; h * w];
        let mut out = vec![0.0f32; c * h * w];
        warp_feat_parallel(&pool, &feat, &fx, &fy, 1.0, c, h, w, &mut out);
        // At (y=3, x=4), sample (y=2, x=6)
        for ch in 0..c {
            let got = out[ch * h * w + 3 * w + 4];
            let exp = feat[ch * h * w + 2 * w + 6];
            assert!((got - exp).abs() < 1e-5, "ch={ch} got={got} exp={exp}");
        }
    }

    #[test]
    fn f32_to_f16_matches_ieee754() {
        assert_eq!(f32_to_f16(0.0), 0x0000);
        assert_eq!(f32_to_f16(-0.0), 0x8000);
        assert_eq!(f32_to_f16(1.0), 0x3C00);
        assert_eq!(f32_to_f16(-1.0), 0xBC00);
        assert_eq!(f32_to_f16(0.5), 0x3800);
        assert_eq!(f32_to_f16(-2.0), 0xC000);
        assert_eq!(f32_to_f16(65504.0), 0x7BFF);
    }

    #[test]
    fn bgra_to_planar_rgb_preserves_exact_channels() {
        let plane = ENC_H * ENC_W;
        let mut bgra = vec![0u8; plane * 4];
        for px in bgra.chunks_exact_mut(4) {
            px[0] = 30; px[1] = 110; px[2] = 210; px[3] = 255;
        }
        let mut dst = vec![0.0f32; plane * 3];
        NpuFlowEngine::bgra_to_planar_rgb(&bgra, ENC_W * 4, &mut dst);
        assert!((dst[0] - 210.0 / 255.0).abs() < 1e-6);
        assert!((dst[plane] - 110.0 / 255.0).abs() < 1e-6);
        assert!((dst[2 * plane] - 30.0 / 255.0).abs() < 1e-6);
    }
}
