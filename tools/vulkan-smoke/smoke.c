/* Offscreen Vulkan conformance fixture for the unmodified Ally-FG shaders.
 * Not a capture or presentation backend. */
#include <vulkan/vulkan.h>

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 768, HEIGHT = 512, DOWN_W = 384, DOWN_H = 256, PARAM_BYTES = 320 };
_Static_assert(sizeof(float) == 4, "Params ABI requires 32-bit float");
static const VkFormat format = VK_FORMAT_B8G8R8A8_UNORM;

typedef struct {
    VkInstance instance;
    VkPhysicalDevice physical;
    VkDevice device;
    VkQueue queue;
    uint32_t family;
    VkPhysicalDeviceMemoryProperties memory;
} Context;

typedef struct { VkBuffer buffer; VkDeviceMemory memory; } Buffer;
typedef struct { VkImage image; VkImageView view; VkDeviceMemory memory; } Image;
typedef struct { uint32_t *words; size_t bytes; } Shader;

static bool checked(VkResult result, const char *operation) {
    if (result == VK_SUCCESS) return true;
    fprintf(stderr, "%s failed (VkResult %d)\n", operation, result);
    return false;
}
#define VK_TRY(call) do { if (!checked((call), #call)) goto cleanup; } while (0)
#define TRY(call) do { if (!(call)) goto cleanup; } while (0)

static bool load_shader(const char *dir, const char *name, Shader *shader) {
    char path[4096];
    int written = snprintf(path, sizeof(path), "%s/%s.spv", dir, name);
    if (written < 0 || (size_t)written >= sizeof(path)) {
        fprintf(stderr, "Shader path too long: %s\n", name);
        return false;
    }
    FILE *file = fopen(path, "rb");
    if (!file) {
        fprintf(stderr, "Cannot open %s\n", path);
        return false;
    }
    bool ok = false;
    if (fseek(file, 0, SEEK_END) != 0) goto cleanup;
    long size = ftell(file);
    if (size < 20 || size > 4 * 1024 * 1024 || size % 4 != 0) goto cleanup;
    if (fseek(file, 0, SEEK_SET) != 0) goto cleanup;
    shader->words = malloc((size_t)size);
    if (!shader->words) goto cleanup;
    if (fread(shader->words, 1, (size_t)size, file) != (size_t)size ||
        shader->words[0] != 0x07230203u) goto cleanup;
    shader->bytes = (size_t)size;
    ok = true;
cleanup:
    fclose(file);
    if (!ok) {
        fprintf(stderr, "Cannot read valid SPIR-V header/length from %s\n", path);
        free(shader->words);
        shader->words = NULL;
    }
    return ok;
}

static bool init(Context *ctx) {
    VkPhysicalDevice *devices = NULL;
    VkQueueFamilyProperties *families = NULL;
    bool ok = false;
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "Ally-FG shader smoke", .apiVersion = VK_API_VERSION_1_1,
    };
    VkInstanceCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app,
    };
    VK_TRY(vkCreateInstance(&ci, NULL, &ctx->instance));
    uint32_t count = 0;
    VK_TRY(vkEnumeratePhysicalDevices(ctx->instance, &count, NULL));
    if (!count) { fprintf(stderr, "No Vulkan physical device available\n"); goto cleanup; }
    devices = calloc(count, sizeof(*devices));
    TRY(devices != NULL);
    VK_TRY(vkEnumeratePhysicalDevices(ctx->instance, &count, devices));
    for (uint32_t i = 0; i < count && !ctx->physical; ++i) {
        VkPhysicalDeviceProperties props;
        VkFormatProperties fp;
        vkGetPhysicalDeviceProperties(devices[i], &props);
        vkGetPhysicalDeviceFormatProperties(devices[i], format, &fp);
        VkFormatFeatureFlags needed = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT |
            VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT |
            VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT |
            VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
        if (props.apiVersion < VK_API_VERSION_1_1 ||
            (fp.optimalTilingFeatures & needed) != needed ||
            props.limits.maxImageDimension2D < WIDTH) continue;
        uint32_t nf = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(devices[i], &nf, NULL);
        families = calloc(nf, sizeof(*families));
        TRY(families != NULL);
        vkGetPhysicalDeviceQueueFamilyProperties(devices[i], &nf, families);
        for (uint32_t j = 0; j < nf; ++j) {
            if (families[j].queueCount && (families[j].queueFlags & VK_QUEUE_GRAPHICS_BIT)) {
                ctx->physical = devices[i]; ctx->family = j;
                printf("Vulkan device: %s (type %u%s), API %u.%u.%u\n", props.deviceName,
                    props.deviceType, props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU ?
                    ", CPU software Vulkan" : "", VK_VERSION_MAJOR(props.apiVersion),
                    VK_VERSION_MINOR(props.apiVersion), VK_VERSION_PATCH(props.apiVersion));
                break;
            }
        }
        free(families); families = NULL;
    }
    if (!ctx->physical) {
        fprintf(stderr, "No Vulkan 1.1 graphics device with required BGRA8 format support\n");
        goto cleanup;
    }
    vkGetPhysicalDeviceMemoryProperties(ctx->physical, &ctx->memory);
    float priority = 1.0f;
    VkDeviceQueueCreateInfo qci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = ctx->family,
        .queueCount = 1, .pQueuePriorities = &priority,
    };
    VkDeviceCreateInfo dci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &qci,
    };
    VK_TRY(vkCreateDevice(ctx->physical, &dci, NULL, &ctx->device));
    vkGetDeviceQueue(ctx->device, ctx->family, 0, &ctx->queue);
    ok = true;
