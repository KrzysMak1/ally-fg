/* Opt-in native RIFE streaming diagnostic, existing VitisAI-only session.
 * Host tensors are staging buffers, never a CPU inference backend. */
#define _POSIX_C_SOURCE 200809L
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "onnxruntime_c_api.h"
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__ > 0)
#error "Native field validation requires strict IEEE NaN semantics"
#endif
#if ORT_API_VERSION != 25
#error "Use the reviewed upstream ORT v1.25.0 C headers"
#endif
#define PIXELS (384u*256u)
#define INPUT_FLOATS (6u*PIXELS)
#define OUTPUT_FLOATS (5u*PIXELS)
#define HEADER 48u
#define MAX_PAIRS 32u
#define MAX_NS UINT64_C(30000000000)
static int ok(const OrtApi *a,OrtStatus *s) {
    if (!s) return 1;
    a->ReleaseStatus(s);
    return 0;
}
#define CHECK(call) do { if (!ok(api,(call))) { phase=#call; goto done; } } while (0)
static uint64_t get64(const unsigned char *p) {
    uint64_t v=0;
    for (unsigned i=0;i<8;++i) v|=(uint64_t)p[i]<<(8*i);
    return v;
}
static uint32_t get32(const unsigned char *p) {
    uint32_t v=0;
    for (unsigned i=0;i<4;++i) v|=(uint32_t)p[i]<<(8*i);
    return v;
}
static void put32(unsigned char *p,uint32_t v) {
    for (unsigned i=0;i<4;++i) p[i]=(unsigned char)(v>>(8*i));
}
static int deadline_ok(uint64_t deadline) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC,&t) || t.tv_sec<0 || t.tv_nsec<0) return 0;
    uint64_t now=(uint64_t)t.tv_sec*UINT64_C(1000000000)+(uint64_t)t.tv_nsec;
    return deadline>now && deadline-now<=MAX_NS;
}
static int valid_inputs(const float *p) {
    for (size_t i=0;i<INPUT_FLOATS;++i)
        if (!isfinite(p[i]) || p[i]<0.0f || p[i]>1.0f) return 0;
    return 1;
}
/* Every output element must be written by each run. A zero fill is not
 * evidence because zero is valid in both flow and mask. */
