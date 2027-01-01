/* Offscreen RIFE GPU composition conformance fixture; no model inference.
 * Reuse the sibling C smoke's Vulkan setup/transfer helpers only. The original
 * DualPyr entry point is not called, and its shader/layout is not reused. */
#define main allyfg_dualpyr_smoke_main
#include "../vulkan-smoke/smoke.c"
#undef main
#include <math.h>

enum { MODEL_W=384, MODEL_H=256, RIFE_TEXTURE_COUNT=4 };
typedef enum { MASK_A, MASK_B, MID, SHIFT, VARY } RifeMode;
typedef struct { const char *name; uint32_t w,h; RifeMode mode; } RifeCase;
typedef struct { float *flow,*mask; } PackedFixture;
static const RifeCase rife_cases[]={
    {"model mask A",384,256,MASK_A},
    {"model mask B",384,256,MASK_B},
    {"model midpoint",384,256,MID},
    {"model shifted",384,256,SHIFT},
    {"native shifted",768,512,SHIFT},
    {"native varying fields",641,361,VARY},
    {"native corners",2,2,VARY},
};

static bool valid_native_extent(uint32_t w,uint32_t h) {
    return w>=2 && h>=2 && w<=8192 && h<=8192;
}

static uint8_t rife_pixel(unsigned frame,unsigned x,unsigned y,unsigned c) {
    unsigned phase=(x*(c+3u)+y*(2u*c+1u)+13u*c+11u*frame)%64u;
    unsigned triangle=phase<=32?phase:64u-phase;
    if (c==3) return (uint8_t)(32+frame);
    return (uint8_t)((frame?110u:12u)+8u*c+3u*triangle);
}

/* Exact synthetic model data with known lane order. Lane 4 is sigmoid mask.
 * These are test inputs, not an estimator or substitute for NPU outputs. */
static float field(RifeMode mode,unsigned x,unsigned y,unsigned lane) {
    if (mode==SHIFT) {
        const float values[]={7.f,-5.f,-9.f,6.f,0.25f};
        return values[lane];
    }
    if (mode==VARY) {
        switch (lane) {
        case 0: return (float)((int)((3*x+2*y)%11)-5);
        case 1: return (float)((int)((x+3*y)%9)-4);
        case 2: return (float)((int)((2*x+5*y)%13)-6);
        case 3: return (float)((int)((x+2*y)%7)-3);
        default: return (float)((3*x+5*y)%9)/8.f;
        }
    }
    return lane!=4?0.f:mode==MASK_A?1.f:mode==MASK_B?0.f:0.5f;
}

static bool read_fixture_field(const char *dir,const char *name,size_t count,float **values) {
    char path[4096];
    int written=snprintf(path,sizeof(path),"%s/%s",dir,name);
    if (written<0||(size_t)written>=sizeof(path)) return false;
    FILE *f=fopen(path,"rb");
    if (!f) { fprintf(stderr,"Cannot open packed RIFE fixture %s\n",path);return false; }
    *values=malloc(count*sizeof(float));
    bool ok=*values&&fread(*values,sizeof(float),count,f)==count&&fgetc(f)==EOF&&!ferror(f);
    fclose(f);
    if (!ok) fprintf(stderr,"Invalid packed RIFE field size: %s\n",path);
    return ok;
}

static bool load_fixture(const char *dir,PackedFixture *packed) {
    const uint16_t endian=1;
    if (*(const uint8_t*)&endian!=1) {
        fprintf(stderr,"Packed fixture requires little-endian host\n");return false;
    }
    const size_t n=MODEL_W*MODEL_H;
    if (!read_fixture_field(dir,"flow.rgba32f",4*n,&packed->flow)||
        !read_fixture_field(dir,"mask.r32f",n,&packed->mask)) return false;
    for (size_t i=0;i<4*n;++i) {
        if (!isfinite(packed->flow[i])||fabsf(packed->flow[i])>1000000.f) {
            fprintf(stderr,"Invalid packed RIFE flow value\n");return false;
        }
    }
    for (size_t i=0;i<n;++i) {
        if (!isfinite(packed->mask[i])||packed->mask[i]<0.f||packed->mask[i]>1.f) {
            fprintf(stderr,"Invalid packed RIFE mask value\n");return false;
        }
    }
    printf("Loaded packed external fixture fields for VARY test cases\n");
    return true;
}