cleanup:
    free(devices); free(families);
    return ok;
}

static bool allocate(Context *ctx, VkMemoryRequirements req, VkMemoryPropertyFlags flags,
                     VkDeviceMemory *memory) {
    for (uint32_t i = 0; i < ctx->memory.memoryTypeCount; ++i) {
        if ((req.memoryTypeBits & (1u << i)) &&
            (ctx->memory.memoryTypes[i].propertyFlags & flags) == flags) {
            VkMemoryAllocateInfo ai = {
                .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                .allocationSize = req.size, .memoryTypeIndex = i,
            };
            return checked(vkAllocateMemory(ctx->device, &ai, NULL, memory), "vkAllocateMemory");
        }
    }
    fprintf(stderr, "No compatible memory type (flags 0x%x)\n", flags);
    return false;
}

static bool make_buffer(Context *ctx, VkDeviceSize size, VkBufferUsageFlags usage, Buffer *out) {
    VkBufferCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = size, .usage = usage,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    if (!checked(vkCreateBuffer(ctx->device, &ci, NULL, &out->buffer), "vkCreateBuffer"))
        return false;
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(ctx->device, out->buffer, &req);
    return allocate(ctx, req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                    VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, &out->memory) &&
        checked(vkBindBufferMemory(ctx->device, out->buffer, out->memory, 0), "vkBindBufferMemory");
}

static void destroy_buffer(Context *ctx, Buffer *b) {
    vkDestroyBuffer(ctx->device, b->buffer, NULL);
    vkFreeMemory(ctx->device, b->memory, NULL);
}

static bool make_image(Context *ctx, uint32_t w, uint32_t h, VkImageUsageFlags usage, Image *out) {
    VkImageCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D,
        .format = format, .extent = {w,h,1}, .mipLevels = 1, .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT, .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = usage, .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
    if (!checked(vkCreateImage(ctx->device, &ci, NULL, &out->image), "vkCreateImage"))
        return false;
    VkMemoryRequirements req;
    vkGetImageMemoryRequirements(ctx->device, out->image, &req);
    if (!allocate(ctx, req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, &out->memory) ||
        !checked(vkBindImageMemory(ctx->device, out->image, out->memory, 0), "vkBindImageMemory"))
        return false;
    VkImageViewCreateInfo vi = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = out->image,
        .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = format,
        .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1},
    };
    return checked(vkCreateImageView(ctx->device, &vi, NULL, &out->view), "vkCreateImageView");
}

static void destroy_image(Context *ctx, Image *image) {
    vkDestroyImageView(ctx->device, image->view, NULL);
    vkDestroyImage(ctx->device, image->image, NULL);
    vkFreeMemory(ctx->device, image->memory, NULL);
}

