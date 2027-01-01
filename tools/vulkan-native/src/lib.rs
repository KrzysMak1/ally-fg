//! Synchronous, bounded offscreen shader passes.
use ash::{vk::*, Device, Entry, Instance};
use std::error::Error;
mod rife;
pub use rife::*;
mod external_rife;
pub use external_rife::*;

pub type Result<T> = std::result::Result<T, Box<dyn Error>>;
pub const WIDTH: u32 = 768;
pub const HEIGHT: u32 = 512;
pub const BYTES: usize = (WIDTH * HEIGHT * 4) as usize;
const FORMAT: Format = Format::B8G8R8A8_UNORM;
const EXTENT: Extent3D = Extent3D {
    width: WIDTH,
    height: HEIGHT,
    depth: 1,
};
const RANGE: ImageSubresourceRange = ImageSubresourceRange {
    aspect_mask: ImageAspectFlags::COLOR,
    base_mip_level: 0,
    level_count: 1,
    base_array_layer: 0,
    layer_count: 1,
};

#[derive(Clone, Copy)]
pub enum Frame {
    A,
    B,
}

pub const DOWN_BYTES: usize = 384 * 256 * 4;
pub const MOTION_BYTES: usize = 192 * 128 * 8;
const HALF: Format = Format::R16G16B16A16_SFLOAT;

#[derive(Clone, Copy)]
struct Spec {
    extent: Extent3D,
    format: Format,
    size: usize,
}
const FULL: Spec = Spec {
    extent: EXTENT,
    format: FORMAT,
    size: BYTES,
};
const DOWN: Spec = Spec {
    extent: Extent3D {
        width: 384,
        height: 256,
        depth: 1,
    },
    format: FORMAT,
    size: DOWN_BYTES,
};
const MOTION: Spec = Spec {
    extent: Extent3D {
        width: 192,
        height: 128,
        depth: 1,
    },
    format: HALF,
    size: MOTION_BYTES,
};

/// Immutable source geometry. Rebuild the pass when geometry changes.
#[derive(Clone, Copy)]
pub struct FrameExtent(Spec);
impl FrameExtent {
    pub fn new(width: u32, height: u32) -> Result<Self> {
        if !(1..=1920).contains(&width) || !(1..=1080).contains(&height) {
            return Err("frame extent outside 1..=1920 by 1..=1080".into());
        }
        let size = (width as usize)
            .checked_mul(height as usize)
            .and_then(|n| n.checked_mul(4))
            .ok_or("frame size overflow")?;
        Ok(Self(Spec {
            extent: Extent3D {
                width,
                height,
                depth: 1,
            },
            format: FORMAT,
            size,
        }))
    }
    pub fn bytes(self) -> usize {
        self.0.size
    }
}
pub struct CopyPass(Pass);
impl CopyPass {
    /// # Safety
    /// Use validated vs_main and ps_copy from tools/vulkan-shaders.
    pub unsafe fn new(vertex: &[u32], fragment: &[u32]) -> Result<Self> {
        Self::with_extent(vertex, fragment, FrameExtent(FULL))
    }
    /// # Safety
    /// Same trusted shader requirements as [Self::new].
    pub unsafe fn with_extent(
        vertex: &[u32],
        fragment: &[u32],
        extent: FrameExtent,
    ) -> Result<Self> {
        Ok(Self(Pass::new(
            vertex,
            fragment,
            c"ps_copy",
            &[extent.0, extent.0],
            extent.0,
        )?))
    }
    pub fn render(&mut self, a: &[u8], b: &[u8], frame: Frame) -> Result<Vec<u8>> {
        self.0.render(
            &[a, b],
            match frame {
                Frame::A => 2,
                Frame::B => 1,
            },
            None,
        )
    }
}

