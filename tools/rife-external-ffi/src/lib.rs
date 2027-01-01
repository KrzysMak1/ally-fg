//! Inactive diagnostic C ABI. Exact trusted caller owns Vulkan and receipt/current state.
#![cfg(all(
    feature = "neutral-test",
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_endian = "little"
))]
use ally_vulkan_native::{
    ExternalRifeDevice, ExternalRifeRecorder, ExternalRifeTarget, FrameExtent, OutputTiling,
    RifeInputs, RifeRecording, RIFE_FLOW_BYTES, RIFE_MASK_BYTES,
};
use ash::vk::Handle;
use ash::{vk, Device, Instance, StaticFn};
use std::{
    mem,
    panic::{catch_unwind, AssertUnwindSafe},
    ptr, slice,
    sync::atomic::{AtomicU64, Ordering},
};
const OK: i32 = 0;
const HOLD: i32 = 1;
const RECORDED_EXPIRED: i32 = 2;
#[repr(C)]
pub struct Context {
    gipa: Option<vk::PFN_vkGetInstanceProcAddr>,
    instance: vk::Instance,
    physical: vk::PhysicalDevice,
    device: vk::Device,
    queue: vk::Queue,
    family: u32,
    logical_api_version: u32,
    drm_modifier_enabled: u32,
    shader_write_without_format_enabled: u32,
    width: u32,
    height: u32,
}
#[repr(C)]
pub struct Target {
    device: vk::Device,
    queue: vk::Queue,
    image: vk::Image,
    view: vk::ImageView,
    family: u32,
    width: u32,
    height: u32,
    format: u32,
    usage: u32,
    layout: u32,
    tiling: u32,
}
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Pair {
    generation: u64,
    pair: u64,
    first: u64,
    second: u64,
    width: u32,
    height: u32,
    a_pts: u64,
    b_pts: u64,
    deadline_ns: u64,
}
#[repr(C)]
pub struct Input {
    pair: Pair,
    frame_a: *const u8,
    frame_b: *const u8,
    flow: *const u8,
    mask: *const u8,
    frame_a_bytes: usize,
    frame_b_bytes: usize,
    flow_bytes: usize,
    mask_bytes: usize,
    width: u32,
    height: u32,
}
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Ticket {
    owner_id: u64,
    serial: u64,
    command: vk::CommandBuffer,
    pair: Pair,
}
pub struct Owner {
    recorder: ExternalRifeRecorder,
    owner_id: u64,
    serial: u64,
    outstanding: Option<(Ticket, RifeRecording)>,
}
static NEXT_OWNER: AtomicU64 = AtomicU64::new(0);
fn run(f: impl FnOnce() -> i32) -> i32 {
    catch_unwind(AssertUnwindSafe(f)).unwrap_or(HOLD)
}
fn now() -> Option<u64> {
    let mut t = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) } != 0
        || t.tv_sec < 0
        || !(0..1_000_000_000).contains(&t.tv_nsec)
    {
        return None;
    }
    (t.tv_sec as u64)
        .checked_mul(1_000_000_000)?
        .checked_add(t.tv_nsec as u64)
}
fn current(pair: Pair) -> bool {
    pair.generation != 0
        && pair.pair != 0
        && pair.first != 0
        && pair.second > pair.first
        && (2..=1920).contains(&pair.width)
        && (2..=1080).contains(&pair.height)
        && pair.b_pts != u64::MAX
        && pair
            .b_pts
            .checked_sub(pair.a_pts)
            .is_some_and(|gap| (2..=250_000_000).contains(&gap))
        && now().is_some_and(|n| pair.deadline_ns > n && pair.deadline_ns - n <= 30_000_000_000)
}
// ash installs panic stubs for absent symbols. Explicitly require every core
// PFN the recorder/private allocation/destruction paths actually call first.
const INSTANCE_REQUIRED: &[&std::ffi::CStr] = &[
    c"vkGetPhysicalDeviceProperties",
    c"vkGetPhysicalDeviceFeatures",
    c"vkGetPhysicalDeviceQueueFamilyProperties",
    c"vkEnumerateDeviceExtensionProperties",
    c"vkGetPhysicalDeviceFormatProperties",
    c"vkGetPhysicalDeviceImageFormatProperties",
    c"vkGetPhysicalDeviceMemoryProperties",
    c"vkGetPhysicalDeviceFormatProperties2",
    c"vkGetDeviceProcAddr",
];
const DEVICE_REQUIRED: &[&std::ffi::CStr] = &[
    c"vkCreateBuffer",
    c"vkDestroyBuffer",
    c"vkGetBufferMemoryRequirements",
    c"vkAllocateMemory",
    c"vkFreeMemory",
    c"vkBindBufferMemory",
    c"vkCreateImage",
    c"vkDestroyImage",
    c"vkGetImageMemoryRequirements",
    c"vkBindImageMemory",
    c"vkCreateImageView",
    c"vkDestroyImageView",
    c"vkCreateSampler",
    c"vkDestroySampler",
    c"vkCreateDescriptorSetLayout",
    c"vkDestroyDescriptorSetLayout",
    c"vkCreateDescriptorPool",
    c"vkDestroyDescriptorPool",
    c"vkAllocateDescriptorSets",
    c"vkUpdateDescriptorSets",
    c"vkCreatePipelineLayout",
    c"vkDestroyPipelineLayout",
    c"vkCreateShaderModule",
    c"vkDestroyShaderModule",
    c"vkCreateComputePipelines",
    c"vkDestroyPipeline",
    c"vkMapMemory",
    c"vkUnmapMemory",
    c"vkCmdPipelineBarrier",
    c"vkCmdCopyBufferToImage",
    c"vkCmdBindPipeline",
    c"vkCmdBindDescriptorSets",
    c"vkCmdDispatch",
];
unsafe fn dispatch(c: &Context) -> Option<(Instance, Device)> {
    let gipa = c.gipa?;
    if c.instance.is_null()
        || c.physical.is_null()
        || c.device.is_null()
        || c.queue.is_null()
        || c.logical_api_version < vk::API_VERSION_1_3
        || c.shader_write_without_format_enabled != 1
        || c.drm_modifier_enabled > 1
    {
        return None;
    }
    for &name in INSTANCE_REQUIRED {
        gipa(c.instance, name.as_ptr())?;
    }
    let gdpa: vk::PFN_vkGetDeviceProcAddr =
        mem::transmute(gipa(c.instance, c"vkGetDeviceProcAddr".as_ptr())?);
    for &name in DEVICE_REQUIRED {
        gdpa(c.device, name.as_ptr())?;
    }
    Some((
        Instance::load(
            &StaticFn {
                get_instance_proc_addr: gipa,
            },
            c.instance,
        ),
        Device::load_with(|n| mem::transmute(gdpa(c.device, n.as_ptr())), c.device),
    ))
}
fn aligned<T>(p: *const T) -> bool {
    !p.is_null() && p.is_aligned()
}
/// All foreign pointers valid/aligned, unique mutable outputs, disjoint from
/// input buffers/owner, all actual Vulkan handles, commands and loader live.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_create(
    c: *const Context,
    shader: *const u32,
    words: usize,
    out: *mut *mut Owner,
) -> i32 {
    run(|| {
        if !aligned(out)
            || !(*out).is_null()
            || !aligned(c)
            || !aligned(shader)
            || !(5..=262_144).contains(&words)
        {
            return HOLD;
        }
        let c = &*c;
        let Ok(extent) = FrameExtent::new(c.width, c.height) else {
            return HOLD;
        };
        if c.width < 2 || c.height < 2 {
            return HOLD;
        }
        let Some((i, d)) = dispatch(c) else {
            return HOLD;
        };
        let owner_id = loop {
            let old = NEXT_OWNER.load(Ordering::Relaxed);
            let Some(next) = old.checked_add(1) else {
                return HOLD;
            };
            if NEXT_OWNER
                .compare_exchange_weak(old, next, Ordering::Relaxed, Ordering::Relaxed)
                .is_ok()
            {
                break next;
            }
        };
        let ctx = ExternalRifeDevice {
            instance: &i,
            physical: c.physical,
            device: &d,
            queue: c.queue,
            family: c.family,
            logical_api_version: c.logical_api_version,
            drm_modifier_enabled: c.drm_modifier_enabled == 1,
            shader_write_without_format_enabled: true,
        };
        let Ok(recorder) =
            ExternalRifeRecorder::new(ctx, slice::from_raw_parts(shader, words), extent)
        else {
            return HOLD;
        };
        *out = Box::into_raw(Box::new(Owner {
            recorder,
            owner_id,
            serial: 0,
            outstanding: None,
        }));
        OK
    })
}
/// Only exact externally receipt/current-verified source, caller-owned begun
/// command. No queue submit/wait; copies consumed input bytes synchronously.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_record(
    owner: *mut Owner,
    cmd: vk::CommandBuffer,
    target: *const Target,
    input: *const Input,
    expected: *const Pair,
    out: *mut Ticket,
) -> i32 {
    run(|| {
        if !aligned(owner)
            || !aligned(target)
            || !aligned(input)
            || !aligned(expected)
            || !aligned(out)
        {
            return HOLD;
        }
        let o = &mut *owner;
        let t = &*target;
        let i = &*input;
        let e = *expected;
        if o.outstanding.is_some() || i.pair != e || !current(e) || cmd.is_null() {
            return HOLD;
        }
        let Ok(extent) = FrameExtent::new(i.width, i.height) else {
            return HOLD;
        };
        if i.width < 2
            || i.height < 2
            || i.width != e.width
            || i.height != e.height
            || i.width != t.width
            || i.height != t.height
            || i.frame_a_bytes != extent.bytes()
            || i.frame_b_bytes != extent.bytes()
            || i.flow_bytes != RIFE_FLOW_BYTES
            || i.mask_bytes != RIFE_MASK_BYTES
            || [i.frame_a, i.frame_b, i.flow, i.mask]
                .iter()
                .any(|p| p.is_null())
        {
            return HOLD;
        }
        let Some(serial) = o.serial.checked_add(1) else {
            return HOLD;
        };
        let tiling = match t.tiling {
            0 => OutputTiling::Optimal,
            1 => OutputTiling::DrmLinear,
            _ => return HOLD,
        };
        let target = ExternalRifeTarget {
            device: t.device,
            queue: t.queue,
            family: t.family,
            image: t.image,
            view: t.view,
            extent: vk::Extent3D {
                width: t.width,
                height: t.height,
                depth: 1,
            },
            format: vk::Format::from_raw(t.format as i32),
            usage: vk::ImageUsageFlags::from_raw(t.usage),
            layout: vk::ImageLayout::from_raw(t.layout as i32),
            tiling,
        };
        let input = RifeInputs {
            frame_a: slice::from_raw_parts(i.frame_a, i.frame_a_bytes),
            frame_b: slice::from_raw_parts(i.frame_b, i.frame_b_bytes),
            flow: slice::from_raw_parts(i.flow, i.flow_bytes),
            mask: slice::from_raw_parts(i.mask, i.mask_bytes),
        };
        let Ok(recording) = o.recorder.record(cmd, target, extent, input) else {
            return HOLD;
        };
        let ticket = Ticket {
            owner_id: o.owner_id,
            serial,
            command: cmd,
            pair: e,
        };
        o.serial = serial;
        o.outstanding = Some((ticket, recording));
        ptr::write(out, ticket);
        if !current(e) {
            RECORDED_EXPIRED
        } else {
            OK
        }
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_outstanding(
    owner: *const Owner,
    out: *mut Ticket,
) -> i32 {
    run(|| {
        if !aligned(owner) || !aligned(out) {
            return HOLD;
        }
        let Some((t, _)) = (*owner).outstanding else {
            return HOLD;
        };
        ptr::write(out, t);
        OK
    })
}
/// Caller MUST prove actual completion (or never submitted) AND reset/free/
/// definitive discard so the recording cannot be resubmitted.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_retire(
    owner: *mut Owner,
    ticket: *const Ticket,
) -> i32 {
    run(|| {
        if !aligned(owner) || !aligned(ticket) {
            return HOLD;
        }
        let o = &mut *owner;
        let Some((t, r)) = o.outstanding else {
            return HOLD;
        };
        if *ticket != t || o.recorder.retire(r).is_err() {
            return HOLD;
        }
        o.outstanding = None;
        OK
    })
}
/// Refuse normal destruction while still recorded/pending. Keep sole owner.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_destroy(owner: *mut *mut Owner) -> i32 {
    run(|| {
        if !aligned(owner)
            || !aligned(*owner)
            || (**owner).outstanding.is_some()
            || (**owner).recorder.outstanding().is_some()
        {
            return HOLD;
        }
        let p = *owner;
        *owner = ptr::null_mut();
        drop(Box::from_raw(p));
        OK
    })
}
/// Explicit terminal quarantine: leak the entire still-outstanding owner
/// without any Vulkan calls. Caller must quarantine device/target/loader.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_external_quarantine(owner: *mut *mut Owner) -> i32 {
    run(|| {
        if !aligned(owner)
            || !aligned(*owner)
            || ((**owner).outstanding.is_none() && (**owner).recorder.outstanding().is_none())
        {
            return HOLD;
        }
        *owner = ptr::null_mut();
        OK
    })
}