/* Distinct asymmetric fixtures, channel-coded and with deliberately nonopaque alpha. */
static uint8_t fixture(unsigned frame, unsigned x, unsigned y, unsigned channel) {
    const unsigned seed[4] = {13, 37, 51, 22};
    return (uint8_t)(4u * ((x * (channel + 3u) + y * (2u * channel + 7u) +
                           seed[channel] + 19u * frame) % 64u));
}

static bool prepare_upload(Context *ctx, Buffer *buffer, unsigned frame) {
    void *mapped = NULL;
    if (!checked(vkMapMemory(ctx->device, buffer->memory, 0, VK_WHOLE_SIZE, 0,
                            &mapped), "vkMapMemory upload")) return false;
    uint8_t *data = mapped;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x)
            for (unsigned c = 0; c < 4; ++c)
                data[4u * (y * WIDTH + x) + c] = fixture(frame, x, y, c);
    vkUnmapMemory(ctx->device, buffer->memory);
    return true;
}

static bool prepare_params(Context *ctx, Buffer *buffer, int32_t mode) {
    void *data = NULL;
    if (!checked(vkMapMemory(ctx->device, buffer->memory, 0, VK_WHOLE_SIZE, 0, &data),
                 "vkMapMemory Params")) return false;
    const float res[2] = {(float)WIDTH, (float)HEIGHT};
    memset(data, 0, PARAM_BYTES); /* No overlays; mode is the only nonzero integer. */
    memcpy(data, res, sizeof(res));
    memcpy((uint8_t *)data + 8, &mode, sizeof(mode));
    vkUnmapMemory(ctx->device, buffer->memory);
    return true;
}

static void upload_image(VkCommandBuffer cmd, Buffer buf, Image image) {
    VkImageMemoryBarrier barrier = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
        .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
        .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .image = image.image, .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1},
    };
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0, 0,NULL, 0,NULL, 1,&barrier);
    VkBufferImageCopy copy = {
        .imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}, .imageExtent = {WIDTH,HEIGHT,1},
    };
    vkCmdCopyBufferToImage(cmd, buf.buffer, image.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                           1, &copy);
    barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    barrier.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
    barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    barrier.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
                         0, 0,NULL, 0,NULL, 1,&barrier);
}

static bool compare(Context *ctx, Buffer buf, uint32_t w, uint32_t h, bool downscale, int32_t mode) {
    void *mapped = NULL;
    if (!checked(vkMapMemory(ctx->device, buf.memory, 0, VK_WHOLE_SIZE, 0,
                            &mapped), "vkMapMemory readback")) return false;
    const uint8_t *data = mapped;
    unsigned max_error = 0;
    bool ok = true;
    for (unsigned y = 0; y < h && ok; ++y) {
        for (unsigned x = 0; x < w && ok; ++x) {
            for (unsigned c = 0; c < 4; ++c) {
                unsigned expected = c == 3 && !downscale ? 255u : fixture(mode == 2 ? 0u : 1u,x,y,c);
                if (downscale) {
                    unsigned sx = 2*x, sy = 2*y;
                    expected = ((unsigned)fixture(0,sx,sy,c) + fixture(0,sx+1,sy,c) +
                                fixture(0,sx,sy+1,c) + fixture(0,sx+1,sy+1,c))/4u;
                }
                unsigned actual = data[4u * (y*w+x)+c];
                unsigned error = actual > expected ? actual - expected : expected - actual;
                if (error > max_error) max_error = error;
                if (error > (downscale ? 1u : 0u)) {
                    fprintf(stderr, "pixel mismatch (%u,%u), BGRA lane %u: got %u expected %u\n",
                        x,y,c,actual,expected);
                    ok = false; break;
                }
            }
        }
    }
    vkUnmapMemory(ctx->device, buf.memory);
    if (ok) printf("PASS %s: %u pixels (max channel error %u)\n",
        downscale ? "ps_downscale" : mode == 2 ? "ps_copy frame A" : "ps_copy frame B",
        w*h,max_error);
    return ok;
}

