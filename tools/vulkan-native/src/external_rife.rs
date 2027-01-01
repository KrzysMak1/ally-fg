//! One outstanding RIFE compute recording into a caller-owned storage image.
//! No device creation, submit, wait, external export/import, or model inference.
use super::*;
use std::sync::atomic::{AtomicU64, Ordering};

static NEXT_RECORDER: AtomicU64 = AtomicU64::new(0);
const OUTPUT_FEATURES: FormatFeatureFlags2 = FormatFeatureFlags2::from_raw(
    FormatFeatureFlags2::STORAGE_IMAGE.as_raw()
        | FormatFeatureFlags2::STORAGE_WRITE_WITHOUT_FORMAT.as_raw(),
);

// Only unique explicit linear modifier 0, one plane and exact feature2 bits.
// A driver writes at most the supplied capacity and returns that written count.
fn exact_drm_feature_query(
    mut query: impl FnMut(&mut DrmFormatModifierPropertiesList2EXT<'_>),
) -> bool {
    let mut list = DrmFormatModifierPropertiesList2EXT::default();
    query(&mut list);
    let n = list.drm_format_modifier_count as usize;
    if n == 0 || n > 128 {
        return false;
    }
    let mut entries = [DrmFormatModifierProperties2EXT::default(); 129];
    // One sentinel beyond admitted maximum detects growth even if truncated.
    list = list.drm_format_modifier_properties(&mut entries);
    query(&mut list);
    if list.drm_format_modifier_count as usize != n {
        return false;
    }
    let mut exact = entries[..n].iter().filter(|v| v.drm_format_modifier == 0);
    exact.next().is_some_and(|v| {
        v.drm_format_modifier_plane_count == 1
            && v.drm_format_modifier_tiling_features
                .contains(OUTPUT_FEATURES)
    }) && exact.next().is_none()
}
#[cfg(test)]
#[test]
fn exact_drm_list_count_and_duplicate_refusal() {
    for (first, actual, duplicate, accepted) in [
        (1, 1, false, true),
        (128, 128, false, true),
        (1, 2, true, false),
        (128, 129, true, false),
        (128, 130, true, false),
        (2, 1, false, false),
        (128, 127, false, false),
        (2, 2, true, false),
        (129, 129, false, false),
        (0, 0, false, false),
    ] {
        let result = exact_drm_feature_query(|list| {
            if list.p_drm_format_modifier_properties.is_null() {
                list.drm_format_modifier_count = first;
                return;
            }
            let count = actual.min(list.drm_format_modifier_count);
            for i in 0..count {
                let entry = DrmFormatModifierProperties2EXT::default()
                    .drm_format_modifier(if duplicate && i == actual - 1 {
                        0
                    } else {
                        i as u64
                    })
                    .drm_format_modifier_plane_count(1)
                    .drm_format_modifier_tiling_features(OUTPUT_FEATURES);
                unsafe {
                    list.p_drm_format_modifier_properties
                        .add(i as usize)
                        .write(entry)
                };
            }
            list.drm_format_modifier_count = count;
        });
        assert_eq!(
            result, accepted,
            "first={first} actual={actual} duplicate={duplicate}"
        );
    }
}

/// The exact trusted device-creation tuple, not proof inferred from a raw handle.
#[derive(Clone, Copy)]
pub struct ExternalRifeDevice<'a> {
    pub instance: &'a Instance,
    pub physical: PhysicalDevice,
    pub device: &'a Device,
    pub queue: Queue,
    pub family: u32,
    /// Effective instance/device API negotiated by the actual owner.
    pub logical_api_version: u32,
    /// These are actual logical enables, not physical extension advertisement.
    pub drm_modifier_enabled: bool,
    /// From the actual logical-device creation evidence, not advertisement.
    pub shader_write_without_format_enabled: bool,
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum OutputTiling {
    /// Non-export diagnostic or caller-owned optimal image.
    Optimal,
    /// Explicit DRM_FORMAT_MOD_LINEAR (0), single memory plane only.
    DrmLinear,
}
/// Caller-supplied actual image-creation and current ownership evidence.
/// Vulkan cannot introspect a raw view's image, usage, or current layout.
#[derive(Clone, Copy)]
pub struct ExternalRifeTarget {
    pub device: ash::vk::Device,
    pub queue: Queue,
    pub family: u32,
    pub image: Image,
    pub view: ImageView,
    pub extent: Extent3D,
    pub format: Format,
    pub usage: ImageUsageFlags,
    pub layout: ImageLayout,
    pub tiling: OutputTiling,
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct RifeRecording {
    owner: u64,
    serial: u64,
    command: CommandBuffer,
}

/// Dedicated resources for one recording. Drop never owns/destroys the caller's
/// device or target. Dropping with an unretired command leaks the private
/// Vulkan objects intentionally; the caller must quarantine the device until
/// safe shutdown rather than assume this is a successful retirement.
// ash Instance/Device are cloneable dispatch tables, not RAII Vulkan owners.
// Retaining these copies lets foreign-language owners pass their trusted
// dispatch at construction without self-referential Rust borrowed wrappers.
// The unsafe caller still keeps the actual loader, instance and device alive.
struct ExternalRifeContext {
    instance: Instance,
    physical: PhysicalDevice,
    device: Device,
    queue: Queue,
    family: u32,
    drm_modifier_enabled: bool,
}
pub struct ExternalRifeRecorder {
    context: ExternalRifeContext,
    extent: FrameExtent,
    gpu: Gpu,
    uploads: [Host; 4],
    inputs: [Texture; 4],
    set: DescriptorSet,
    layout: PipelineLayout,
    pipeline: Pipeline,
    owner: u64,
    serial: u64,
    outstanding: Option<RifeRecording>,
}
impl ExternalRifeRecorder {
    /// # Safety
    /// The caller must own a live Vulkan >=1.3 logical device (instance and
    /// exact physical device match), its enabled compute queue/family, and
    /// the actual enabled formatless-storage-write feature. Only trusted,
    /// validated `rife_compose.comp` SPIR-V, entry `main`, is accepted by
    /// contract. Keep device/dispatch/instance alive for all private resources.
    /// Construct off the render thread; neither raw handles nor feature bits
    /// alone can establish these caller facts.
    pub unsafe fn new(
        context: ExternalRifeDevice<'_>,
        shader: &[u32],
        extent: FrameExtent,
    ) -> Result<Self> {
        if extent.0.extent.width < 2
            || extent.0.extent.height < 2
            || context.physical == PhysicalDevice::null()
            || context.device.handle() == ash::vk::Device::null()
            || context.queue == Queue::null()
            || context.logical_api_version < API_VERSION_1_3
            || !context.shader_write_without_format_enabled
            || shader.len() < 5
            || shader[0] != 0x07230203
        {
            return Err("unqualified external RIFE context".into());
        }
        let i = context.instance;
        let p = context.physical;
        let d = context.device;
        let properties = i.get_physical_device_properties(p);
        let limits = properties.limits;
        let dispatch = (
            extent.0.extent.width.div_ceil(8),
            extent.0.extent.height.div_ceil(8),
        );
        if properties.api_version < API_VERSION_1_3
            || i.get_physical_device_features(p)
                .shader_storage_image_write_without_format
                == FALSE
            || limits.max_compute_work_group_invocations < 64
            || limits.max_compute_work_group_size[0] < 8
            || limits.max_compute_work_group_size[1] < 8
            || limits.max_compute_work_group_count[0] < dispatch.0
            || limits.max_compute_work_group_count[1] < dispatch.1
            || limits.max_per_stage_descriptor_sampled_images < 4
            || limits.max_per_stage_descriptor_storage_images < 1
            || limits.max_per_stage_descriptor_samplers < 1
            || !i
                .get_physical_device_queue_family_properties(p)
                .get(context.family as usize)
                .is_some_and(|q| q.queue_count > 0 && q.queue_flags.contains(QueueFlags::COMPUTE))
        {
            return Err("external RIFE compute capability HOLD".into());
        }
        if context.drm_modifier_enabled
            && !i.enumerate_device_extension_properties(p)?.iter().any(|e| {
                e.extension_name_as_c_str()
                    .is_ok_and(|name| name == ash::ext::image_drm_format_modifier::NAME)
            })
        {
            return Err("claimed DRM modifier extension unavailable".into());
        }
        let specs = [
            extent.0,
            extent.0,
            Spec {
                extent: DOWN.extent,
                format: Format::R32G32B32A32_SFLOAT,
                size: RIFE_FLOW_BYTES,
            },
            Spec {
                extent: DOWN.extent,
                format: Format::R32_SFLOAT,
                size: RIFE_MASK_BYTES,
            },
        ];
        let input_usage = ImageUsageFlags::TRANSFER_DST | ImageUsageFlags::SAMPLED;
        for (index, s) in specs.iter().enumerate() {
            let mut required = FormatFeatureFlags::TRANSFER_DST | FormatFeatureFlags::SAMPLED_IMAGE;
            if index < 2 {
                required |= FormatFeatureFlags::SAMPLED_IMAGE_FILTER_LINEAR;
            }
            if !i
                .get_physical_device_format_properties(p, s.format)
                .optimal_tiling_features
                .contains(required)
                || !i
                    .get_physical_device_image_format_properties(
                        p,
                        s.format,
                        ImageType::TYPE_2D,
                        ImageTiling::OPTIMAL,
                        input_usage,
                        ImageCreateFlags::empty(),
                    )
                    .is_ok_and(|v| {
                        v.max_extent.width >= s.extent.width
                            && v.max_extent.height >= s.extent.height
                            && v.max_extent.depth >= 1
                            && v.max_mip_levels >= 1
                            && v.max_array_layers >= 1
                            && v.sample_counts.contains(SampleCountFlags::TYPE_1)
                            && v.max_resource_size >= s.size as u64
                    })
            {
                return Err("external RIFE input image unsupported".into());
            }
        }
        let owner = loop {
            let previous = NEXT_RECORDER.load(Ordering::Relaxed);
            let next = previous
                .checked_add(1)
                .ok_or("recorder identity exhausted")?;
            if NEXT_RECORDER
                .compare_exchange_weak(previous, next, Ordering::Relaxed, Ordering::Relaxed)
                .is_ok()
            {
                break next;
            }
        };
        // Same private resource helpers as offscreen renderer. loader=None means
        // borrowed device: only our own buffers/images/pipeline are destroyed.
        let mut gpu = Gpu {
            device: d.clone(),
            loader: None,
            pending: false,
            queue: context.queue,
            family: context.family,
            memory: i.get_physical_device_memory_properties(p),
            cleanup: vec![],
            allocations: vec![],
        };
        let mut uploads = Vec::with_capacity(4);
        let mut inputs = Vec::with_capacity(4);
        for s in specs {
            uploads.push(gpu.host(s.size, BufferUsageFlags::TRANSFER_SRC)?);
            inputs.push(gpu.texture(s, input_usage)?);
        }
        let uploads: [Host; 4] = uploads.try_into().ok().unwrap();
        let inputs: [Texture; 4] = inputs.try_into().ok().unwrap();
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
        gpu.cleanup
            .push(Box::new(move |d| d.destroy_sampler(sampler, None)));
        let bindings: Vec<_> = (0..4)
            .map(|b| (b, DescriptorType::SAMPLED_IMAGE))
            .chain([
                (4, DescriptorType::STORAGE_IMAGE),
                (7, DescriptorType::SAMPLER),
            ])
            .map(|(b, t)| {
                DescriptorSetLayoutBinding::default()
                    .binding(b)
                    .descriptor_type(t)
                    .descriptor_count(1)
                    .stage_flags(ShaderStageFlags::COMPUTE)
            })
            .collect();
        let set_layout = d.create_descriptor_set_layout(
            &DescriptorSetLayoutCreateInfo::default().bindings(&bindings),
            None,
        )?;
        gpu.cleanup.push(Box::new(move |d| {
            d.destroy_descriptor_set_layout(set_layout, None)
        }));
        let sizes = [
            (DescriptorType::SAMPLED_IMAGE, 4),
            (DescriptorType::STORAGE_IMAGE, 1),
            (DescriptorType::SAMPLER, 1),
        ]
        .map(|(ty, descriptor_count)| DescriptorPoolSize {
            ty,
            descriptor_count,
        });
        let pool = d.create_descriptor_pool(
            &DescriptorPoolCreateInfo::default()
                .max_sets(1)
                .pool_sizes(&sizes),
            None,
        )?;
        gpu.cleanup
            .push(Box::new(move |d| d.destroy_descriptor_pool(pool, None)));
        let set = d.allocate_descriptor_sets(
            &DescriptorSetAllocateInfo::default()
                .descriptor_pool(pool)
                .set_layouts(&[set_layout]),
        )?[0];
        let image_infos = inputs.each_ref().map(|t| {
            [DescriptorImageInfo::default()
                .image_view(t.view)
                .image_layout(ImageLayout::SHADER_READ_ONLY_OPTIMAL)]
        });
        let sam = [DescriptorImageInfo::default().sampler(sampler)];
        let writes: Vec<_> = (0..4)
            .map(|n| {
                WriteDescriptorSet::default()
                    .dst_set(set)
                    .dst_binding(n as u32)
                    .descriptor_type(DescriptorType::SAMPLED_IMAGE)
                    .image_info(&image_infos[n])
            })
            .chain([WriteDescriptorSet::default()
                .dst_set(set)
                .dst_binding(7)
                .descriptor_type(DescriptorType::SAMPLER)
                .image_info(&sam)])
            .collect();
        d.update_descriptor_sets(&writes, &[]);
        let layout = d.create_pipeline_layout(
            &PipelineLayoutCreateInfo::default().set_layouts(&[set_layout]),
            None,
        )?;
        gpu.cleanup
            .push(Box::new(move |d| d.destroy_pipeline_layout(layout, None)));
        let module = gpu.shader(shader)?;
        let pipeline = match d.create_compute_pipelines(
            PipelineCache::null(),
            &[ComputePipelineCreateInfo::default().layout(layout).stage(
                PipelineShaderStageCreateInfo::default()
                    .stage(ShaderStageFlags::COMPUTE)
                    .module(module)
                    .name(c"main"),
            )],
            None,
        ) {
            Ok(v) => v[0],
            Err((partial, e)) => {
                for p in partial {
                    if p != Pipeline::null() {
                        d.destroy_pipeline(p, None);
                    }
                }
                return Err(e.into());
            }
        };
        gpu.cleanup
            .push(Box::new(move |d| d.destroy_pipeline(pipeline, None)));
        Ok(Self {
            context: ExternalRifeContext {
                instance: i.clone(),
                physical: p,
                device: d.clone(),
                queue: context.queue,
                family: context.family,
                drm_modifier_enabled: context.drm_modifier_enabled,
            },
            extent,
            gpu,
            uploads,
            inputs,
            set,
            layout,
            pipeline,
            owner,
            serial: 0,
            outstanding: None,
        })
    }

    unsafe fn target_supported(&self, t: ExternalRifeTarget) -> bool {
        let i = &self.context.instance;
        let p = self.context.physical;
        if t.device != self.context.device.handle()
            || t.queue != self.context.queue
            || t.family != self.context.family
            || t.image == Image::null()
            || t.view == ImageView::null()
            || t.format != FORMAT
            || t.extent != self.extent.0.extent
            || t.layout != ImageLayout::GENERAL
            || !t.usage.contains(ImageUsageFlags::STORAGE)
            || self
                .inputs
                .iter()
                .any(|x| x.image == t.image || x.view == t.view)
        {
            return false;
        }
        match t.tiling {
            OutputTiling::Optimal => {
                let mut p3 = FormatProperties3::default();
                i.get_physical_device_format_properties2(
                    p,
                    FORMAT,
                    &mut FormatProperties2::default().push_next(&mut p3),
                );
                p3.optimal_tiling_features.contains(OUTPUT_FEATURES)
            }
            OutputTiling::DrmLinear => {
                if !self.context.drm_modifier_enabled {
                    return false;
                }
                // Physical feature query for the exact explicit linear modifier.
                // Logical extension enablement and actual allocation properties
                // must independently be verified by the target's trusted owner.
                exact_drm_feature_query(|list| {
                    i.get_physical_device_format_properties2(
                        p,
                        FORMAT,
                        &mut FormatProperties2::default().push_next(list),
                    );
                })
            }
        }
    }

    /// # Safety
    /// Caller supplies a *begun* primary command buffer on this exact device
    /// and queue family, outside rendering, and owns its submission/reset.
    /// Actual nonaliasing BGRA8 UNORM identity view, one mip/layer/sample,
    /// single-plane exclusive image, GENERAL layout, STORAGE usage and queue
    /// ownership must be proven by caller, including pre-dispatch visibility.
    /// Caller must synchronize post-dispatch shader write, release/export and
    /// all host/Wayland lifetimes. No implicit target transitions or ownership
    /// transfers. Record only current independently receipt-verified RIFE
    /// inputs (owner must recheck current before submit/use; raw bytes alone
    /// cannot certify NPU provenance). The caller must retire this exact
    /// recording after completion AND command reset/discard before reuse/drop.
    pub unsafe fn record(
        &mut self,
        cmd: CommandBuffer,
        target: ExternalRifeTarget,
        source_extent: FrameExtent,
        input: RifeInputs<'_>,
    ) -> Result<RifeRecording> {
        if self.outstanding.is_some()
            || cmd == CommandBuffer::null()
            || source_extent.0.extent != self.extent.0.extent
            || !self.target_supported(target)
        {
            return Err("external RIFE target/recording HOLD".into());
        }
        input.validate(self.extent)?;
        for (n, &lane) in input.flow.as_chunks::<4>().0.iter().enumerate() {
            let limit = if n % 2 == 0 { 383. } else { 255. };
            if !(-limit..=limit).contains(&f32::from_le_bytes(lane)) {
                return Err("RIFE field outside verified model-pixel bounds".into());
            }
        }
        let serial = self
            .serial
            .checked_add(1)
            .ok_or("recording serial exhausted")?;
        let d = &self.context.device;
        for (buf, bytes) in
            self.uploads
                .iter()
                .zip([input.frame_a, input.frame_b, input.flow, input.mask])
        {
            let ptr = d.map_memory(buf.memory, 0, buf.size as u64, MemoryMapFlags::empty())?;
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), ptr.cast(), buf.size);
            d.unmap_memory(buf.memory);
        }
        let target_info = [DescriptorImageInfo::default()
            .image_view(target.view)
            .image_layout(ImageLayout::GENERAL)];
        d.update_descriptor_sets(
            &[WriteDescriptorSet::default()
                .dst_set(self.set)
                .dst_binding(4)
                .descriptor_type(DescriptorType::STORAGE_IMAGE)
                .image_info(&target_info)],
            &[],
        );
        let ticket = RifeRecording {
            owner: self.owner,
            serial,
            command: cmd,
        };
        self.serial = serial;
        self.outstanding = Some(ticket);
        self.gpu.pending = true;
        for (src, t) in self.uploads.iter().zip(&self.inputs) {
            let barrier = ImageMemoryBarrier::default()
                .image(t.image)
                .subresource_range(RANGE)
                .old_layout(ImageLayout::UNDEFINED)
                .new_layout(ImageLayout::TRANSFER_DST_OPTIMAL)
                .dst_access_mask(AccessFlags::TRANSFER_WRITE)
                .src_queue_family_index(QUEUE_FAMILY_IGNORED)
                .dst_queue_family_index(QUEUE_FAMILY_IGNORED);
            d.cmd_pipeline_barrier(
                cmd,
                PipelineStageFlags::TOP_OF_PIPE,
                PipelineStageFlags::TRANSFER,
                DependencyFlags::empty(),
                &[],
                &[],
                &[barrier],
            );
            d.cmd_copy_buffer_to_image(
                cmd,
                src.buffer,
                t.image,
                ImageLayout::TRANSFER_DST_OPTIMAL,
                &[BufferImageCopy::default()
                    .image_extent(t.extent)
                    .image_subresource(
                        ImageSubresourceLayers::default()
                            .aspect_mask(ImageAspectFlags::COLOR)
                            .layer_count(1),
                    )],
            );
            d.cmd_pipeline_barrier(
                cmd,
                PipelineStageFlags::TRANSFER,
                PipelineStageFlags::COMPUTE_SHADER,
                DependencyFlags::empty(),
                &[],
                &[],
                &[barrier
                    .old_layout(ImageLayout::TRANSFER_DST_OPTIMAL)
                    .new_layout(ImageLayout::SHADER_READ_ONLY_OPTIMAL)
                    .src_access_mask(AccessFlags::TRANSFER_WRITE)
                    .dst_access_mask(AccessFlags::SHADER_READ)],
            );
        }
        d.cmd_bind_pipeline(cmd, PipelineBindPoint::COMPUTE, self.pipeline);
        d.cmd_bind_descriptor_sets(
            cmd,
            PipelineBindPoint::COMPUTE,
            self.layout,
            0,
            &[self.set],
            &[],
        );
        d.cmd_dispatch(
            cmd,
            self.extent.0.extent.width.div_ceil(8),
            self.extent.0.extent.height.div_ceil(8),
            1,
        );
        Ok(ticket)
    }

    /// Recovery correlation only, not permission to submit. The receipt
    /// consumer may reject *after* its callback records commands; its owner
    /// can still discard/reset and retire the exact outstanding recording.
    pub fn outstanding(&self) -> Option<RifeRecording> {
        self.outstanding
    }

    /// # Safety
    /// Exact recording is never pending on any queue, and its command buffer
    /// was reset/freed or definitively discarded so it cannot be resubmitted.
    /// Unknown completion must remain quarantined. No wait/free/target action.
    pub unsafe fn retire(&mut self, ticket: RifeRecording) -> Result<()> {
        if self.outstanding != Some(ticket) {
            return Err("wrong or stale RIFE recording retirement".into());
        }
        self.outstanding = None;
        self.gpu.pending = false;
        Ok(())
    }
}
