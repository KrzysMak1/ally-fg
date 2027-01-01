//! Offscreen software Vulkan parity only: no compositor, NPU, capture or display.
use super::*;
use std::{fs::File, path::PathBuf};

// Exercise the proposed private compute descriptors and host-coherent SSBO.
// This fixture intentionally has its own synchronous submit/fence; production
// Gamescope integration must instead use the existing stock command lifecycle.
unsafe fn compute(spec: Spec, code: &[u32], input: &[u8]) -> Result<Vec<u8>> {
    assert_eq!(input.len(), spec.size);
    if !cfg!(target_endian = "little") {
        return Err("packed BGRA diagnostic requires little-endian host".into());
    }
    let mut g = Gpu::open(&[spec], DOWN)?;
    let instance = &g.loader.as_ref().unwrap().instance;
    // Run this fixture with a single software Vulkan ICD. Validate the actual
    // selected queue also supports compute before recording the dispatch.
    let devices = instance.enumerate_physical_devices()?;
    assert_eq!(devices.len(), 1, "select the single software Vulkan ICD");
    assert!(
        instance.get_physical_device_queue_family_properties(devices[0])[g.family as usize]
            .queue_flags
            .contains(QueueFlags::COMPUTE)
    );
    let upload = g.host(spec.size, BufferUsageFlags::TRANSFER_SRC)?;
    let out = g.host(DOWN_BYTES, BufferUsageFlags::STORAGE_BUFFER)?;
    let image = g.texture(
        spec,
        ImageUsageFlags::TRANSFER_DST | ImageUsageFlags::SAMPLED,
    )?;
    let module = g.shader(code)?;
    let d = &g.device;
    let clamp = SamplerAddressMode::CLAMP_TO_EDGE;
    let sampler = d.create_sampler(
        &SamplerCreateInfo::default()
            .min_filter(Filter::LINEAR)
            .mag_filter(Filter::LINEAR)
            .address_mode_u(clamp)
            .address_mode_v(clamp)
            .address_mode_w(clamp),
        None,
    )?;
    g.cleanup
        .push(Box::new(move |d| d.destroy_sampler(sampler, None)));
    let types = [
        DescriptorType::COMBINED_IMAGE_SAMPLER,
        DescriptorType::STORAGE_BUFFER,
    ];
    let bindings = std::array::from_fn::<_, 2, _>(|i| {
        DescriptorSetLayoutBinding::default()
            .binding(i as u32)
            .descriptor_type(types[i])
            .descriptor_count(1)
            .stage_flags(ShaderStageFlags::COMPUTE)
    });
    let layout = d.create_descriptor_set_layout(
        &DescriptorSetLayoutCreateInfo::default().bindings(&bindings),
        None,
    )?;
    g.cleanup.push(Box::new(move |d| {
        d.destroy_descriptor_set_layout(layout, None)
    }));
    let sizes = types.map(|ty| DescriptorPoolSize {
        ty,
        descriptor_count: 1,
    });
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
    let image_info = [DescriptorImageInfo::default()
        .sampler(sampler)
        .image_view(image.view)
        .image_layout(ImageLayout::GENERAL)];
    let buffer_info = [DescriptorBufferInfo::default()
        .buffer(out.buffer)
        .range(DOWN_BYTES as u64)];
    d.update_descriptor_sets(
        &[
            WriteDescriptorSet::default()
                .dst_set(set)
                .dst_binding(0)
                .descriptor_type(types[0])
                .image_info(&image_info),
            WriteDescriptorSet::default()
                .dst_set(set)
                .dst_binding(1)
                .descriptor_type(types[1])
                .buffer_info(&buffer_info),
        ],
        &[],
    );
    let pl = d.create_pipeline_layout(
        &PipelineLayoutCreateInfo::default().set_layouts(&[layout]),
        None,
    )?;
    g.cleanup
        .push(Box::new(move |d| d.destroy_pipeline_layout(pl, None)));
    let pipe = match d.create_compute_pipelines(
        PipelineCache::null(),
        &[ComputePipelineCreateInfo::default().layout(pl).stage(
            PipelineShaderStageCreateInfo::default()
                .stage(ShaderStageFlags::COMPUTE)
                .module(module)
                .name(c"main"),
        )],
        None,
    ) {
        Ok(p) => p[0],
        Err((partial, e)) => {
            for p in partial {
                d.destroy_pipeline(p, None);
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
    use AccessFlags as A;
    use ImageLayout as L;
    use PipelineStageFlags as P;
    d.begin_command_buffer(cmd, &CommandBufferBeginInfo::default())?;
    let transition = |(old, src, from), (new, dst, to)| {
        d.cmd_pipeline_barrier(
            cmd,
            from,
            to,
            DependencyFlags::empty(),
            &[],
            &[],
            &[ImageMemoryBarrier::default()
                .image(image.image)
                .subresource_range(RANGE)
                .old_layout(old)
                .new_layout(new)
                .src_access_mask(src)
                .dst_access_mask(dst)
                .src_queue_family_index(QUEUE_FAMILY_IGNORED)
                .dst_queue_family_index(QUEUE_FAMILY_IGNORED)],
        );
    };
    let transfer = (L::TRANSFER_DST_OPTIMAL, A::TRANSFER_WRITE, P::TRANSFER);
    transition((L::UNDEFINED, A::empty(), P::TOP_OF_PIPE), transfer);
    d.cmd_copy_buffer_to_image(
        cmd,
        upload.buffer,
        image.image,
        transfer.0,
        &[BufferImageCopy::default()
            .image_extent(spec.extent)
            .image_subresource(
                ImageSubresourceLayers::default()
                    .aspect_mask(ImageAspectFlags::COLOR)
                    .layer_count(1),
            )],
    );
    transition(transfer, (L::GENERAL, A::SHADER_READ, P::COMPUTE_SHADER));
    d.cmd_bind_pipeline(cmd, PipelineBindPoint::COMPUTE, pipe);
    d.cmd_bind_descriptor_sets(cmd, PipelineBindPoint::COMPUTE, pl, 0, &[set], &[]);
    d.cmd_dispatch(cmd, 48, 32, 1);
    d.cmd_pipeline_barrier(
        cmd,
        P::COMPUTE_SHADER,
        P::HOST,
        DependencyFlags::empty(),
        &[],
        &[BufferMemoryBarrier::default()
            .buffer(out.buffer)
            .size(DOWN_BYTES as u64)
            .src_access_mask(A::SHADER_WRITE)
            .dst_access_mask(A::HOST_READ)
            .src_queue_family_index(QUEUE_FAMILY_IGNORED)
            .dst_queue_family_index(QUEUE_FAMILY_IGNORED)],
        &[],
    );
    d.end_command_buffer(cmd)?;
    let fence = d.create_fence(&FenceCreateInfo::default(), None)?;
    g.cleanup
        .push(Box::new(move |d| d.destroy_fence(fence, None)));
    let ptr = d.map_memory(
        upload.memory,
        0,
        upload.size as u64,
        MemoryMapFlags::empty(),
    )?;
    std::ptr::copy_nonoverlapping(input.as_ptr(), ptr.cast(), upload.size);
    d.unmap_memory(upload.memory);
    g.pending = true;
    d.queue_submit(
        g.queue,
        &[SubmitInfo::default().command_buffers(&[cmd])],
        fence,
    )?;
    complete(
        &mut g.pending,
        d.wait_for_fences(&[fence], true, 5_000_000_000),
    )?;
    let mut output = vec![0u8; DOWN_BYTES];
    let ptr = d.map_memory(out.memory, 0, out.size as u64, MemoryMapFlags::empty())?;
    std::ptr::copy_nonoverlapping(ptr.cast(), output.as_mut_ptr(), out.size);
    d.unmap_memory(out.memory);
    Ok(output)
}

#[test]
#[ignore = "requires one software Vulkan ICD, trusted ALLY_SPV_DIR and ALLY_DOWNSCALE_SPV"]
fn raw_bgra_compute_parity() -> Result<()> {
    let dir = PathBuf::from(std::env::var("ALLY_SPV_DIR")?);
    let load = |name: &str| ash::util::read_spv(&mut File::open(dir.join(name))?);
    let vs = load("vs_main.spv")?;
    let fs = load("ps_downscale.spv")?;
    let shader = ash::util::read_spv(&mut File::open(std::env::var("ALLY_DOWNSCALE_SPV")?)?)?;
    for (w, h) in [(2, 2), (384, 256), (768, 512), (1279, 719), (1920, 1080)] {
        let extent = FrameExtent::new(w, h)?;
        let mut reference = unsafe { DownscalePass::with_extent(&vs, &fs, extent)? };
        for (case, input) in [
            ("constant", [13, 118, 231, 43].repeat((w * h) as usize)),
            (
                "asymmetric",
                (0..w * h)
                    .flat_map(|i| {
                        let (x, y) = (i % w, i / w);
                        [
                            (x * 7 + y * 13) as u8,
                            (x * 29 + y * 3 + 9) as u8,
                            (x * 3 + y * 17 + 61) as u8,
                            (x * 11 + y * 5 + 23) as u8,
                        ]
                    })
                    .collect(),
            ),
        ] {
            let expected = reference.render(&input)?;
            let actual = unsafe { compute(extent.0, &shader, &input)? };
            assert_eq!(actual.len(), DOWN_BYTES);
            let max = actual
                .iter()
                .zip(&expected)
                .map(|(a, b)| a.abs_diff(*b))
                .max()
                .unwrap();
            let count = actual.iter().zip(&expected).filter(|(a, b)| a != b).count();
            println!(
                "{w}x{h} {case}: max delta {max}, changed bytes {count}/{}",
                DOWN_BYTES
            );
            if case == "constant" {
                assert!(
                    actual
                        .as_chunks::<4>()
                        .0
                        .iter()
                        .all(|p| *p == [13, 118, 231, 43]),
                    "constant BGRA byte/alpha mismatch"
                );
            }
            assert!(
                max <= 1,
                "compute differs from actual original graphics shader by >1"
            );
        }
    }
    Ok(())
}