static bool render(Context *ctx, Shader vertex, Shader pixel, bool downscale, int32_t mode) {
    bool ok = false, in_flight = false;
    const uint32_t w = downscale ? DOWN_W : WIDTH, h = downscale ? DOWN_H : HEIGHT;
    const VkDeviceSize input_size = 4u*WIDTH*HEIGHT, output_size = 4u*w*h;
    const char *entry = downscale ? "ps_downscale" : "ps_copy";
    VkDevice d = ctx->device;
    Buffer uploads[2] = {0}, params = {0}, readback = {0};
    Image inputs[2] = {0}, output = {0};
    VkSampler sampler = VK_NULL_HANDLE;
    VkDescriptorSetLayout desc_layout = VK_NULL_HANDLE;
    VkDescriptorPool desc_pool = VK_NULL_HANDLE;
    VkDescriptorSet set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkRenderPass pass = VK_NULL_HANDLE;
    VkFramebuffer framebuffer = VK_NULL_HANDLE;
    VkShaderModule vs = VK_NULL_HANDLE, fs = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
    VkCommandPool command_pool = VK_NULL_HANDLE;
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkFence fence = VK_NULL_HANDLE;

    for (unsigned i = 0; i < 2; ++i) {
        TRY(make_buffer(ctx,input_size,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,&uploads[i]));
        TRY(prepare_upload(ctx,&uploads[i],i));
        TRY(make_image(ctx,WIDTH,HEIGHT,VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,
                       &inputs[i]));
    }
    TRY(make_buffer(ctx,PARAM_BYTES,VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT,&params));
    TRY(prepare_params(ctx,&params,mode));
    TRY(make_buffer(ctx,output_size,VK_BUFFER_USAGE_TRANSFER_DST_BIT,&readback));
    TRY(make_image(ctx,w,h,VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
                   &output));

    VkSamplerCreateInfo sci = {
        .sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter=VK_FILTER_LINEAR,.minFilter=VK_FILTER_LINEAR,
        .mipmapMode=VK_SAMPLER_MIPMAP_MODE_LINEAR,
        .addressModeU=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeV=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,.minLod=0,.maxLod=0,
    };
    VK_TRY(vkCreateSampler(d,&sci,NULL,&sampler));
    VkDescriptorSetLayoutBinding bindings[] = {
        {0,VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL},
        {1,VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL},
        {7,VK_DESCRIPTOR_TYPE_SAMPLER,1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL},
        {8,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL},
    };
    VkDescriptorSetLayoutCreateInfo dlci = {
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=4,.pBindings=bindings,
    };
    VK_TRY(vkCreateDescriptorSetLayout(d,&dlci,NULL,&desc_layout));
    VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,2},
        {VK_DESCRIPTOR_TYPE_SAMPLER,1},{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1}};
    VkDescriptorPoolCreateInfo dpci = {
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=3,.pPoolSizes=sizes,
    };
    VK_TRY(vkCreateDescriptorPool(d,&dpci,NULL,&desc_pool));
    VkDescriptorSetAllocateInfo dsai = {
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=desc_pool,
        .descriptorSetCount=1,.pSetLayouts=&desc_layout,
    };
    VK_TRY(vkAllocateDescriptorSets(d,&dsai,&set));
    VkDescriptorImageInfo infos[] = {
        {.imageView=inputs[0].view,.imageLayout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL},
        {.imageView=inputs[1].view,.imageLayout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL},
        {.sampler=sampler},
    };
    VkDescriptorBufferInfo bufinfo = {params.buffer,0,PARAM_BYTES};
    VkWriteDescriptorSet writes[4] = {0};
    for (unsigned i=0;i<4;++i) {
        writes[i]=(VkWriteDescriptorSet){
            .sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=set,.dstBinding=bindings[i].binding,
            .descriptorCount=1,.descriptorType=bindings[i].descriptorType,
            .pImageInfo=i<3?&infos[i]:NULL,.pBufferInfo=i==3?&bufinfo:NULL,
        };
    }
    vkUpdateDescriptorSets(d,4,writes,0,NULL);
    VkPipelineLayoutCreateInfo plci = {
        .sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,.pSetLayouts=&desc_layout,
    };
    VK_TRY(vkCreatePipelineLayout(d,&plci,NULL,&layout));

    VkAttachmentDescription attachment = {
        .format=format,.samples=VK_SAMPLE_COUNT_1_BIT,.loadOp=VK_ATTACHMENT_LOAD_OP_CLEAR,
        .storeOp=VK_ATTACHMENT_STORE_OP_STORE,.stencilLoadOp=VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        .stencilStoreOp=VK_ATTACHMENT_STORE_OP_DONT_CARE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED,
        .finalLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
    };
    VkAttachmentReference ar = {0,VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    VkSubpassDescription subpass = {
        .pipelineBindPoint=VK_PIPELINE_BIND_POINT_GRAPHICS,.colorAttachmentCount=1,.pColorAttachments=&ar,
    };
    VkSubpassDependency deps[] = {
        {.srcSubpass=VK_SUBPASS_EXTERNAL,.dstSubpass=0,
         .srcStageMask=VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
         .dstStageMask=VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
         .dstAccessMask=VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT},
        {.srcSubpass=0,.dstSubpass=VK_SUBPASS_EXTERNAL,
         .srcStageMask=VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
         .dstStageMask=VK_PIPELINE_STAGE_TRANSFER_BIT,
         .srcAccessMask=VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT},
    };
    VkRenderPassCreateInfo rpci = {
        .sType=VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,.attachmentCount=1,.pAttachments=&attachment,
        .subpassCount=1,.pSubpasses=&subpass,.dependencyCount=2,.pDependencies=deps,
    };
    VK_TRY(vkCreateRenderPass(d,&rpci,NULL,&pass));
    VkFramebufferCreateInfo fci = {
        .sType=VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,.renderPass=pass,.attachmentCount=1,
        .pAttachments=&output.view,.width=w,.height=h,.layers=1,
    };
    VK_TRY(vkCreateFramebuffer(d,&fci,NULL,&framebuffer));

    VkShaderModuleCreateInfo smci = {
        .sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=vertex.bytes,.pCode=vertex.words,
    };
    VK_TRY(vkCreateShaderModule(d,&smci,NULL,&vs));
    smci.codeSize=pixel.bytes; smci.pCode=pixel.words;
    VK_TRY(vkCreateShaderModule(d,&smci,NULL,&fs));
    VkPipelineShaderStageCreateInfo stages[]={
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_VERTEX_BIT,
         .module=vs,.pName="vs_main"},
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_FRAGMENT_BIT,
         .module=fs,.pName=entry},
    };
    VkPipelineVertexInputStateCreateInfo vi={.sType=VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia={
        .sType=VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology=VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,
    };
    VkViewport vp={0,0,(float)w,(float)h,0,1};
    VkRect2D rect={{0,0},{w,h}};
    VkPipelineViewportStateCreateInfo vpci={
        .sType=VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount=1,.pViewports=&vp,.scissorCount=1,.pScissors=&rect,
    };
    VkPipelineRasterizationStateCreateInfo rs={
        .sType=VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,.polygonMode=VK_POLYGON_MODE_FILL,
        .cullMode=VK_CULL_MODE_NONE,.frontFace=VK_FRONT_FACE_COUNTER_CLOCKWISE,.lineWidth=1,
    };
    VkPipelineMultisampleStateCreateInfo ms={
        .sType=VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,.rasterizationSamples=VK_SAMPLE_COUNT_1_BIT,
    };
    VkPipelineColorBlendAttachmentState blend={
        .colorWriteMask=VK_COLOR_COMPONENT_R_BIT|VK_COLOR_COMPONENT_G_BIT|VK_COLOR_COMPONENT_B_BIT|VK_COLOR_COMPONENT_A_BIT,
    };
    VkPipelineColorBlendStateCreateInfo cb={
        .sType=VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,.attachmentCount=1,.pAttachments=&blend,
    };
    VkGraphicsPipelineCreateInfo gpci={
        .sType=VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,.stageCount=2,.pStages=stages,
        .pVertexInputState=&vi,.pInputAssemblyState=&ia,.pViewportState=&vpci,
        .pRasterizationState=&rs,.pMultisampleState=&ms,.pColorBlendState=&cb,
        .layout=layout,.renderPass=pass,.subpass=0,
    };
    VK_TRY(vkCreateGraphicsPipelines(d,VK_NULL_HANDLE,1,&gpci,NULL,&pipeline));

    VkCommandPoolCreateInfo cpci={
        .sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.queueFamilyIndex=ctx->family,
        .flags=VK_COMMAND_POOL_CREATE_TRANSIENT_BIT,
    };
    VK_TRY(vkCreateCommandPool(d,&cpci,NULL,&command_pool));
    VkCommandBufferAllocateInfo cai={
        .sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=command_pool,
        .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1,
    };
    VK_TRY(vkAllocateCommandBuffers(d,&cai,&cmd));
    VkCommandBufferBeginInfo begin={
        .sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    VK_TRY(vkBeginCommandBuffer(cmd,&begin));
    for (unsigned i=0;i<2;++i) upload_image(cmd,uploads[i],inputs[i]);
    VkClearValue clear={.color={{0.0f,0.0f,0.0f,0.0f}}};
    VkRenderPassBeginInfo rbi={
        .sType=VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,.renderPass=pass,.framebuffer=framebuffer,
        .renderArea=rect,.clearValueCount=1,.pClearValues=&clear,
    };
    vkCmdBeginRenderPass(cmd,&rbi,VK_SUBPASS_CONTENTS_INLINE);
    vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,pipeline);
    vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,layout,0,1,&set,0,NULL);
    vkCmdDraw(cmd,3,1,0,0);
    vkCmdEndRenderPass(cmd);
    VkBufferImageCopy copy={.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},.imageExtent={w,h,1}};
    vkCmdCopyImageToBuffer(cmd,output.image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,readback.buffer,1,&copy);
    VkBufferMemoryBarrier host={
        .sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,
        .dstAccessMask=VK_ACCESS_HOST_READ_BIT,.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
        .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.buffer=readback.buffer,.offset=0,.size=VK_WHOLE_SIZE,
    };
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
                         0,0,NULL,1,&host,0,NULL);
    VK_TRY(vkEndCommandBuffer(cmd));
    VkFenceCreateInfo fenci={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VK_TRY(vkCreateFence(d,&fenci,NULL,&fence));
    VkSubmitInfo submit={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&cmd};
    VK_TRY(vkQueueSubmit(ctx->queue,1,&submit,fence));
    in_flight=true;
    VK_TRY(vkWaitForFences(d,1,&fence,VK_TRUE,10000000000ull));
    in_flight=false;
    ok=compare(ctx,readback,w,h,downscale,mode);

cleanup:
    if (in_flight) (void)vkDeviceWaitIdle(d); /* Keep submitted resources alive even on wait error. */
    vkDestroyFence(d,fence,NULL);
    vkDestroyCommandPool(d,command_pool,NULL);
    vkDestroyPipeline(d,pipeline,NULL);
    vkDestroyShaderModule(d,vs,NULL); vkDestroyShaderModule(d,fs,NULL);
    vkDestroyFramebuffer(d,framebuffer,NULL); vkDestroyRenderPass(d,pass,NULL);
    vkDestroyPipelineLayout(d,layout,NULL);
    vkDestroyDescriptorPool(d,desc_pool,NULL); vkDestroyDescriptorSetLayout(d,desc_layout,NULL);
    vkDestroySampler(d,sampler,NULL);
    destroy_image(ctx,&output); destroy_buffer(ctx,&readback); destroy_buffer(ctx,&params);
    for (unsigned i=0;i<2;++i) { destroy_image(ctx,&inputs[i]); destroy_buffer(ctx,&uploads[i]); }
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr,"usage: %s <trusted validated shader output directory>\n",argv[0]);
        return EXIT_FAILURE;
    }
    Shader vertex={0}, copy={0}, down={0};
    Context ctx={0};
    bool ok=load_shader(argv[1],"vs_main",&vertex) &&
        load_shader(argv[1],"ps_copy",&copy) && load_shader(argv[1],"ps_downscale",&down) &&
        init(&ctx) && render(&ctx,vertex,copy,false,2) && render(&ctx,vertex,copy,false,1) &&
        render(&ctx,vertex,down,true,0);
    if (ctx.device) vkDestroyDevice(ctx.device,NULL);
    if (ctx.instance) vkDestroyInstance(ctx.instance,NULL);
    free(vertex.words); free(copy.words); free(down.words);
    return ok?EXIT_SUCCESS:EXIT_FAILURE;
}