static void poison_outputs(float *p) {
    for (size_t i=0;i<OUTPUT_FLOATS;++i) p[i]=NAN;
}
static int valid_outputs(const float *p) {
    for (size_t i=0;i<OUTPUT_FLOATS;++i) {
        size_t c=i/PIXELS;
        float value=p[i];
        if (!isfinite(value)) return 0;
        if (c==4) {
            if (value<0.0f || value>1.0f) return 0;
        } else if (fabsf(value)>(c%2 ? 255.0f : 383.0f)) return 0;
    }
    return 1;
}
static int valid_candidate(OrtValue *const outputs[2],OrtValue *flow,OrtValue *mask,const float *p) {
    return outputs[0]==flow && outputs[1]==mask && valid_outputs(p);
}
int native_rife_stream(const OrtApi *api,OrtSession *session,const char *cache) {
    OrtMemoryInfo *memory=NULL;
    OrtValue *a=NULL,*b=NULL,*flow=NULL,*mask=NULL;
    OrtValue *outputs[2]={NULL,NULL};
    OrtRunOptions *run=NULL;
    float *inputs_data=NULL,*outputs_data=NULL;
    const OrtValue *inputs[2];
    const char *input_names[]={"a","b"},*output_names[]={"flow","mask"};
    int64_t rgb_dims[]={1,3,256,384},flow_dims[]={1,4,256,384},mask_dims[]={1,1,256,384};
    unsigned char header[HEADER];
    uint64_t generation=0,last_pair=0,last_b=0;
    unsigned count=0;
    int success=0;
    const char *phase="stream host ABI";
    const uint16_t endian=1;
    if (sizeof(float)!=4 || FLT_RADIX!=2 || FLT_MANT_DIG!=24 || FLT_MAX_EXP!=128 ||
        *(const unsigned char*)&endian!=1) goto done;
    if (!api->CreateCpuMemoryInfo || !api->ReleaseMemoryInfo ||
        !api->CreateTensorWithDataAsOrtValue || !api->ReleaseValue ||
        !api->CreateRunOptions || !api->ReleaseRunOptions ||
        !api->RunOptionsEnableProfiling || !api->RunOptionsDisableProfiling || !api->Run)
        goto done;
    phase="compiler report authorization";
    unsigned char go[3];
    if (fread(go,1,sizeof(go),stdin)!=sizeof(go) || memcmp(go,"GO\n",3)) goto done;
    phase="bounded host staging";
    inputs_data=calloc(INPUT_FLOATS,sizeof(float));
    outputs_data=calloc(OUTPUT_FLOATS,sizeof(float));
    if (!inputs_data || !outputs_data) goto done;
    CHECK(api->CreateCpuMemoryInfo(OrtArenaAllocator,OrtMemTypeDefault,&memory));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,inputs_data,3u*PIXELS*sizeof(float),
                                             rgb_dims,4,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&a));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,inputs_data+3u*PIXELS,3u*PIXELS*sizeof(float),
                                             rgb_dims,4,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&b));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,outputs_data,4u*PIXELS*sizeof(float),
                                             flow_dims,4,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&flow));
    CHECK(api->CreateTensorWithDataAsOrtValue(memory,outputs_data+4u*PIXELS,PIXELS*sizeof(float),
                                             mask_dims,4,ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT,&mask));
    inputs[0]=a; inputs[1]=b; outputs[0]=flow; outputs[1]=mask;
    for (;;) {
        phase="pair request";
        size_t got=fread(header,1,HEADER,stdin);
        if (!got && feof(stdin) && !ferror(stdin) && count>0) { success=1; break; }
        if (got!=HEADER || count>=MAX_PAIRS || memcmp(header,"RFS1",4) ||
            get32(header+4)!=INPUT_FLOATS*sizeof(float)) goto done;
        uint64_t gen=get64(header+8),pair=get64(header+16),first=get64(header+24),
                 second=get64(header+32),deadline=get64(header+40);
        if (!gen || !pair || !first || second<=first ||
            (count && (gen!=generation || pair<=last_pair || first<last_b)) ||
            !deadline_ok(deadline)) goto done;
        generation=gen; last_pair=pair; last_b=second;
        if (fread(inputs_data,sizeof(float),INPUT_FLOATS,stdin)!=INPUT_FLOATS ||
            !valid_inputs(inputs_data) || !deadline_ok(deadline)) goto done;
        phase="per-pair profile prefix";
        char prefix[4096];
        int n=snprintf(prefix,sizeof(prefix),"%s/rife_%" PRIu64 "_%" PRIu64,cache,gen,pair);
        if (n<0 || (size_t)n>=sizeof(prefix)) goto done;
        poison_outputs(outputs_data);
        CHECK(api->CreateRunOptions(&run));
        CHECK(api->RunOptionsEnableProfiling(run,prefix));
        CHECK(api->Run(session,run,input_names,inputs,2,output_names,2,outputs));
        phase="pair output validation";
        if (!valid_candidate(outputs,flow,mask,outputs_data) || !deadline_ok(deadline)) goto done;
        /* Private candidate only; supervisor verifies before ACK. */
        memcpy(header,"RFR1",4);
        put32(header+4,OUTPUT_FLOATS*sizeof(float));
        phase="private candidate write";
        if (fwrite(header,1,HEADER,stdout)!=HEADER ||
            fwrite(outputs_data,sizeof(float),OUTPUT_FLOATS,stdout)!=OUTPUT_FLOATS || fflush(stdout))
            goto done;
        phase="supervisor profile acknowledgement";
        if (fgetc(stdin)!='A' || !deadline_ok(deadline)) goto done;
        CHECK(api->RunOptionsDisableProfiling(run));
        api->ReleaseRunOptions(run); run=NULL;
        ++count;
    }
done:
    if (run) api->ReleaseRunOptions(run);
    if (outputs[0] && outputs[0]!=flow && outputs[0]!=mask && outputs[0]!=a && outputs[0]!=b) api->ReleaseValue(outputs[0]);
    if (outputs[1] && outputs[1]!=flow && outputs[1]!=mask && outputs[1]!=a && outputs[1]!=b && outputs[1]!=outputs[0])
        api->ReleaseValue(outputs[1]);
    if (mask) api->ReleaseValue(mask);
    if (flow) api->ReleaseValue(flow);
    if (b) api->ReleaseValue(b);
    if (a) api->ReleaseValue(a);
    if (memory) api->ReleaseMemoryInfo(memory);
    free(outputs_data); free(inputs_data);
    if (!success) fprintf(stderr,"HOLD: native stream %s\n",phase);
    return success;
}
