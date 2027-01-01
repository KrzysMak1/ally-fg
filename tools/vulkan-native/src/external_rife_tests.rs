//! Actual neutral software Vulkan fixture: caller owns image/command/submit.
use super::*;
use std::{fs::File, path::PathBuf};

#[test]
#[ignore = "requires explicitly selected CPU Vulkan ICD and trusted RIFE_COMPUTE_SPV"]
fn caller_owned_compute_target() -> Result<()> {
    unsafe {
        let entry = Entry::load()?;
        let app = ApplicationInfo::default().api_version(API_VERSION_1_3);
        let instance =
            entry.create_instance(&InstanceCreateInfo::default().application_info(&app), None)?;
        let devices = instance.enumerate_physical_devices()?;
        assert_eq!(devices.len(), 1, "explicit isolated CPU ICD only");
        let physical = devices[0];
        assert_eq!(
            instance
                .get_physical_device_properties(physical)
                .device_type,
            PhysicalDeviceType::CPU
        );
        let family = instance
            .get_physical_device_queue_family_properties(physical)
            .iter()
            .position(|q| q.queue_flags.contains(QueueFlags::COMPUTE))
            .ok_or("compute queue")? as u32;
        let queues = [DeviceQueueCreateInfo::default()
            .queue_family_index(family)
            .queue_priorities(&[1.])];
        let feature =
            PhysicalDeviceFeatures::default().shader_storage_image_write_without_format(true);
        let device = instance.create_device(
            physical,
            &DeviceCreateInfo::default()
                .queue_create_infos(&queues)
                .enabled_features(&feature),
            None,
        )?;
        let queue = device.get_device_queue(family, 0);
        // Caller test owns Vulkan and all target resources, not the recorder.
        let mut caller = Gpu {
            device: device.clone(),
            loader: None,
            pending: false,
            queue,
            family,
            memory: instance.get_physical_device_memory_properties(physical),
            cleanup: vec![],
            allocations: vec![],
        };
        let commands = device.create_command_pool(
            &CommandPoolCreateInfo::default()
                .flags(CommandPoolCreateFlags::RESET_COMMAND_BUFFER)
                .queue_family_index(family),
            None,
        )?;
        caller
            .cleanup
            .push(Box::new(move |d| d.destroy_command_pool(commands, None)));
        let cmd = device.allocate_command_buffers(
            &CommandBufferAllocateInfo::default()
                .command_pool(commands)
                .command_buffer_count(1),
        )?[0];
        let fence = device.create_fence(&FenceCreateInfo::default(), None)?;
        caller
            .cleanup
            .push(Box::new(move |d| d.destroy_fence(fence, None)));
        let (w, h) = (641usize, 361usize);
        let extent = FrameExtent::new(w as u32, h as u32)?;
        let usage =
            ImageUsageFlags::STORAGE | ImageUsageFlags::TRANSFER_SRC | ImageUsageFlags::SAMPLED;
        let target = caller.texture(extent.0, usage)?;
        let readback = caller.host(extent.bytes(), BufferUsageFlags::TRANSFER_DST)?;
        let shader = ash::util::read_spv(&mut File::open(PathBuf::from(std::env::var(
            "RIFE_COMPUTE_SPV",
        )?))?)?;
        let ctx = ExternalRifeDevice {
            instance: &instance,
            physical,
            device: &device,
            queue,
            family,
            logical_api_version: API_VERSION_1_3,
            drm_modifier_enabled: false,
            shader_write_without_format_enabled: true,
        };
        let mut recorder = ExternalRifeRecorder::new(ctx, &shader, extent)?;
        assert!(ExternalRifeRecorder::new(
            ExternalRifeDevice {
                shader_write_without_format_enabled: false,
                ..ctx
            },
            &shader,
            extent
        )
        .is_err());
        let out = ExternalRifeTarget {
            device: device.handle(),
            queue,
            family,
            image: target.image,
            view: target.view,
            extent: extent.0.extent,
            format: FORMAT,
            usage,
            layout: ImageLayout::GENERAL,
            tiling: OutputTiling::Optimal,
        };
        let frame = |offset: usize| -> Vec<u8> {
            (0..w * h)
                .flat_map(|i| {
                    [
                        ((i % w) * 3 + offset) as u8,
                        ((i / w) * 5 + offset + 3) as u8,
                        ((i % w + i / w) * 7 + offset + 11) as u8,
                        19,
                    ]
                })
                .collect()
        };
        let a = frame(0);
        let b = frame(109);
        let sx = 383. / (w - 1) as f32;
        let sy = 255. / (h - 1) as f32;
        let flow = [7. * sx, -3. * sy, -5. * sx, 9. * sy]
            .map(f32::to_le_bytes)
            .as_flattened()
            .repeat(384 * 256);
        let mask: Vec<_> = (0..384 * 256)
            .flat_map(|i| {
                ((i % 384) as f32 / 383. + (i / 384) as f32 / 255.)
                    .mul_add(0.5, 0.)
                    .to_le_bytes()
            })
            .collect();
        let input = RifeInputs {
            frame_a: &a,
            frame_b: &b,
            flow: &flow,
            mask: &mask,
        };
        for run in 0..2 {
            device.begin_command_buffer(
                cmd,
                &CommandBufferBeginInfo::default().flags(CommandBufferUsageFlags::ONE_TIME_SUBMIT),
            )?;
            device.cmd_pipeline_barrier(
                cmd,
                PipelineStageFlags::TOP_OF_PIPE,
                PipelineStageFlags::COMPUTE_SHADER,
                DependencyFlags::empty(),
                &[],
                &[],
                &[ImageMemoryBarrier::default()
                    .image(target.image)
                    .subresource_range(RANGE)
                    .old_layout(ImageLayout::UNDEFINED)
                    .new_layout(ImageLayout::GENERAL)
                    .dst_access_mask(AccessFlags::SHADER_WRITE)
                    .src_queue_family_index(QUEUE_FAMILY_IGNORED)
                    .dst_queue_family_index(QUEUE_FAMILY_IGNORED)],
            );
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        usage: ImageUsageFlags::SAMPLED,
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        device: ash::vk::Device::null(),
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        layout: ImageLayout::UNDEFINED,
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(cmd, out, extent, RifeInputs { mask: &[], ..input })
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        tiling: OutputTiling::DrmLinear,
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        extent: Extent3D {
                            width: 3,
                            height: 2,
                            depth: 1
                        },
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        format: Format::R8G8B8A8_UNORM,
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(
                    cmd,
                    ExternalRifeTarget {
                        family: QUEUE_FAMILY_IGNORED,
                        ..out
                    },
                    extent,
                    input
                )
                .is_err());
            assert!(recorder
                .record(cmd, out, FrameExtent::new(h as u32, w as u32)?, input)
                .is_err());
            assert!(recorder.outstanding().is_none());
            let ticket = recorder.record(cmd, out, extent, input)?;
            assert_eq!(recorder.outstanding(), Some(ticket));
            assert!(recorder.record(cmd, out, extent, input).is_err());
            device.cmd_pipeline_barrier(
                cmd,
                PipelineStageFlags::COMPUTE_SHADER,
                PipelineStageFlags::TRANSFER,
                DependencyFlags::empty(),
                &[],
                &[],
                &[ImageMemoryBarrier::default()
                    .image(target.image)
                    .subresource_range(RANGE)
                    .old_layout(ImageLayout::GENERAL)
                    .new_layout(ImageLayout::TRANSFER_SRC_OPTIMAL)
                    .src_access_mask(AccessFlags::SHADER_WRITE)
                    .dst_access_mask(AccessFlags::TRANSFER_READ)
                    .src_queue_family_index(QUEUE_FAMILY_IGNORED)
                    .dst_queue_family_index(QUEUE_FAMILY_IGNORED)],
            );
            device.cmd_copy_image_to_buffer(
                cmd,
                target.image,
                ImageLayout::TRANSFER_SRC_OPTIMAL,
                readback.buffer,
                &[BufferImageCopy::default()
                    .image_extent(extent.0.extent)
                    .image_subresource(
                        ImageSubresourceLayers::default()
                            .aspect_mask(ImageAspectFlags::COLOR)
                            .layer_count(1),
                    )],
            );
            device.cmd_pipeline_barrier(
                cmd,
                PipelineStageFlags::TRANSFER,
                PipelineStageFlags::HOST,
                DependencyFlags::empty(),
                &[MemoryBarrier::default()
                    .src_access_mask(AccessFlags::TRANSFER_WRITE)
                    .dst_access_mask(AccessFlags::HOST_READ)],
                &[],
                &[],
            );
            device.end_command_buffer(cmd)?;
            device.reset_fences(&[fence])?;
            caller.pending = true;
            device.queue_submit(
                queue,
                &[SubmitInfo::default().command_buffers(&[cmd])],
                fence,
            )?;
            device.wait_for_fences(&[fence], true, 5_000_000_000)?;
            caller.pending = false;
            let ptr = device.map_memory(
                readback.memory,
                0,
                readback.size as u64,
                MemoryMapFlags::empty(),
            )?;
            let bytes = std::slice::from_raw_parts(ptr.cast::<u8>(), readback.size);
            let mut max = 0;
            for (i, p) in bytes.as_chunks::<4>().0.iter().enumerate() {
                let (x, y) = (i % w, i / w);
                let t = (x as f32 / (w - 1) as f32 + y as f32 / (h - 1) as f32) * 0.5;
                let ia = 4 * (y.saturating_sub(3) * w + (x + 7).min(w - 1));
                let ib = 4 * ((y + 9).min(h - 1) * w + x.saturating_sub(5));
                for c in 0..3 {
                    let expect = (a[ia + c] as f32 * t + b[ib + c] as f32 * (1. - t)).round() as u8;
                    max = max.max(p[c].abs_diff(expect));
                }
                assert_eq!(p[3], 255);
            }
            device.unmap_memory(readback.memory);
            assert!(max <= 1, "compute target BGRA max error {max}");
            println!("caller-owned storage RIFE {w}x{h} run {run} max error {max}");
            device.reset_command_buffer(cmd, CommandBufferResetFlags::empty())?;
            recorder.retire(ticket)?;
            assert!(recorder.outstanding().is_none());
            assert!(recorder.retire(ticket).is_err());
        }
        drop(recorder);
        drop(caller); // external Gpu frees only caller's owned resources, not device
        device.destroy_device(None);
        instance.destroy_instance(None);
        Ok(())
    }
}