static bool rife_upload(Context *ctx,Buffer *buffer,unsigned binding,
                        TextureSpec spec,RifeMode mode,const PackedFixture *packed) {
    void *mapped=NULL;
    if (!checked(vkMapMemory(ctx->device,buffer->memory,0,VK_WHOLE_SIZE,0,&mapped),
                 "vkMapMemory RIFE upload")) return false;
    if (mode==VARY && binding>=2 && packed->flow && packed->mask) {
        memcpy(mapped,binding==2?packed->flow:packed->mask,
               (size_t)spec.width*spec.height*spec.bytes_per_pixel);
        vkUnmapMemory(ctx->device,buffer->memory);
        return true;
    }
    for (unsigned y=0;y<spec.height;++y) for (unsigned x=0;x<spec.width;++x) {
        size_t index=(size_t)y*spec.width+x;
        if (binding<2) {
            for (unsigned c=0;c<4;++c)
                ((uint8_t*)mapped)[4*index+c]=rife_pixel(binding,x,y,c);
        } else {
            float lanes[4];
            unsigned count=binding==2?4:1;
            for (unsigned c=0;c<count;++c) lanes[c]=field(mode,x,y,binding==2?c:4);
            memcpy((uint8_t*)mapped+index*spec.bytes_per_pixel,lanes,spec.bytes_per_pixel);
        }
    }
    vkUnmapMemory(ctx->device,buffer->memory);
    return true;
}

static double rife_clamp(double x,double last) {
    return x<0.0?0.0:x>last?last:x;
}

static double lerp_ref(double a,double b,double t) {
    return a*(1.0-t)+b*t;
}

/* Offline CPU analytical fixture ONLY; never a production rendering path. */
static double field_ref(RifeMode mode,double x,double y,unsigned lane) {
    x=rife_clamp(x,MODEL_W-1); y=rife_clamp(y,MODEL_H-1);
    unsigned x0=(unsigned)floor(x),y0=(unsigned)floor(y);
    unsigned x1=x0<MODEL_W-1?x0+1:x0,y1=y0<MODEL_H-1?y0+1:y0;
    double top=lerp_ref(field(mode,x0,y0,lane),field(mode,x1,y0,lane),x-x0);
    double bottom=lerp_ref(field(mode,x0,y1,lane),field(mode,x1,y1,lane),x-x0);
    return lerp_ref(top,bottom,y-y0);
}

static double frame_ref(unsigned frame,double x,double y,unsigned c,RifeCase test) {
    x=rife_clamp(x,test.w-1); y=rife_clamp(y,test.h-1);
    unsigned x0=(unsigned)floor(x),y0=(unsigned)floor(y);
    unsigned x1=x0<test.w-1?x0+1:x0,y1=y0<test.h-1?y0+1:y0;
    double top=lerp_ref(rife_pixel(frame,x0,y0,c),rife_pixel(frame,x1,y0,c),x-x0);
    double bottom=lerp_ref(rife_pixel(frame,x0,y1,c),rife_pixel(frame,x1,y1,c),x-x0);
    return lerp_ref(top,bottom,y-y0);
}

static unsigned rife_expected(RifeCase test,unsigned x,unsigned y,unsigned c) {
    if (c==3) return 255;
    double sx=(double)(test.w-1)/(MODEL_W-1),sy=(double)(test.h-1)/(MODEL_H-1);
    double gx=x/sx,gy=y/sy;
    double ax=x+sx*field_ref(test.mode,gx,gy,0),ay=y+sy*field_ref(test.mode,gx,gy,1);
    double bx=x+sx*field_ref(test.mode,gx,gy,2),by=y+sy*field_ref(test.mode,gx,gy,3);
    double weight=field_ref(test.mode,gx,gy,4);
    return (unsigned)floor(lerp_ref(frame_ref(1,bx,by,c,test),frame_ref(0,ax,ay,c,test),weight)+0.5);
}

