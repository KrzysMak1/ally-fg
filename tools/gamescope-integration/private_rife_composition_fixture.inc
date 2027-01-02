    // Synthetic neutral frames and constant flow/mask, no learned model.
    constexpr uint32_t w=4,h=2;constexpr size_t pixels=w*h,fb=384*256*4*sizeof(float),mb=384*256*sizeof(float);
    {
        Buffer upload_a(pixels*4,VK_BUFFER_USAGE_TRANSFER_SRC_BIT),upload_b(pixels*4,VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
        Buffer flow_upload(fb,VK_BUFFER_USAGE_TRANSFER_SRC_BIT),mask_upload(mb,VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
        Buffer download(pixels*4,VK_BUFFER_USAGE_TRANSFER_DST_BIT);
        auto* ab=static_cast<uint8_t*>(upload_a.map);auto* bb=static_cast<uint8_t*>(upload_b.map);
        for(size_t i=0;i<pixels;++i){for(unsigned c=0;c<3;++c){ab[i*4+c]=uint8_t(i*17+c*13);bb[i*4+c]=uint8_t(200-i*17-c*13);}ab[i*4+3]=0;bb[i*4+3]=85;}
        gamescope::Rc<CVulkanTexture> composite=new CVulkanTexture(w,h,true);
        gamescope::Rc<CVulkanTexture> a=new CVulkanTexture(w,h,false),b=new CVulkanTexture(w,h,false);
        gamescope::Rc<CVulkanTexture> out=new CVulkanTexture(w,h,false,VK_FORMAT_B8G8R8A8_UNORM,true);
        gamescope::Rc<CVulkanTexture> flow=new CVulkanTexture(384,256,false,VK_FORMAT_R32G32B32A32_SFLOAT);
        gamescope::Rc<CVulkanTexture> mask=new CVulkanTexture(384,256,false,VK_FORMAT_R32_SFLOAT);
        INIT(VkSamplerCreateInfo,si,VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO);si.magFilter=si.minFilter=VK_FILTER_LINEAR;si.mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST;
        si.addressModeU=si.addressModeV=si.addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        VkSampler sampler{};OK(vkCreateSampler(g_device.dev,&si,nullptr,&sampler));
        std::array<VkDescriptorSetLayoutBinding,6> bindings{};
        for(uint32_t i=0;i<4;++i)bindings[i]={i,VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
        bindings[4]={4,VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};bindings[5]={7,VK_DESCRIPTOR_TYPE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
        INIT(VkDescriptorSetLayoutCreateInfo,dl,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO);dl.bindingCount=bindings.size();dl.pBindings=bindings.data();
        VkDescriptorSetLayout set_layout{};OK(vkCreateDescriptorSetLayout(g_device.dev,&dl,nullptr,&set_layout));
        INIT(VkPipelineLayoutCreateInfo,pl,VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO);pl.setLayoutCount=1;pl.pSetLayouts=&set_layout;
        VkPipelineLayout layout{};OK(vkCreatePipelineLayout(g_device.dev,&pl,nullptr,&layout));
        INIT(VkShaderModuleCreateInfo,sm,VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO);sm.codeSize=size;sm.pCode=code.data();VkShaderModule shader{};OK(vkCreateShaderModule(g_device.dev,&sm,nullptr,&shader));
        INIT(VkComputePipelineCreateInfo,cp,VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO);cp.layout=layout;cp.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
        cp.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;cp.stage.module=shader;cp.stage.pName="main";VkPipeline pipeline{};OK(vkCreateComputePipelines(g_device.dev,VK_NULL_HANDLE,1,&cp,nullptr,&pipeline));
        const std::array<VkDescriptorPoolSize,3> sizes{{{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,4},{VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,1},{VK_DESCRIPTOR_TYPE_SAMPLER,1}}};
        INIT(VkDescriptorPoolCreateInfo,di,VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO);di.maxSets=1;di.poolSizeCount=sizes.size();di.pPoolSizes=sizes.data();
        VkDescriptorPool dp{};OK(vkCreateDescriptorPool(g_device.dev,&di,nullptr,&dp));
        INIT(VkDescriptorSetAllocateInfo,da,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO);da.descriptorPool=dp;da.descriptorSetCount=1;da.pSetLayouts=&set_layout;
        VkDescriptorSet set{};OK(vkAllocateDescriptorSets(g_device.dev,&da,&set));
        std::array<VkDescriptorImageInfo,6> info{{{VK_NULL_HANDLE,a->srgbView(),VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,b->srgbView(),VK_IMAGE_LAYOUT_GENERAL},
          {VK_NULL_HANDLE,flow->srgbView(),VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,mask->srgbView(),VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,out->srgbView(),VK_IMAGE_LAYOUT_GENERAL},{sampler,VK_NULL_HANDLE,VK_IMAGE_LAYOUT_UNDEFINED}}};
        std::array<VkWriteDescriptorSet,6> writes{};
        for(size_t i=0;i<6;++i){writes[i].sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;writes[i].dstSet=set;writes[i].dstBinding=bindings[i].binding;
            writes[i].descriptorCount=1;writes[i].descriptorType=bindings[i].descriptorType;writes[i].pImageInfo=&info[i];}
        vkUpdateDescriptorSets(g_device.dev,writes.size(),writes.data(),0,nullptr);
        auto begin=[&]{INIT(VkCommandBufferBeginInfo,bi,VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO);OK(vkBeginCommandBuffer(cmd,&bi));};
        auto finish=[&]{stock.insertBarrier(true);OK(vkEndCommandBuffer(cmd));INIT(VkSubmitInfo,sub,VK_STRUCTURE_TYPE_SUBMIT_INFO);sub.commandBufferCount=1;sub.pCommandBuffers=&cmd;
            OK(vkQueueSubmit(queue,1,&sub,fence));OK(vkWaitForFences(g_device.dev,1,&fence,VK_TRUE,5000000000ull));};
        auto reset=[&]{stock.reset_after_fence();OK(vkResetFences(g_device.dev,1,&fence));};
        // Actual first submission produces the private images. A/B refs remain
        // until real fence + reset. All subsequent use is the same queue.
        begin();stock.copyBufferToImage(upload_a.buffer,0,0,composite);stock.copyImage(composite,a);
        stock.copyBufferToImage(upload_b.buffer,0,0,composite);stock.copyImage(composite,b);
        finish();assert(a->GetRefCount()>1&&b->GetRefCount()>1);reset();assert(a->GetRefCount()==1&&b->GetRefCount()==1);
        for(unsigned pass=0;pass<3;++pass){
            auto* f=static_cast<float*>(flow_upload.map);auto* m=static_cast<float*>(mask_upload.map);
            for(size_t i=0;i<384u*256;++i){f[i*4]=pass==0?383.f/3:0;f[i*4+1]=0;f[i*4+2]=pass==1?-383.f/3:0;f[i*4+3]=0;m[i]=pass==0?1:pass==1?0:0.5f;}
            begin();stock.copyBufferToImage(flow_upload.buffer,0,0,flow);stock.copyBufferToImage(mask_upload.buffer,0,0,mask);finish();reset();
            begin();
            assert(!stock.AllyPreparePrivateRifeComposition(a,a,out));assert(!stock.AllyPreparePrivateRifeComposition(a,b,a));
            {auto extra=a;assert(!stock.AllyPreparePrivateRifeComposition(a,b,out));}
            assert(stock.AllyPreparePrivateRifeComposition(a,b,out));
            assert(a->GetRefCount()==2&&b->GetRefCount()==2&&out->GetRefCount()==2);
            // Field textures are independent test-only owned resources. They
            // remain in this scope through actual fence; no production receipt.
            std::array<VkImageMemoryBarrier,2> field_barriers{};
            for(size_t i=0;i<2;++i){auto& bar=field_barriers[i];bar.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
                bar.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;bar.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;bar.oldLayout=bar.newLayout=VK_IMAGE_LAYOUT_GENERAL;
                bar.srcQueueFamilyIndex=bar.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;bar.image=i?mask->vkImage():flow->vkImage();bar.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};}
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,nullptr,0,nullptr,2,field_barriers.data());
            vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,nullptr);vkCmdDispatch(cmd,1,1,1);
            assert(stock.AllyMarkPrivateRifeCompositionWritten(out.get()));stock.readback(out,download.buffer);
            INIT(VkMemoryBarrier,hb,VK_STRUCTURE_TYPE_MEMORY_BARRIER);hb.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;hb.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&hb,0,nullptr,0,nullptr);
            finish();assert(a->GetRefCount()==2&&b->GetRefCount()==2&&out->GetRefCount()>1);
            uint8_t* result=static_cast<uint8_t*>(download.map);
            for(uint32_t y=0;y<h;++y)for(uint32_t x=0;x<w;++x){auto i=y*w+x;
                for(unsigned channel=0;channel<3;++channel){
                    int expected=pass==0?ab[(y*w+std::min(x+1,w-1))*4+channel]:
                       pass==1?bb[(y*w+(x?x-1:0))*4+channel]:(int(ab[i*4+channel])+bb[i*4+channel])/2;
                    assert(std::abs(int(result[i*4+channel])-expected)<=1);
                }
                assert(result[4*i+3]==255);
            }
            reset();assert(a->GetRefCount()==1&&b->GetRefCount()==1&&out->GetRefCount()==1);
        }
        vkDestroyDescriptorPool(g_device.dev,dp,nullptr);vkDestroyPipeline(g_device.dev,pipeline,nullptr);vkDestroyShaderModule(g_device.dev,shader,nullptr);
        vkDestroyPipelineLayout(g_device.dev,layout,nullptr);vkDestroyDescriptorSetLayout(g_device.dev,set_layout,nullptr);vkDestroySampler(g_device.dev,sampler,nullptr);
    }
    vkDestroyFence(g_device.dev,fence,nullptr);vkDestroyCommandPool(g_device.dev,pool,nullptr);
    vkDestroyDevice(g_device.dev,nullptr);vkDestroyInstance(instance,nullptr);
    std::puts("PASS 3 private RIFE synthetic field cases / 24 pixels; separate actual submit/fence/reset and exact A/B/output refs");
}
