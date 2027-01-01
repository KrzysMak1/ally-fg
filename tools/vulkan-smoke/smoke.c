/* Offscreen Vulkan conformance fixture for the unmodified Ally-FG shaders.
 * Not a capture or presentation backend. */
#include <vulkan/vulkan.h>

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 768, HEIGHT = 512, DOWN_W = 384, DOWN_H = 256,
       FLOW_W = 192, FLOW_H = 128, PARAM_BYTES = 320, TEXTURE_COUNT = 7 };
_Static_assert(sizeof(float) == 4, "Params ABI requires 32-bit float");
static const VkFormat format = VK_FORMAT_B8G8R8A8_UNORM;
static const VkFormat motion_format = VK_FORMAT_R16G16B16A16_SFLOAT;

typedef enum {
    COPY_A, COPY_B, DOWNSCALE, EXTRAP_ZERO, EXTRAP_SHIFT,
    INTERP_ZERO_A, INTERP_ZERO_MID, INTERP_ZERO_B, INTERP_WEIGHTED_MID, INTERP_SHIFT_B0, INTERP_SHIFT_A1,
    CASE_COUNT
} Case;

static const char *case_names[CASE_COUNT] = {
    "ps_copy frame A", "ps_copy frame B", "ps_downscale",
    "ps_extrap zero motion", "ps_extrap shifted",
    "ps_dualpyr_4tap zero motion alpha 0", "ps_dualpyr_4tap zero motion alpha 0.5",
    "ps_dualpyr_4tap zero motion alpha 1", "ps_dualpyr_4tap unequal logits",
    "ps_dualpyr_4tap shifted B0",
    "ps_dualpyr_4tap shifted A1",
};

static bool motion_case(Case test) { return test >= EXTRAP_ZERO; }
static bool shifted_case(Case test) {
    return test == EXTRAP_SHIFT || test == INTERP_SHIFT_B0 || test == INTERP_SHIFT_A1;
}
static float phase(Case test) {
    return test == INTERP_ZERO_A ? 0.0f : test == INTERP_ZERO_B ? 1.0f : 0.5f;
}

typedef struct {
    uint32_t width, height, bytes_per_pixel;
    VkFormat format;
} TextureSpec;