static bool rife_compare(Context *ctx,Buffer out,RifeCase test) {
    void *mapped=NULL;
    if (!checked(vkMapMemory(ctx->device,out.memory,0,VK_WHOLE_SIZE,0,&mapped),
                 "vkMapMemory RIFE readback")) return false;
    const uint8_t *bytes=mapped;
    unsigned max_error=0;
    bool ok=true;
    for (unsigned y=0;y<test.h&&ok;++y) for (unsigned x=0;x<test.w&&ok;++x)
        for (unsigned c=0;c<4;++c) {
            unsigned actual=bytes[4*((size_t)y*test.w+x)+c];
            unsigned expected=rife_expected(test,x,y,c);
            unsigned error=actual>expected?actual-expected:expected-actual;
            if (error>max_error) max_error=error;
            // Up to one UNORM code for bilinear filter and FP32 interpolation rounding.
            if (error>1) {
                fprintf(stderr,"RIFE %s pixel mismatch (%u,%u) BGRA %u: got %u expected %u\n",
                        test.name,x,y,c,actual,expected);
                ok=false;break;
            }
        }
    vkUnmapMemory(ctx->device,out.memory);
    if (ok) printf("PASS RIFE %s: %ux%u, %u pixels (max channel error %u)\n",
                   test.name,test.w,test.h,test.w*test.h,max_error);
    return ok;
}
static bool rife_render(Context *ctx,Shader vertex,Shader pixel,RifeCase test,
                        const PackedFixture *packed) {
    if (!valid_native_extent(test.w,test.h)) {
        fprintf(stderr,"Invalid native extent for RIFE\n");return false;
    }
    bool ok=false,in_flight=false;
    const uint32_t w=test.w,h=test.h;
    const VkDeviceSize output_size=(VkDeviceSize)4*w*h;
    const TextureSpec specs[RIFE_TEXTURE_COUNT]={
        {w,h,4,VK_FORMAT_B8G8R8A8_UNORM},{w,h,4,VK_FORMAT_B8G8R8A8_UNORM},
        {MODEL_W,MODEL_H,16,VK_FORMAT_R32G32B32A32_SFLOAT},
        {MODEL_W,MODEL_H,4,VK_FORMAT_R32_SFLOAT},
    };
    VkDevice d = ctx->device;
    Buffer uploads[RIFE_TEXTURE_COUNT] = {0}, readback = {0};
    Image inputs[RIFE_TEXTURE_COUNT] = {0}, output = {0};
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

    for (unsigned i=0;i<RIFE_TEXTURE_COUNT;++i) {
        TextureSpec spec=specs[i];
        VkDeviceSize input_size=(VkDeviceSize)spec.width*spec.height*spec.bytes_per_pixel;
        TRY(make_buffer(ctx,input_size,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,&uploads[i]));
        TRY(rife_upload(ctx,&uploads[i],i,spec,test.mode,packed));
        TRY(make_image(ctx,spec.width,spec.height,spec.format,
                       VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,&inputs[i]));
    }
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
    VkDescriptorSetLayoutBinding bindings[5];
    for (unsigned i=0;i<5;++i) {
        bindings[i]=(VkDescriptorSetLayoutBinding){i<4?i:7,
            i<4?VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE:VK_DESCRIPTOR_TYPE_SAMPLER,
            1,VK_SHADER_STAGE_FRAGMENT_BIT,NULL};
    }
    VkDescriptorSetLayoutCreateInfo dlci={
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=5,.pBindings=bindings,
    };
    VK_TRY(vkCreateDescriptorSetLayout(d,&dlci,NULL,&desc_layout));
    VkDescriptorPoolSize sizes[]={{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,4},{VK_DESCRIPTOR_TYPE_SAMPLER,1}};
    VkDescriptorPoolCreateInfo dpci={
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=2,.pPoolSizes=sizes,
    };
    VK_TRY(vkCreateDescriptorPool(d,&dpci,NULL,&desc_pool));
    VkDescriptorSetAllocateInfo dsai={
        .sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=desc_pool,
        .descriptorSetCount=1,.pSetLayouts=&desc_layout,
    };
    VK_TRY(vkAllocateDescriptorSets(d,&dsai,&set));
    VkDescriptorImageInfo infos[5]={0};
    for (unsigned i=0;i<4;++i) {
        infos[i]=(VkDescriptorImageInfo){.imageView=inputs[i].view,
                                          .imageLayout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    }
    infos[4].sampler=sampler;
    VkWriteDescriptorSet writes[5]={0};
    for (unsigned i=0;i<5;++i) {
        writes[i]=(VkWriteDescriptorSet){
            .sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=set,.dstBinding=bindings[i].binding,
            .descriptorCount=1,.descriptorType=bindings[i].descriptorType,.pImageInfo=&infos[i],
        };
    }
    vkUpdateDescriptorSets(d,5,writes,0,NULL);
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
         .module=fs,.pName="main"},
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
    for (unsigned i=0;i<RIFE_TEXTURE_COUNT;++i) upload_image(cmd,uploads[i],inputs[i],specs[i]);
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
    ok=rife_compare(ctx,readback,test);

cleanup:
    if (in_flight) {
        VkResult wait=vkDeviceWaitIdle(d);
        if (wait!=VK_SUCCESS&&wait!=VK_ERROR_DEVICE_LOST) {
            /* Diagnostic process safely leaks unknown live objects on error. */
            ctx->device=VK_NULL_HANDLE;ctx->instance=VK_NULL_HANDLE;
            return false;
        }
    }
    vkDestroyFence(d,fence,NULL);
    vkDestroyCommandPool(d,command_pool,NULL);
    vkDestroyPipeline(d,pipeline,NULL);
    vkDestroyShaderModule(d,vs,NULL); vkDestroyShaderModule(d,fs,NULL);
    vkDestroyFramebuffer(d,framebuffer,NULL); vkDestroyRenderPass(d,pass,NULL);
    vkDestroyPipelineLayout(d,layout,NULL);
    vkDestroyDescriptorPool(d,desc_pool,NULL); vkDestroyDescriptorSetLayout(d,desc_layout,NULL);
    vkDestroySampler(d,sampler,NULL);
    destroy_image(ctx,&output); destroy_buffer(ctx,&readback);
    for (unsigned i=0;i<RIFE_TEXTURE_COUNT;++i) { destroy_image(ctx,&inputs[i]); destroy_buffer(ctx,&uploads[i]); }
    return ok;
}

