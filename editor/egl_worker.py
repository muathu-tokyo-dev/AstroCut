"""Isolated EGL process. A complete frame is published only after readback."""
import json
import mmap
import os
import sys

import moderngl as gl

VERT = """
#version 330
void main() {
    vec2 v = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(v * 2.0 - 1.0, 0, 1);
}
"""
FRAG = """
#version 330
uniform sampler2D src, base, curve;
uniform vec4 rect;
uniform float opacity;
uniform int mode, flags;
out vec4 pixel;

// Bytes are BGR throughout. Apply source-space effects before interpolation.
vec3 grade(vec3 c) {
    ivec3 i = ivec3(c * 255.0 + 0.5);
    vec3 v = vec3(texelFetch(curve, ivec2(i.x,0),0).r,
                  texelFetch(curve, ivec2(i.y,0),0).g,
                  texelFetch(curve, ivec2(i.z,0),0).b);
    if ((flags & 4) != 0)
        v = vec3(floor(dot(v,vec3(.0722,.7152,.2126))*255.0+.5)/255.0);
    return v;
}
vec3 tap(ivec2 p, ivec2 size) {
    return grade(texelFetch(src,clamp(p,ivec2(0),size-1),0).rgb);
}
vec3 layer(vec2 uv) {
    if ((flags & 1) != 0) uv.x = 1.0-uv.x;
    if ((flags & 2) != 0) uv.y = 1.0-uv.y;
    if ((flags & 8) == 0) return texture(src,uv).rgb;
    ivec2 size = textureSize(src,0);
    vec2 q = uv * vec2(size) - 0.5;
    if (all(equal(rect.zw,vec2(size)))) return tap(ivec2(floor(q+.5)),size);
    ivec2 p = ivec2(floor(q));
    vec2 f = fract(q);
    return mix(mix(tap(p,size),tap(p+ivec2(1,0),size),f.x),
               mix(tap(p+ivec2(0,1),size),tap(p+ivec2(1),size),f.x),f.y);
}
void main() {
    vec3 a = texelFetch(base,ivec2(gl_FragCoord.xy),0).rgb;
    vec2 uv = (gl_FragCoord.xy - rect.xy) / rect.zw;
    if (any(lessThan(uv,vec2(0))) || any(greaterThanEqual(uv,vec2(1)))) {
        pixel = vec4(a,1);
        return;
    }
    vec3 b = mode == -1 ? grade(a) : layer(uv);
    if (mode == 1) b *= a;
    if (mode == 2) b = a+b-a*b;
    if (mode == 3) b = min(a,b);
    if (mode == 4) b = max(a,b);
    if (mode == 5) b = abs(a-b);
    if (mode == 6) b = a+b-2.0*a*b;
    vec3 result = mode == 7 ? a+b*opacity : mix(a,b,opacity);
    pixel = vec4(floor(clamp(result,0.0,1.0)*255.0+.5)/255.0,1);
}
"""


class Pipeline:
    def __init__(self):
        ctx = self.ctx = gl.create_standalone_context(backend="egl", require=330)
        self.name = ctx.info["GL_RENDERER"]
        if any(x in self.name.lower() for x in ("llvmpipe", "softpipe", "swrast", "swiftshader")):
            if os.getenv("ASTROCUT_TEST_SOFTWARE_GL") != "1":
                raise RuntimeError("Software OpenGL")
        self.program = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
        self.vao = ctx.vertex_array(self.program, [])
        for unit, name in enumerate(("src", "base", "curve")):
            self.program[name].value = unit
        self.curve = ctx.texture((256, 1), 3)
        self.targets = []
        self.sources = {}

    def draw(self, data, size, layers, offset):
        ctx = self.ctx
        if not self.targets or self.targets[0][0].size != size:
            for tex, fb in self.targets:
                fb.release()
                tex.release()
            self.targets = []
            for _ in range(2):
                tex = ctx.texture(size, 4)
                self.targets.append((tex, ctx.framebuffer([tex])))
        needed = {tuple(row[0]) for row in layers}
        for key in self.sources.keys() - needed:
            self.sources.pop(key).release()
        self.targets[0][1].clear(0, 0, 0, 1)
        for i, (dims, rect, mode, opacity, flags) in enumerate(layers):
            dims = tuple(dims)
            if dims not in self.sources:
                tex = ctx.texture(dims, 3)
                tex.repeat_x = tex.repeat_y = False
                self.sources[dims] = tex
            src = self.sources[dims]
            if mode != -1:
                end = offset + dims[0]*dims[1]*3
                src.write(data[offset:end], alignment=1)
                offset = end
            self.curve.write(data[offset:offset+768], alignment=1)
            offset += 768
            src.use(0)
            self.targets[i % 2][0].use(1)
            self.curve.use(2)
            fb = self.targets[(i+1) % 2][1]
            fb.use()
            self.program["rect"].value = rect
            self.program["mode"].value = mode
            self.program["opacity"].value = opacity
            self.program["flags"].value = flags
            self.vao.render(vertices=3)
        fb.read_into(data, components=4, alignment=1)
        if ctx.error != "GL_NO_ERROR":
            raise RuntimeError("OpenGL draw failed")


if __name__ == "__main__":
    pipe = Pipeline()
    buf = memoryview(mmap.mmap(int(sys.argv[1]), 0))
    # Finish lazy driver compilation before the preview watchdog starts.
    probe = memoryview(bytearray(4096))
    pipe.draw(probe, (8, 8), [((8, 8), (0, 0, 8, 8), 0, 1., 8)], 0)
    print(json.dumps(pipe.name), flush=True)
    for line in sys.stdin:
        n = int(line)
        size, layers = json.loads(bytes(buf[:n]))
        pipe.draw(buf, tuple(size), layers, n)
        print("OK", flush=True)
