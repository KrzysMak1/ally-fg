//! Synchronous, fixed-resolution offscreen copy pass.
use ash::{vk::*, Device, Entry, Instance};
use std::error::Error;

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
    _loader: Loader,
    queue: Queue,
    family: u32,
    memory: PhysicalDeviceMemoryProperties,
    cleanup: Vec<Cleanup>,
    allocations: Vec<DeviceMemory>,
}
impl Drop for Gpu {
    fn drop(&mut self) {
        unsafe {
            let _ = self.device.device_wait_idle();
            while let Some(f) = self.cleanup.pop() {
                f(&self.device)
            }
            for m in self.allocations.drain(..) {
                self.device.free_memory(m, None)
            }
            self.device.destroy_device(None)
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
    image: Image,
    view: ImageView,
}
impl Gpu {
    unsafe fn open() -> Result<Self> {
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
                _loader: loader,
                cleanup: vec![],
                allocations: vec![],
            });
        }
        Err("no Vulkan 1.3 graphics queue with dynamic rendering and BGRA8 support".into())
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
    unsafe fn texture(&mut self, usage: ImageUsageFlags) -> Result<Texture> {
        let image = self.device.create_image(
            &ImageCreateInfo::default()
                .image_type(ImageType::TYPE_2D)
                .format(FORMAT)
                .extent(EXTENT)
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
                .format(FORMAT)
                .subresource_range(RANGE),
            None,
        )?;
        self.cleanup
            .push(Box::new(move |d| d.destroy_image_view(view, None)));
        Ok(Texture { image, view })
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

pub struct CopyPass {
    gpu: Gpu,
    uploads: [Host; 2],
    params: Host,
    readback: Host,
    cmd: CommandBuffer,
    pending: bool,
}
impl CopyPass {
    /// # Safety
    /// Supply trusted, validated vs_main and ps_copy SPIR-V from
    /// tools/vulkan-shaders with the original descriptor and Params ABI.
    pub unsafe fn new(vertex: &[u32], fragment: &[u32]) -> Result<Self> {
        let mut g = Gpu::open()?;
        let uploads = [
            g.host(BYTES, BufferUsageFlags::TRANSFER_SRC)?,
            g.host(BYTES, BufferUsageFlags::TRANSFER_SRC)?,
        ];
        let params = g.host(320, BufferUsageFlags::UNIFORM_BUFFER)?;
        let readback = g.host(BYTES, BufferUsageFlags::TRANSFER_DST)?;
        let usage = ImageUsageFlags::TRANSFER_DST | ImageUsageFlags::SAMPLED;
        let inputs = [g.texture(usage)?, g.texture(usage)?];
        let target =
            g.texture(ImageUsageFlags::COLOR_ATTACHMENT | ImageUsageFlags::TRANSFER_SRC)?;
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
        let bindings = [
            (0, sampled),
            (1, sampled),
            (7, DescriptorType::SAMPLER),
            (8, uniform),
        ]
        .map(|(binding, ty)| {
            DescriptorSetLayoutBinding::default()
                .binding(binding)
                .descriptor_type(ty)
                .descriptor_count(1)
                .stage_flags(ShaderStageFlags::FRAGMENT)
        });
        let layout = d.create_descriptor_set_layout(
            &DescriptorSetLayoutCreateInfo::default().bindings(&bindings),
            None,
        )?;
        g.cleanup.push(Box::new(move |d| {
            d.destroy_descriptor_set_layout(layout, None)
        }));
        let sizes = [(sampled, 2), (DescriptorType::SAMPLER, 1), (uniform, 1)].map(
            |(ty, descriptor_count)| DescriptorPoolSize {
                ty,
                descriptor_count,
            },
        );
        let pool = d.create_descriptor_pool(
            &DescriptorPoolCreateInfo::default()
                .max_sets(1)
                .pool_sizes(&sizes),
            None,
        )?;
        g.cleanup
            .push(Box::new(move |d| d.destroy_descriptor_pool(pool, None)));
        let set = d.allocate_descriptor_sets(
            &DescriptorSetAllocateInfo::default()
                .descriptor_pool(pool)
                .set_layouts(&[layout]),
        )?[0];
        let infos = inputs.each_ref().map(|t| {
            [DescriptorImageInfo::default()
                .image_view(t.view)
                .image_layout(ImageLayout::SHADER_READ_ONLY_OPTIMAL)]
        });
        let si = [DescriptorImageInfo::default().sampler(sampler)];
        let bi = [DescriptorBufferInfo::default()
            .buffer(params.buffer)
            .range(320)];
        let [a, b, s, u] = bindings.map(|v| {
            WriteDescriptorSet::default()
                .dst_set(set)
                .dst_binding(v.binding)
                .descriptor_type(v.descriptor_type)
        });
        d.update_descriptor_sets(
            &[
                a.image_info(&infos[0]),
                b.image_info(&infos[1]),
                s.image_info(&si),
                u.buffer_info(&bi),
            ],
            &[],
        );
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
                .name(c"ps_copy"),
        ];
        let rect = Rect2D::default().extent(Extent2D {
            width: WIDTH,
            height: HEIGHT,
        });
        let vp = [Viewport::default()
            .width(WIDTH as f32)
            .height(HEIGHT as f32)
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
            .image_extent(EXTENT)
            .image_subresource(
                ImageSubresourceLayers::default()
                    .aspect_mask(ImageAspectFlags::COLOR)
                    .layer_count(1),
            )];
        for (src, t) in uploads.iter().zip(inputs) {
            transition(t.image, initial, upload);
            d.cmd_copy_buffer_to_image(cmd, src.buffer, t.image, upload.0, &region);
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
        Ok(Self {
            gpu: g,
            uploads,
            params,
            readback,
            cmd,
            pending: false,
        })
    }
    /// Inputs and output are tightly packed BGRA8. ps_copy forces opaque alpha.
    pub fn render(&mut self, a: &[u8], b: &[u8], frame: Frame) -> Result<Vec<u8>> {
        if self.pending {
            return Err("previous submission failed; recreate pass".into());
        }
        if a.len() != BYTES || b.len() != BYTES {
            return Err("expected two 768x512 BGRA8 frames".into());
        }
        let mut params = [0u8; 320];
        params[..4].copy_from_slice(&(WIDTH as f32).to_ne_bytes());
        params[4..8].copy_from_slice(&(HEIGHT as f32).to_ne_bytes());
        params[8] = match frame {
            Frame::A => 2,
            Frame::B => 1,
        };
        let d = &self.gpu.device;
        let mut out = vec![0u8; BYTES];
        // Exclusive access and queue completion prevent host/device races.
        // Coherent memory requires no explicit flush or invalidate.
        unsafe {
            for (buf, data) in [
                (self.uploads[0], a),
                (self.uploads[1], b),
                (self.params, &params[..]),
            ] {
                let ptr = d.map_memory(buf.memory, 0, buf.size as u64, MemoryMapFlags::empty())?;
                std::ptr::copy_nonoverlapping(data.as_ptr(), ptr.cast(), buf.size);
                d.unmap_memory(buf.memory);
            }
            self.pending = true;
            d.queue_submit(
                self.gpu.queue,
                &[SubmitInfo::default().command_buffers(&[self.cmd])],
                Fence::null(),
            )?;
            d.queue_wait_idle(self.gpu.queue)?;
            self.pending = false;
            let m = self.readback.memory;
            let ptr = d.map_memory(m, 0, BYTES as u64, MemoryMapFlags::empty())?;
            std::ptr::copy_nonoverlapping(ptr.cast(), out.as_mut_ptr(), BYTES);
            d.unmap_memory(m);
        }
        Ok(out)
    }
}