int main(int argc,char **argv) {
    if (argc!=3&&argc!=4) {
        fprintf(stderr,"usage: %s <trusted validated vertex dir> <trusted validated RIFE fragment dir> [known packed VARY fixture dir]\n",argv[0]);
        return EXIT_FAILURE;
    }
    /* Reject singular align-corners axes; production host must validate
     * matching native inputs/output and model grid before resource creation. */
    if (valid_native_extent(1,256)||valid_native_extent(384,1)||valid_native_extent(0,0))
        return EXIT_FAILURE;
    Context ctx={0};
    Shader vertex={0},fragment={0};
    PackedFixture packed={0};
    bool ok=(argc==3||load_fixture(argv[3],&packed))&&load_shader(argv[1],"vs_main",&vertex) &&
        load_shader(argv[2],"rife_compose",&fragment) && init(&ctx);
    if (ok) {
        /* Field images use sampled-image + transfer destination, no linear
         * filtering feature requirement (samplerless integer texelFetch). */
        VkFormat fields[]={VK_FORMAT_R32G32B32A32_SFLOAT,VK_FORMAT_R32_SFLOAT};
        for (unsigned i=0;i<2;++i) {
            VkFormatProperties props;
            vkGetPhysicalDeviceFormatProperties(ctx.physical,fields[i],&props);
            VkFormatFeatureFlags needed=VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT|VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
            if ((props.optimalTilingFeatures&needed)!=needed) {
                fprintf(stderr,"Required RIFE float32 field image format not supported\n");
                ok=false;break;
            }
        }
        for (size_t i=0;ok&&i<sizeof(rife_cases)/sizeof(rife_cases[0]);++i)
            ok=rife_render(&ctx,vertex,fragment,rife_cases[i],&packed);
    }
    if (ctx.device) vkDestroyDevice(ctx.device,NULL);
    if (ctx.instance) vkDestroyInstance(ctx.instance,NULL);
    free(vertex.words);free(fragment.words);free(packed.flow);free(packed.mask);
    return ok?EXIT_SUCCESS:EXIT_FAILURE;
}
