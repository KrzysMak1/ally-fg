#version 450
#extension GL_EXT_samplerless_texture_functions : require
// GPU composition ONLY: fields come from the validated NPU RIFE midpoint model.
// Independent ABI, NOT DualPyr: offsets are backward gathers in model pixels.
layout(set = 0, binding = 0) uniform texture2D frameA;
layout(set = 0, binding = 1) uniform texture2D frameB;
layout(set = 0, binding = 2) uniform texture2D flowField; // RGBA32F: Ax, Ay, Bx, By
layout(set = 0, binding = 3) uniform texture2D maskField; // R32F: already sigmoid, A weight
layout(set = 0, binding = 7) uniform sampler linearClamp;
layout(location = 0) in vec2 vertexUV; // Matches shared fullscreen VS; use exact fragment centers.
layout(location = 0) out vec4 color;

void main() {
    // Host contract: output and both native frame extents match, each axis >=2;
    // both model textures are 384x256. Positive-height viewport at origin.
    vec2 nativeLast = vec2(textureSize(frameA, 0) - ivec2(1));
    ivec2 modelLastI = textureSize(flowField, 0) - ivec2(1);
    vec2 modelLast = vec2(modelLastI);
    vec2 nativeIndex = gl_FragCoord.xy - vec2(0.5);

    // align_corners=True: native corners land exactly on the model corners.
    vec2 modelIndex = clamp(nativeIndex * modelLast / nativeLast, vec2(0.0), modelLast);
    ivec2 lo = ivec2(floor(modelIndex));
    ivec2 hi = min(lo + ivec2(1), modelLastI);
    vec2 t = modelIndex - vec2(lo);
    ivec2 topRight = ivec2(hi.x, lo.y);
    ivec2 bottomLeft = ivec2(lo.x, hi.y);

    // Interpolate model fields explicitly. Float32 texture linear-filter support
    // is not required: these are integer texel fetches with clamped neighbors.
    vec4 flowTop = mix(texelFetch(flowField, lo, 0),
                       texelFetch(flowField, topRight, 0), t.x);
    vec4 flowBottom = mix(texelFetch(flowField, bottomLeft, 0),
                          texelFetch(flowField, hi, 0), t.x);
    vec4 flow = mix(flowTop, flowBottom, t.y);
    float maskTop = mix(texelFetch(maskField, lo, 0).r,
                        texelFetch(maskField, topRight, 0).r, t.x);
    float maskBottom = mix(texelFetch(maskField, bottomLeft, 0).r,
                           texelFetch(maskField, hi, 0).r, t.x);
    float aWeight = clamp(mix(maskTop, maskBottom, t.y), 0.0, 1.0);

    // Convert backward model-space offsets to native-space offsets with aligned
    // corners, not half-flow and not a width/height-only scale. Clamp positions
    // to border texel centers before conversion to normalized Vulkan UV.
    vec2 nativePerModel = nativeLast / modelLast;
    vec2 aIndex = clamp(nativeIndex + flow.xy * nativePerModel, vec2(0.0), nativeLast);
    vec2 bIndex = clamp(nativeIndex + flow.zw * nativePerModel, vec2(0.0), nativeLast);
    vec2 aUV = (aIndex + vec2(0.5)) / (nativeLast + vec2(1.0));
    vec2 bUV = (bIndex + vec2(0.5)) / (nativeLast + vec2(1.0));
    vec3 a = textureLod(sampler2D(frameA, linearClamp), aUV, 0.0).rgb;
    vec3 b = textureLod(sampler2D(frameB, linearClamp), bUV, 0.0).rgb;
    color = vec4(mix(b, a, aWeight), 1.0);
}
