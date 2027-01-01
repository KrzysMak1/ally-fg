/* Neutral output-write proof only: no ORT library, Run, model or device. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stddef.h>
#include "native_rife_stream.c"

int main(void)
{
    float *fields=malloc(OUTPUT_FLOATS*sizeof(*fields));
    assert(fields);
    /* Handles are opaque identity tokens only; neither is dereferenced. */
    max_align_t tokens[3];
    OrtValue *flow=(OrtValue*)&tokens[0],*mask=(OrtValue*)&tokens[1];
    OrtValue *outputs[2]={flow,mask};

    /* RED control: prior zero-fill strategy accepts untouched output. */
    memset(fields,0,OUTPUT_FLOATS*sizeof(*fields));
    assert(valid_candidate(outputs,flow,mask,fields));
    puts("RED control: zero-filled untouched fields previously accepted");

    poison_outputs(fields);
    assert(!valid_candidate(outputs,flow,mask,fields));
    /* Only first four planes were written, fifth plane untouched. */
    for (size_t i=0;i<4u*PIXELS;++i) fields[i]=0.0f;
    assert(!valid_candidate(outputs,flow,mask,fields));
    for (size_t i=4u*PIXELS;i<OUTPUT_FLOATS;++i) fields[i]=0.5f;
    assert(valid_candidate(outputs,flow,mask,fields));
    puts("GREEN: untouched and partial fields rejected, complete fields accepted");

    /* Next run must not inherit any candidate from the prior valid run. */
    poison_outputs(fields);
    for (size_t i=0;i<OUTPUT_FLOATS-1;++i) fields[i]=0.0f;
    assert(!valid_candidate(outputs,flow,mask,fields));
    fields[OUTPUT_FLOATS-1]=0.5f;
    assert(valid_candidate(outputs,flow,mask,fields));
    outputs[1]=(OrtValue*)&tokens[2];
    assert(!valid_candidate(outputs,flow,mask,fields));
    outputs[1]=mask;
    assert(valid_candidate(outputs,flow,mask,fields));
    puts("GREEN: stale final element and changed output handle rejected");

    free(fields);
    return 0;
}