/* Set 0 bindings 0..6: frame A/B, flow A/B, logits, downscaled B/A. */
static const TextureSpec texture_specs[TEXTURE_COUNT] = {
    {WIDTH,HEIGHT,4,VK_FORMAT_B8G8R8A8_UNORM}, {WIDTH,HEIGHT,4,VK_FORMAT_B8G8R8A8_UNORM},
    {FLOW_W,FLOW_H,8,VK_FORMAT_R16G16B16A16_SFLOAT},
    {FLOW_W,FLOW_H,8,VK_FORMAT_R16G16B16A16_SFLOAT},
    {FLOW_W,FLOW_H,8,VK_FORMAT_R16G16B16A16_SFLOAT},
    {DOWN_W,DOWN_H,4,VK_FORMAT_B8G8R8A8_UNORM}, {DOWN_W,DOWN_H,4,VK_FORMAT_B8G8R8A8_UNORM},
};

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
        VkFormatProperties fp, motion_fp;
        vkGetPhysicalDeviceProperties(devices[i], &props);
        vkGetPhysicalDeviceFormatProperties(devices[i], format, &fp);
        vkGetPhysicalDeviceFormatProperties(devices[i], motion_format, &motion_fp);
        VkFormatFeatureFlags needed = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT |
            VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT |
            VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT |
            VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
        VkFormatFeatureFlags motion_needed = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT |
            VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT | VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
        if (props.apiVersion < VK_API_VERSION_1_1 ||
            (motion_fp.optimalTilingFeatures & motion_needed) != motion_needed ||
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
        fprintf(stderr, "No Vulkan 1.1 graphics device with required BGRA8/RGBA16F format support\n");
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

static bool make_image(Context *ctx, uint32_t w, uint32_t h, VkFormat image_format,
                       VkImageUsageFlags usage, Image *out) {
    VkImageCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D,
        .format = image_format, .extent = {w,h,1}, .mipLevels = 1, .arrayLayers = 1,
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
        .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = image_format,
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

/* Low-frequency motion fixtures: per-channel local gradients are small enough
 * that the thin-HUD lock's high-frequency threshold (0.055) is never reached.
 * A/B differences are also < 0.06 for aligned coordinates. This isolates the
 * actual displacement and weight paths rather than emulating HUD heuristics. */
static uint8_t smooth_fixture(unsigned frame, unsigned x, unsigned y, unsigned c) {
    switch (c) {
    case 0: return (uint8_t)(4 + x/4 + y/16 + 8*frame);
    case 1: return (uint8_t)(10 + (WIDTH-1-x)/4 + y/32 + 12*frame);
    case 2: return (uint8_t)(12 + y/4 + x/32 + 14*frame);
    default: return (uint8_t)(32 + frame);
    }
}

static uint8_t lowres_fixture(unsigned frame, unsigned x, unsigned y, unsigned c) {
    unsigned sx=2*x,sy=2*y;
    unsigned sum=(unsigned)smooth_fixture(frame,sx,sy,c)+smooth_fixture(frame,sx+1,sy,c)+
        smooth_fixture(frame,sx,sy+1,c)+smooth_fixture(frame,sx+1,sy+1,c);
    return (uint8_t)((sum+2)/4);
}

static bool prepare_upload(Context *ctx, Buffer *buffer, unsigned binding, Case test) {
    void *mapped = NULL;
    if (!checked(vkMapMemory(ctx->device, buffer->memory, 0, VK_WHOLE_SIZE, 0,
                            &mapped), "vkMapMemory upload")) return false;
    TextureSpec spec=texture_specs[binding];
    if (spec.format == motion_format) {
        /* IEEE binary16 lane order is RGBA, not BGRA. Use exact encodings:
         * +0.25=0x3400, -0.125=0xb000, +0.5=0x3800, -0.25=0xb400,
         * +8=0x4800 and -8=0xc800. All chosen values are exactly representable. */
        uint16_t lanes[4]={0};
        if (test==INTERP_WEIGHTED_MID && binding==4) {
            /* [0,-0.5,0,-0.5]: all four weights remain above tap cutoff. */
            lanes[1]=0xb800; lanes[3]=0xb800;
        } else if (shifted_case(test)) {
            if (binding==2) {
                /* A0=(+32,-16), A1=(-32,+16) full-resolution pixels at phase 0.5. */
                lanes[0]=0x3400; lanes[1]=0xb000; lanes[2]=0xb400; lanes[3]=0x3000;
            } else if (binding==3) {
                /* B0=(+64,-32), B1=(-64,+32). */
                lanes[0]=0x3800; lanes[1]=0xb400; lanes[2]=0xb800; lanes[3]=0x3400;
            } else if (binding==4 && test != EXTRAP_SHIFT) {
                /* Softmax(temp=2) leaves only one tap above the 0.005 cutoff.
                 * The other lanes have exp(-32) relative weight. */
                for (unsigned c=0;c<4;++c) lanes[c]=0xc800;
                lanes[test==INTERP_SHIFT_B0?2:1]=0x4800;
            }
        }
        for (size_t i=0;i<(size_t)spec.width*spec.height;++i)
            memcpy((uint8_t *)mapped+i*sizeof(lanes),lanes,sizeof(lanes));
    } else {
        for (unsigned y=0;y<spec.height;++y) for (unsigned x=0;x<spec.width;++x)
            for (unsigned c=0;c<4;++c) {
                uint8_t value;
                if (binding>=5) value=lowres_fixture(binding==5?1:0,x,y,c);
                else value=motion_case(test)?smooth_fixture(binding,x,y,c):fixture(binding,x,y,c);
                ((uint8_t *)mapped)[4u*(y*spec.width+x)+c]=value;
            }
    }
    vkUnmapMemory(ctx->device, buffer->memory);
    return true;
}

static bool prepare_params(Context *ctx, Buffer *buffer, Case test) {
    void *data = NULL;
    if (!checked(vkMapMemory(ctx->device, buffer->memory, 0, VK_WHOLE_SIZE, 0, &data),
                 "vkMapMemory Params")) return false;
    const float res[2] = {(float)WIDTH, (float)HEIGHT};
    const int32_t mode=test==COPY_A?2:test==COPY_B?1:
                       (test==EXTRAP_ZERO||test==EXTRAP_SHIFT)?3:0;
    const float alpha=phase(test);
    const int32_t flags=motion_case(test)?2:0; /* Enable FG; leave split/HUD/menu/graph disabled. */
    memset(data,0,PARAM_BYTES);
    memcpy(data,res,sizeof(res));
    memcpy((uint8_t *)data+8,&mode,sizeof(mode));
    memcpy((uint8_t *)data+24,&alpha,sizeof(alpha));
    memcpy((uint8_t *)data+44,&flags,sizeof(flags));
    vkUnmapMemory(ctx->device, buffer->memory);
    return true;
}

static void upload_image(VkCommandBuffer cmd, Buffer buf, Image image, TextureSpec spec) {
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
        .imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}, .imageExtent = {spec.width,spec.height,1},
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

static unsigned clamp_coordinate(int coordinate, unsigned limit) {
    return coordinate < 0 ? 0u : (unsigned)coordinate >= limit ? limit-1 : (unsigned)coordinate;
}

static double outside_distance(int coordinate, unsigned limit) {
    /* At pixel centers, distances past either image edge are half-integers. */
    if (coordinate < 0) return -(double)coordinate-0.5;
    if ((unsigned)coordinate >= limit) return (double)coordinate+0.5-limit;
    return 0.0;
}

static unsigned motion_expected(Case test, unsigned x, unsigned y, unsigned c) {
    if (c==3) return 255;
    unsigned a=smooth_fixture(0,x,y,c), b=smooth_fixture(1,x,y,c);
    switch (test) {
    case EXTRAP_ZERO: case INTERP_ZERO_B: return b;
    case INTERP_ZERO_A: return a;
    case INTERP_ZERO_MID: return (a+b)/2;
    case INTERP_WEIGHTED_MID:
        /* Two A taps at logit 0, two B taps at logit -0.5, temp 2, phase 0.5.
         * B fraction = exp(-1)/(1+exp(-1)) = 0.2689414213699951. */
        return (unsigned)((double)a+((double)b-a)*0.2689414213699951+0.5);
    case EXTRAP_SHIFT: {
        /* HLSL uAlpha=0.5 and flowA.xy=(+0.25,-0.125) give +32,-16 pixels.
         * At out-of-bounds edges blend back to raw B using 1-smoothstep(0,4,oob).
         * For integer interior shifts, bilinear filtering samples exact centers. */
        int sx=(int)x+32,sy=(int)y-16;
        unsigned warped=smooth_fixture(1,clamp_coordinate(sx,WIDTH),clamp_coordinate(sy,HEIGHT),c);
        double ox=outside_distance(sx,WIDTH),oy=outside_distance(sy,HEIGHT);
        double t=(ox>oy?ox:oy)/4.0;
        if (t>1.0) t=1.0;
        double visibility=1.0-t*t*(3.0-2.0*t);
        return (unsigned)((double)b+((double)warped-b)*visibility+0.5);
    }
    case INTERP_SHIFT_B0:
        /* Winning logit is B0: sample real A through flowB.xy (+64,-32). */
        return smooth_fixture(0,clamp_coordinate((int)x+64,WIDTH),
                              clamp_coordinate((int)y-32,HEIGHT),c);
    case INTERP_SHIFT_A1:
        /* Winning logit is A1: sample real B through flowA.zw (-32,+16). */
        return smooth_fixture(1,clamp_coordinate((int)x-32,WIDTH),
                              clamp_coordinate((int)y+16,HEIGHT),c);
    default: return 0; /* Not used for copy/downscale. */
    }
}

static bool compare(Context *ctx, Buffer buf, uint32_t w, uint32_t h, Case test) {
    void *mapped = NULL;
    if (!checked(vkMapMemory(ctx->device, buf.memory, 0, VK_WHOLE_SIZE, 0,
                            &mapped), "vkMapMemory readback")) return false;
    const uint8_t *data = mapped;
    unsigned max_error = 0;
    bool ok = true;
    for (unsigned y = 0; y < h && ok; ++y) {
        for (unsigned x = 0; x < w && ok; ++x) {
            for (unsigned c = 0; c < 4; ++c) {
                unsigned expected;
                if (motion_case(test)) expected=motion_expected(test,x,y,c);
                else if (test==DOWNSCALE) {
                    unsigned sx=2*x,sy=2*y;
                    expected=((unsigned)fixture(0,sx,sy,c)+fixture(0,sx+1,sy,c)+
                              fixture(0,sx,sy+1,c)+fixture(0,sx+1,sy+1,c))/4u;
                } else expected=c==3?255u:fixture(test==COPY_A?0:1,x,y,c);
                unsigned actual=data[4u*(y*w+x)+c];
                unsigned error=actual>expected?actual-expected:expected-actual;
                if (error>max_error) max_error=error;
                if (error>(test<=COPY_B?0u:1u)) {
                    fprintf(stderr,"%s pixel mismatch (%u,%u), BGRA lane %u: got %u expected %u\n",
                            case_names[test],x,y,c,actual,expected);
                    ok=false;break;
                }
            }
        }
    }
    vkUnmapMemory(ctx->device,buf.memory);
    if (ok) printf("PASS %s: %u pixels (max channel error %u)\n",case_names[test],w*h,max_error);
    return ok;
}

static bool render(Context *ctx, Shader vertex, Shader pixel, Case test) {
    const bool downscale=test==DOWNSCALE;
    bool ok = false, in_flight = false;
    const uint32_t w = downscale ? DOWN_W : WIDTH, h = downscale ? DOWN_H : HEIGHT;
    const VkDeviceSize output_size = 4u*w*h;
    const char *entry = downscale?"ps_downscale":test>=INTERP_ZERO_A?"ps_dualpyr_4tap":
                        motion_case(test)?"ps_extrap":"ps_copy";
    VkDevice d = ctx->device;
    Buffer uploads[TEXTURE_COUNT] = {0}, params = {0}, readback = {0};
    Image inputs[TEXTURE_COUNT] = {0}, output = {0};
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

    for (unsigned i=0;i<TEXTURE_COUNT;++i) {
        TextureSpec spec=texture_specs[i];
        VkDeviceSize input_size=(VkDeviceSize)spec.width*spec.height*spec.bytes_per_pixel;
        TRY(make_buffer(ctx,input_size,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,&uploads[i]));
        TRY(prepare_upload(ctx,&uploads[i],i,test));
        TRY(make_image(ctx,spec.width,spec.height,spec.format,
                       VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,&inputs[i]));
    }
    TRY(make_buffer(ctx,PARAM_BYTES,VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT,&params));
    TRY(prepare_params(ctx,&params,test));
    TRY(make_buffer(ctx,output_size,VK_BUFFER_USAGE_TRANSFER_DST_BIT,&readback));
    TRY(make_image(ctx,w,h,format,VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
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
    VkDescriptorSetLayoutBinding bindings[9];
    for (unsigned i=0;i<9;++i) {
        bindings[i]=(VkDescriptorSetLayoutBinding){i,
            i<7?VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE:i==7?VK_DESCRIPTOR_TYPE_SAMPLER:
            VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL};
    }
    VkDescriptorSetLayoutCreateInfo dlci = {
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=9,.pBindings=bindings,
    };
    VK_TRY(vkCreateDescriptorSetLayout(d,&dlci,NULL,&desc_layout));
    VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,7},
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
    VkDescriptorImageInfo infos[8]={0};
    for (unsigned i=0;i<7;++i) {
        infos[i]=(VkDescriptorImageInfo){.imageView=inputs[i].view,
                                          .imageLayout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    }
    infos[7].sampler=sampler;
    VkDescriptorBufferInfo bufinfo={params.buffer,0,PARAM_BYTES};
    VkWriteDescriptorSet writes[9]={0};
    for (unsigned i=0;i<9;++i) {
        writes[i]=(VkWriteDescriptorSet){
            .sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=set,.dstBinding=bindings[i].binding,
            .descriptorCount=1,.descriptorType=bindings[i].descriptorType,
            .pImageInfo=i<8?&infos[i]:NULL,.pBufferInfo=i==8?&bufinfo:NULL,
        };
    }
    vkUpdateDescriptorSets(d,9,writes,0,NULL);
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
    for (unsigned i=0;i<TEXTURE_COUNT;++i) upload_image(cmd,uploads[i],inputs[i],texture_specs[i]);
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
    ok=compare(ctx,readback,w,h,test);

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
    for (unsigned i=0;i<TEXTURE_COUNT;++i) { destroy_image(ctx,&inputs[i]); destroy_buffer(ctx,&uploads[i]); }
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr,"usage: %s <trusted validated shader output directory>\n",argv[0]);
        return EXIT_FAILURE;
    }
    Shader vertex={0}, copy={0}, down={0}, extrap={0}, interp={0};
    Context ctx={0};
    bool ok=load_shader(argv[1],"vs_main",&vertex) &&
        load_shader(argv[1],"ps_copy",&copy) && load_shader(argv[1],"ps_downscale",&down) &&
        load_shader(argv[1],"ps_extrap",&extrap) && load_shader(argv[1],"ps_dualpyr_4tap",&interp) &&
        init(&ctx);
    for (Case test=COPY_A;ok && test<CASE_COUNT;++test) {
        Shader pixel=test==DOWNSCALE?down:test>=INTERP_ZERO_A?interp:
                     motion_case(test)?extrap:copy;
        ok=render(&ctx,vertex,pixel,test);
    }
    if (ctx.device) vkDestroyDevice(ctx.device,NULL);
    if (ctx.instance) vkDestroyInstance(ctx.instance,NULL);
    free(vertex.words); free(copy.words); free(down.words);
    free(extrap.words); free(interp.words);
    return ok?EXIT_SUCCESS:EXIT_FAILURE;
}