pub struct DownscalePass(Pass);
impl DownscalePass {
    /// # Safety
    /// Use validated vs_main and ps_downscale from tools/vulkan-shaders.
    pub unsafe fn new(vertex: &[u32], fragment: &[u32]) -> Result<Self> {
        Self::with_extent(vertex, fragment, FrameExtent(FULL))
    }
    /// # Safety
    /// Same trusted shader requirements as [Self::new].
    pub unsafe fn with_extent(
        vertex: &[u32],
        fragment: &[u32],
        extent: FrameExtent,
    ) -> Result<Self> {
        Ok(Self(Pass::new(
            vertex,
            fragment,
            c"ps_downscale",
            &[extent.0],
            DOWN,
        )?))
    }
    pub fn render(&mut self, frame: &[u8]) -> Result<Vec<u8>> {
        self.0.render(&[frame], 0, None)
    }
}

#[derive(Clone, Copy)]
pub enum MotionMode {
    Extrapolate,
    Interpolate,
}

/// Tightly packed BGRA8 frames and little-endian RGBA16F model outputs.
/// Each model texture has 192x128 texels. No optical flow is estimated here.
#[derive(Clone, Copy)]
pub struct MotionInputs<'a> {
    pub frame_a: &'a [u8],
    pub frame_b: &'a [u8],
    pub flow_a: &'a [u8],
    pub flow_b: &'a [u8],
    pub logits: &'a [u8],
    pub down_a: &'a [u8],
    pub down_b: &'a [u8],
}
impl MotionInputs<'_> {
    pub fn validate(&self, phase: f32) -> Result<()> {
        self.validate_for(FrameExtent(FULL), phase)
    }
    pub fn validate_for(&self, extent: FrameExtent, phase: f32) -> Result<()> {
        if !(0.0..=1.0).contains(&phase) {
            return Err("phase must be finite and in [0,1]".into());
        }
        if self.frame_a.len() != extent.bytes()
            || self.frame_b.len() != extent.bytes()
            || self.down_a.len() != DOWN_BYTES
            || self.down_b.len() != DOWN_BYTES
        {
            return Err("expected two source-sized and two 384x256 BGRA8 frames".into());
        }
        for (name, data) in [
            ("flow A", self.flow_a),
            ("flow B", self.flow_b),
            ("logits", self.logits),
        ] {
            if data.len() != MOTION_BYTES {
                return Err(format!("{name}: expected {MOTION_BYTES} bytes").into());
            }
            if data.as_chunks::<2>().0.iter().any(|v| v[1] & 0x7c == 0x7c) {
                return Err(format!("{name}: nonfinite binary16 lane").into());
            }
        }
        Ok(())
    }
}
pub struct MotionPass {
    pass: Pass,
    mode: MotionMode,
}
impl MotionPass {
    /// # Safety
    /// Use validated vs_main and the matching ps_extrap or ps_dualpyr_4tap
    /// from tools/vulkan-shaders, with the original descriptor and Params ABI.
    pub unsafe fn new(vertex: &[u32], fragment: &[u32], mode: MotionMode) -> Result<Self> {
        Self::with_extent(vertex, fragment, mode, FrameExtent(FULL))
    }
    /// # Safety
    /// Same trusted shader requirements as [Self::new].
    pub unsafe fn with_extent(
        vertex: &[u32],
        fragment: &[u32],
        mode: MotionMode,
        extent: FrameExtent,
    ) -> Result<Self> {
        let entry = match mode {
            MotionMode::Extrapolate => c"ps_extrap",
            MotionMode::Interpolate => c"ps_dualpyr_4tap",
        };
        let pass = Pass::new(
            vertex,
            fragment,
            entry,
            &[extent.0, extent.0, MOTION, MOTION, MOTION, DOWN, DOWN],
            extent.0,
        )?;
        Ok(Self { pass, mode })
    }
    pub fn render(&mut self, input: MotionInputs<'_>, phase: f32) -> Result<Vec<u8>> {
        input.validate_for(self.pass.source, phase)?;
        let mode = match self.mode {
            MotionMode::Extrapolate => 3,
            MotionMode::Interpolate => 0,
        };
        // Original bindings 5 and 6 are B then A.
        self.pass.render(
            &[
                input.frame_a,
                input.frame_b,
                input.flow_a,
                input.flow_b,
                input.logits,
                input.down_b,
                input.down_a,
            ],
            mode,
            Some(phase),
        )
    }
}
struct Loader {
    instance: Instance,
    _entry: Entry,
}
impl Drop for Loader {
    fn drop(&mut self) {
        unsafe { self.instance.destroy_instance(None) }
    }
}

type Cleanup = Box<dyn FnOnce(&Device)>;
// Reverse creation order also handles partial initialization. Allocations
// are released last so no bound object can outlive its memory.
struct Gpu {
    device: Device,
    loader: Option<Loader>,
    pending: bool,
    queue: Queue,
    family: u32,
    memory: PhysicalDeviceMemoryProperties,
    cleanup: Vec<Cleanup>,
    allocations: Vec<DeviceMemory>,
}
impl Drop for Gpu {
    fn drop(&mut self) {
        unsafe {
            // Failed owned submissions/waits or a caller-owned recording may
            // leave work outstanding. Never free in-flight resources.
            if self.pending {
                // External recorders never wait on their caller's device.
                // Unknown command retirement quarantines private resources.
                if self.loader.is_none() {
                    return;
                }
                match self.device.device_wait_idle() {
                    Ok(()) | Err(ash::vk::Result::ERROR_DEVICE_LOST) => {}
                    Err(_) => {
                        // Completion is unknown. Keep the loader and raw Vulkan
                        // handles alive rather than destroying live resources.
                        std::mem::forget(self.loader.take());
                        return;
                    }
                }
            }
            while let Some(f) = self.cleanup.pop() {
                f(&self.device)
            }
            for m in self.allocations.drain(..) {
                self.device.free_memory(m, None)
            }
            if self.loader.is_some() {
                self.device.destroy_device(None)
            }
        }
    }
}
#[derive(Clone, Copy)]
struct Host {
    buffer: Buffer,
    memory: DeviceMemory,
    size: usize,
}
struct Texture {
    extent: Extent3D,
    image: Image,
    view: ImageView,
}
impl Gpu {
    unsafe fn open(specs: &[Spec], output: Spec) -> Result<Self> {
        let motion = specs.iter().any(|s| s.format == HALF);
        let entry = Entry::load()?;
        if entry
            .try_enumerate_instance_version()?
            .unwrap_or(API_VERSION_1_0)
            < API_VERSION_1_3
        {
            return Err("Vulkan 1.3 loader required".into());
        }
        let app = ApplicationInfo::default().api_version(API_VERSION_1_3);
        let instance =
            entry.create_instance(&InstanceCreateInfo::default().application_info(&app), None)?;
        let loader = Loader {
            instance,
            _entry: entry,
        };
        let i = &loader.instance;
        for p in i.enumerate_physical_devices()? {
            if i.get_physical_device_properties(p).api_version < API_VERSION_1_3 {
                continue;
            }
            let mut features = PhysicalDeviceVulkan13Features::default();
            i.get_physical_device_features2(
                p,
                &mut PhysicalDeviceFeatures2::default().push_next(&mut features),
            );
            if features.dynamic_rendering == FALSE {
                continue;
            }
            let required = FormatFeatureFlags::SAMPLED_IMAGE_FILTER_LINEAR
                | FormatFeatureFlags::SAMPLED_IMAGE
                | FormatFeatureFlags::COLOR_ATTACHMENT
                | FormatFeatureFlags::TRANSFER_SRC
                | FormatFeatureFlags::TRANSFER_DST;
            if !i
                .get_physical_device_format_properties(p, FORMAT)
                .optimal_tiling_features
                .contains(required)
            {
                continue;
            }
            if motion
                && !i
                    .get_physical_device_format_properties(p, HALF)
                    .optimal_tiling_features
                    .contains(
                        FormatFeatureFlags::TRANSFER_DST
                            | FormatFeatureFlags::SAMPLED_IMAGE
                            | FormatFeatureFlags::SAMPLED_IMAGE_FILTER_LINEAR,
                    )
            {
                continue;
            }
            // RIFE fields use texelFetch. Only native frames and DualPyr
            // half-float textures need linear filtering.
            if specs.iter().any(|s| {
                !i.get_physical_device_format_properties(p, s.format)
                    .optimal_tiling_features
                    .contains(FormatFeatureFlags::TRANSFER_DST | FormatFeatureFlags::SAMPLED_IMAGE)
            }) {
                continue;
            }
            let limits = i.get_physical_device_properties(p).limits;
            let w = output.extent.width;
            let h = output.extent.height;
            if w > limits.max_framebuffer_width
                || h > limits.max_framebuffer_height
                || w > limits.max_viewport_dimensions[0]
                || h > limits.max_viewport_dimensions[1]
            {
                continue;
            }
            let supported = |spec: Spec, usage| {
                i.get_physical_device_image_format_properties(
                    p,
                    spec.format,
                    ImageType::TYPE_2D,
                    ImageTiling::OPTIMAL,
                    usage,
                    ImageCreateFlags::empty(),
                )
                .is_ok_and(|props| {
                    props.max_extent.width >= spec.extent.width
                        && props.max_extent.height >= spec.extent.height
                        && props.sample_counts.contains(SampleCountFlags::TYPE_1)
                })
            };
            if !supported(
                output,
                ImageUsageFlags::COLOR_ATTACHMENT | ImageUsageFlags::TRANSFER_SRC,
            ) || specs
                .iter()
                .any(|&s| !supported(s, ImageUsageFlags::SAMPLED | ImageUsageFlags::TRANSFER_DST))
            {
                continue;
            }
            let Some(index) = i
                .get_physical_device_queue_family_properties(p)
                .iter()
                .position(|q| q.queue_flags.contains(QueueFlags::GRAPHICS))
            else {
                continue;
            };
            let family = index as u32;
            let queues = [DeviceQueueCreateInfo::default()
                .queue_family_index(family)
                .queue_priorities(&[1.])];
            let mut enabled = PhysicalDeviceVulkan13Features::default().dynamic_rendering(true);
            let device = i.create_device(
                p,
                &DeviceCreateInfo::default()
                    .queue_create_infos(&queues)
                    .push_next(&mut enabled),
                None,
            )?;
            return Ok(Self {
                queue: device.get_device_queue(family, 0),
                family,
                memory: i.get_physical_device_memory_properties(p),
                device,
                loader: Some(loader),
                pending: false,
                cleanup: vec![],
                allocations: vec![],
            });
        }
        Err(if motion {
            "no Vulkan 1.3 graphics queue with dynamic rendering, BGRA8 and filtered RGBA16F"
        } else {
            "no Vulkan 1.3 graphics queue with dynamic rendering and BGRA8 support"
        }
        .into())
    }
    unsafe fn alloc(
        &mut self,
        r: MemoryRequirements,
        flags: MemoryPropertyFlags,
    ) -> Result<DeviceMemory> {
        let index = (0..self.memory.memory_type_count)
            .find(|&n| {
                r.memory_type_bits & (1 << n) != 0
                    && self.memory.memory_types[n as usize]
                        .property_flags
                        .contains(flags)
            })
            .ok_or_else(|| format!("no compatible memory for {flags:?}"))?;
        let m = self.device.allocate_memory(
            &MemoryAllocateInfo::default()
                .allocation_size(r.size)
                .memory_type_index(index),
            None,
        )?;
        self.allocations.push(m);
        Ok(m)
    }
    unsafe fn host(&mut self, size: usize, usage: BufferUsageFlags) -> Result<Host> {
        let buffer = self.device.create_buffer(
            &BufferCreateInfo::default().size(size as u64).usage(usage),
            None,
        )?;
        self.cleanup
            .push(Box::new(move |d| d.destroy_buffer(buffer, None)));
        let memory = self.alloc(
            self.device.get_buffer_memory_requirements(buffer),
            MemoryPropertyFlags::HOST_VISIBLE | MemoryPropertyFlags::HOST_COHERENT,
        )?;
        self.device.bind_buffer_memory(buffer, memory, 0)?;
        Ok(Host {
            buffer,
            memory,
            size,
        })
    }
    unsafe fn texture(&mut self, spec: Spec, usage: ImageUsageFlags) -> Result<Texture> {
        let image = self.device.create_image(
            &ImageCreateInfo::default()
                .image_type(ImageType::TYPE_2D)
                .format(spec.format)
                .extent(spec.extent)
                .mip_levels(1)
                .array_layers(1)
                .samples(SampleCountFlags::TYPE_1)
                .usage(usage),
            None,
        )?;
        self.cleanup
            .push(Box::new(move |d| d.destroy_image(image, None)));
        let m = self.alloc(
            self.device.get_image_memory_requirements(image),
            MemoryPropertyFlags::DEVICE_LOCAL,
        )?;
        self.device.bind_image_memory(image, m, 0)?;
        let view = self.device.create_image_view(
            &ImageViewCreateInfo::default()
                .image(image)
                .view_type(ImageViewType::TYPE_2D)
                .format(spec.format)
                .subresource_range(RANGE),
            None,
        )?;
        self.cleanup
            .push(Box::new(move |d| d.destroy_image_view(view, None)));
        Ok(Texture {
            extent: spec.extent,
            image,
            view,
        })
    }
    unsafe fn shader(&mut self, code: &[u32]) -> Result<ShaderModule> {
        let module = self
            .device
            .create_shader_module(&ShaderModuleCreateInfo::default().code(code), None)?;
        self.cleanup
            .push(Box::new(move |d| d.destroy_shader_module(module, None)));
        Ok(module)
    }
}

struct Pass {
    source: FrameExtent,
    fence: Fence,
    gpu: Gpu,
    uploads: Vec<Host>,
    params: Option<Host>,
    readback: Host,
    cmd: CommandBuffer,
}
impl Pass {
    unsafe fn new(
        vertex: &[u32],
        fragment: &[u32],
        entry: &std::ffi::CStr,
        specs: &[Spec],
        output: Spec,
    ) -> Result<Self> {
        let mut g = Gpu::open(specs, output)?;
        let mut inputs = Vec::new();
        let mut uploads = Vec::new();
        for &spec in specs {
            uploads.push(g.host(spec.size, BufferUsageFlags::TRANSFER_SRC)?);
            inputs.push(g.texture(
                spec,
                ImageUsageFlags::TRANSFER_DST | ImageUsageFlags::SAMPLED,
            )?);
        }
        // RIFE has no binding 8. All original HLSL passes retain their layout.
        let params = if entry == c"main" {
            None
        } else {
            Some(g.host(320, BufferUsageFlags::UNIFORM_BUFFER)?)
        };
        let readback = g.host(output.size, BufferUsageFlags::TRANSFER_DST)?;
        let target = g.texture(
            output,
            ImageUsageFlags::COLOR_ATTACHMENT | ImageUsageFlags::TRANSFER_SRC,
        )?;
        let vs = g.shader(vertex)?;
        let fs = g.shader(fragment)?;
        let d = &g.device;
        let clamp = SamplerAddressMode::CLAMP_TO_EDGE;
        let sampler = d.create_sampler(
            &SamplerCreateInfo::default()
                .mag_filter(Filter::LINEAR)
                .min_filter(Filter::LINEAR)
                .address_mode_u(clamp)
                .address_mode_v(clamp)
                .address_mode_w(clamp),
            None,
        )?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_sampler(sampler, None)));
        let sampled = DescriptorType::SAMPLED_IMAGE;
        let uniform = DescriptorType::UNIFORM_BUFFER;
        let count = inputs.len() as u32;
        let bindings: Vec<_> = (0..count)
            .map(|n| (n, sampled))
            .chain([(7, DescriptorType::SAMPLER)])
            .chain(params.map(|_| (8, uniform)))
            .map(|(binding, ty)| {
                DescriptorSetLayoutBinding::default()
                    .binding(binding)
                    .descriptor_type(ty)
                    .descriptor_count(1)
                    .stage_flags(ShaderStageFlags::FRAGMENT)
            })
            .collect();
        let layout = d.create_descriptor_set_layout(
            &DescriptorSetLayoutCreateInfo::default().bindings(&bindings),
            None,
        )?;
        g.cleanup.push(Box::new(move |d| {
            d.destroy_descriptor_set_layout(layout, None)
        }));
        let sizes = [(sampled, count), (DescriptorType::SAMPLER, 1), (uniform, 1)].map(
            |(ty, descriptor_count)| DescriptorPoolSize {
                ty,
                descriptor_count,
            },
        );
        let pool = d.create_descriptor_pool(
            &DescriptorPoolCreateInfo::default()
                .max_sets(1)
                .pool_sizes(&sizes[..2 + usize::from(params.is_some())]),
            None,
        )?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_descriptor_pool(pool, None)));
        let set = d.allocate_descriptor_sets(
            &DescriptorSetAllocateInfo::default()
                .descriptor_pool(pool)
                .set_layouts(&[layout]),
        )?[0];
        let infos: Vec<_> = inputs
            .iter()
            .map(|t| {
                [DescriptorImageInfo::default()
                    .image_view(t.view)
                    .image_layout(ImageLayout::SHADER_READ_ONLY_OPTIMAL)]
            })
            .collect();
        let si = [DescriptorImageInfo::default().sampler(sampler)];
        let bi = params.map(|params| {
            [DescriptorBufferInfo::default()
                .buffer(params.buffer)
                .range(320)]
        });
        let writes: Vec<_> = bindings
            .iter()
            .map(|v| {
                let write = WriteDescriptorSet::default()
                    .dst_set(set)
                    .dst_binding(v.binding)
                    .descriptor_type(v.descriptor_type);
                match v.binding {
                    7 => write.image_info(&si),
                    8 => write.buffer_info(bi.as_ref().expect("binding 8 requires Params")),
                    n => write.image_info(&infos[n as usize]),
                }
            })
            .collect();
        d.update_descriptor_sets(&writes, &[]);
        let pl = d.create_pipeline_layout(
            &PipelineLayoutCreateInfo::default().set_layouts(&[layout]),
            None,
        )?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_pipeline_layout(pl, None)));
        let stages = [
            PipelineShaderStageCreateInfo::default()
                .stage(ShaderStageFlags::VERTEX)
                .module(vs)
                .name(c"vs_main"),
            PipelineShaderStageCreateInfo::default()
                .stage(ShaderStageFlags::FRAGMENT)
                .module(fs)
                .name(entry),
        ];
        let rect = Rect2D::default().extent(Extent2D {
            width: output.extent.width,
            height: output.extent.height,
        });
        let vp = [Viewport::default()
            .width(output.extent.width as f32)
            .height(output.extent.height as f32)
            .max_depth(1.)];
        let mut rendering =
            PipelineRenderingCreateInfo::default().color_attachment_formats(&[FORMAT]);
        let pipe = match d.create_graphics_pipelines(
            PipelineCache::null(),
            &[GraphicsPipelineCreateInfo::default()
                .layout(pl)
                .push_next(&mut rendering)
                .stages(&stages)
                .vertex_input_state(&PipelineVertexInputStateCreateInfo::default())
                .input_assembly_state(
                    &PipelineInputAssemblyStateCreateInfo::default()
                        .topology(PrimitiveTopology::TRIANGLE_LIST),
                )
                .viewport_state(
                    &PipelineViewportStateCreateInfo::default()
                        .viewports(&vp)
                        .scissors(&[rect]),
                )
                .rasterization_state(
                    &PipelineRasterizationStateCreateInfo::default().line_width(1.),
                )
                .multisample_state(
                    &PipelineMultisampleStateCreateInfo::default()
                        .rasterization_samples(SampleCountFlags::TYPE_1),
                )
                .color_blend_state(
                    &PipelineColorBlendStateCreateInfo::default()
                        .attachments(&[PipelineColorBlendAttachmentState::default()
                            .color_write_mask(ColorComponentFlags::RGBA)]),
                )],
            None,
        ) {
            Ok(p) => p[0],
            Err((partial, e)) => {
                for p in partial {
                    d.destroy_pipeline(p, None)
                }
                return Err(e.into());
            }
        };
        g.cleanup
            .push(Box::new(move |d| d.destroy_pipeline(pipe, None)));
        let commands = d.create_command_pool(
            &CommandPoolCreateInfo::default().queue_family_index(g.family),
            None,
        )?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_command_pool(commands, None)));
        let cmd = d.allocate_command_buffers(
            &CommandBufferAllocateInfo::default()
                .command_pool(commands)
                .command_buffer_count(1),
        )?[0];
        d.begin_command_buffer(cmd, &CommandBufferBeginInfo::default())?;
        // Every submission finishes before the next and overwrites all images.
        let transition = |image, (old, src, from), (new, dst, to)| {
            let barrier = ImageMemoryBarrier::default()
                .image(image)
                .subresource_range(RANGE)
                .old_layout(old)
                .new_layout(new)
                .src_access_mask(src)
                .dst_access_mask(dst)
                .src_queue_family_index(QUEUE_FAMILY_IGNORED)
                .dst_queue_family_index(QUEUE_FAMILY_IGNORED);
            d.cmd_pipeline_barrier(
                cmd,
                from,
                to,
                DependencyFlags::empty(),
                &[],
                &[],
                &[barrier],
            );
        };
        use AccessFlags as A;
        use ImageLayout as L;
        use PipelineStageFlags as P;
        let initial = (L::UNDEFINED, A::empty(), P::TOP_OF_PIPE);
        let upload = (L::TRANSFER_DST_OPTIMAL, A::TRANSFER_WRITE, P::TRANSFER);
        let color = (
            L::COLOR_ATTACHMENT_OPTIMAL,
            A::COLOR_ATTACHMENT_WRITE,
            P::COLOR_ATTACHMENT_OUTPUT,
        );
        let region = [BufferImageCopy::default()
            .image_extent(output.extent)
            .image_subresource(
                ImageSubresourceLayers::default()
                    .aspect_mask(ImageAspectFlags::COLOR)
                    .layer_count(1),
            )];
        for (src, t) in uploads.iter().zip(inputs) {
            transition(t.image, initial, upload);
            d.cmd_copy_buffer_to_image(
                cmd,
                src.buffer,
                t.image,
                upload.0,
                &[region[0].image_extent(t.extent)],
            );
            transition(
                t.image,
                upload,
                (
                    L::SHADER_READ_ONLY_OPTIMAL,
                    A::SHADER_READ,
                    P::FRAGMENT_SHADER,
                ),
            );
        }
        transition(target.image, initial, color);
        let attachments = [RenderingAttachmentInfo::default()
            .image_view(target.view)
            .image_layout(color.0)
            .load_op(AttachmentLoadOp::CLEAR)
            .store_op(AttachmentStoreOp::STORE)];
        d.cmd_begin_rendering(
            cmd,
            &RenderingInfo::default()
                .render_area(rect)
                .layer_count(1)
                .color_attachments(&attachments),
        );
        d.cmd_bind_pipeline(cmd, PipelineBindPoint::GRAPHICS, pipe);
        d.cmd_bind_descriptor_sets(cmd, PipelineBindPoint::GRAPHICS, pl, 0, &[set], &[]);
        d.cmd_draw(cmd, 3, 1, 0, 0);
        d.cmd_end_rendering(cmd);
        transition(
            target.image,
            color,
            (L::TRANSFER_SRC_OPTIMAL, A::TRANSFER_READ, P::TRANSFER),
        );
        d.cmd_copy_image_to_buffer(
            cmd,
            target.image,
            L::TRANSFER_SRC_OPTIMAL,
            readback.buffer,
            &region,
        );
        d.cmd_pipeline_barrier(
            cmd,
            P::TRANSFER,
            P::HOST,
            DependencyFlags::empty(),
            &[MemoryBarrier::default()
                .src_access_mask(A::TRANSFER_WRITE)
                .dst_access_mask(A::HOST_READ)],
            &[],
            &[],
        );
        d.end_command_buffer(cmd)?;
        let fence = d.create_fence(&FenceCreateInfo::default(), None)?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_fence(fence, None)));
        Ok(Self {
            gpu: g,
            source: FrameExtent(specs[0]),
            uploads,
            params,
            readback,
            cmd,
            fence,
        })
    }
    fn render(&mut self, data: &[&[u8]], mode: i32, phase: Option<f32>) -> Result<Vec<u8>> {
        if self.gpu.pending {
            return Err("previous submission failed; recreate pass".into());
        }
        if data.len() != self.uploads.len()
            || self
                .uploads
                .iter()
                .zip(data)
                .any(|(buf, bytes)| buf.size != bytes.len())
        {
            return Err("invalid input texture count or byte length".into());
        }
        let mut params = [0u8; 320];
        params[..4].copy_from_slice(&(self.source.0.extent.width as f32).to_ne_bytes());
        params[4..8].copy_from_slice(&(self.source.0.extent.height as f32).to_ne_bytes());
        params[8..12].copy_from_slice(&mode.to_le_bytes());
        if let Some(alpha) = phase {
            params[24..28].copy_from_slice(&alpha.to_le_bytes());
            params[44..48].copy_from_slice(&2i32.to_le_bytes());
        }
        let d = &self.gpu.device;
        let mut out = vec![0u8; self.readback.size];
        // Exclusive access and queue completion prevent host/device races.
        // Coherent memory requires no explicit flush or invalidate.
        unsafe {
            for (buf, data) in self
                .uploads
                .iter()
                .zip(data.iter().copied())
                .chain(self.params.as_ref().map(|buf| (buf, &params[..])))
            {
                let ptr = d.map_memory(buf.memory, 0, buf.size as u64, MemoryMapFlags::empty())?;
                std::ptr::copy_nonoverlapping(data.as_ptr(), ptr.cast(), buf.size);
                d.unmap_memory(buf.memory);
            }
            d.reset_fences(&[self.fence])?;
            self.gpu.pending = true;
            d.queue_submit(
                self.gpu.queue,
                &[SubmitInfo::default().command_buffers(&[self.cmd])],
                self.fence,
            )?;
            // On timeout the pass stays poisoned. Only Drop may drain outstanding work.
            complete(
                &mut self.gpu.pending,
                d.wait_for_fences(&[self.fence], true, 5_000_000_000),
            )?;
            let m = self.readback.memory;
            let ptr = d.map_memory(m, 0, out.len() as u64, MemoryMapFlags::empty())?;
            std::ptr::copy_nonoverlapping(ptr.cast(), out.as_mut_ptr(), out.len());
            d.unmap_memory(m);
        }
        Ok(out)
    }
}

fn complete(pending: &mut bool, status: ash::prelude::VkResult<()>) -> Result<()> {
    status?;
    *pending = false;
    Ok(())
}
#[test]
fn fence_failure_keeps_resources_pending() {
    for error in [ash::vk::Result::TIMEOUT, ash::vk::Result::ERROR_DEVICE_LOST] {
        let mut pending = true;
        assert!(complete(&mut pending, Err(error)).is_err());
        assert!(pending);
    }
    let mut pending = true;
    complete(&mut pending, Ok(())).unwrap();
    assert!(!pending);
}

#[cfg(test)]
#[path = "../../gamescope-integration/test_downscale_compute.rs"]
mod diagnostic_downscale_compute;

#[cfg(test)]
mod external_rife_tests;
