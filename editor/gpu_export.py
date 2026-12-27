"""Opt-in direct D3D11 export. Never present or read back the composite."""
import ctypes as c
from fractions import Fraction
from functools import lru_cache
import os
from pathlib import Path
import time

from . import ffmpeg_utils as fu

AVERROR_EOF = -541478725
P, I, S = c.c_void_p, c.c_int, c.c_char_p


@lru_cache(maxsize=1)
def nv12_code():
    from .gpu_d3d11 import compile_cs
    # Match the ordinary 8-bit OpenCV I420 conversion (limited 601, co-sited chroma).
    return compile_cs(b"""
    Texture2D<float4> src : register(t0);
    RWTexture2D<float> y : register(u0);
    RWTexture2D<float2> uv : register(u1);
    [numthreads(16,16,1)]
    void main(uint3 id : SV_DispatchThreadID) {
        uint2 pos = id.xy*2;
        uint w,h;
        src.GetDimensions(w,h);
        if (pos.x>=w || pos.y>=h) return;
        [unroll] for (uint i=0; i<4; i++) {
            uint2 p = pos+uint2(i%2,i/2);
            float3 rgb = round(src[p].rgb*255);
            float l = dot(rgb,float3(269484,528482,102760));
            y[p] = (16+floor(l/1048576+.5))/255;
            if (!i) {
                float u = dot(rgb,float3(-155188,-305135,460324));
                float v = dot(rgb,float3(460324,-385875,-74448));
                uv[pos/2] = (128+floor(float2(u,v)/1048576+.5))/255;
            }
        }
    }
    """, "export_nv12")


def libraries():
    import av
    directory = Path(av.__file__).resolve().parent.parent / "av.libs"
    # Only the binaries shipped with this copy of PyAV. The bridge checks ABI.
    def module(name):
        path, = directory.glob(name + "-*.dll")
        return c.CDLL(str(path))
    return module("avutil-60"), module("avcodec-62")


def check(rc):
    if rc < 0:
        raise RuntimeError(f"Native export error {rc} (0x{rc & 0xffffffff:08x})")


class Encoder:
    def __init__(self, gpu, size, fps, name, options):
        self.util, self.codec = libraries()
        lib = self.lib = c.CDLL(str(Path(__file__).with_name("astro_export.dll")))
        lib.astro_open.argtypes = [P, P, P, P, S, c.c_size_t, S, I, I, I, I, P]
        lib.astro_send.argtypes = [P, P, c.c_int64]
        lib.astro_receive.argtypes = [P, P, P, P]
        lib.astro_close.argtypes = [P]
        lib.astro_close.restype = None
        code = nv12_code()
        rate = Fraction(fu.rate_arg(fps))
        args = (S * (len(options)+1))(*(x.encode() for x in options))
        self.ptr = P()
        self.count = 0
        try:
            check(lib.astro_open(c.byref(self.ptr), self.util._handle, self.codec._handle, gpu,
                                 code, len(code), name.encode(), *size, rate.numerator, rate.denominator, args))
        except BaseException:
            self.close()
            raise

    def write(self, view, index, pipe):
        check(self.lib.astro_send(self.ptr, view, index))
        data, pts, key = P(), c.c_int64(), I()
        while True:
            n = self.lib.astro_receive(self.ptr, c.byref(data), c.byref(pts), c.byref(key))
            if n == AVERROR_EOF and view is None and self.count == index:
                return
            if n == 0 and view is not None:
                return
            check(n)
            if not n or pts.value != self.count:
                raise ValueError("Missing or reordered hardware packet")
            pipe.write(c.string_at(data, n), self.count, bool(key.value))
            self.count += 1

    def close(self):
        self.lib.astro_close(self.ptr)
        self.ptr = P()


def request(st):
    override = os.getenv("ASTROCUT_GPU_EXPORT")
    return override == "1" if override is not None else bool(st.get("gpu_export"))


def eligible(st, plan, filters, tags, order):
    hw = st.get("hw") or ""
    fmt = {"mp4_h264": "h264", "mp4_hevc": "hevc"}.get(st.get("format"))
    w, h = st["size"]
    return (fmt and hw in {fmt+"_"+backend for backend in ("qsv", "nvenc", "amf")}
            and 0 < w <= 4096 and 0 < h <= 2160 and not (w%2 or h%2)
            and st.get("bit_depth", 8) == 8 and st.get("pix_fmt", "yuv420p") == "yuv420p"
            and st.get("interp", "sampling") == "sampling"
            and not (filters or tags or order or st.get("use_proxies") or st.get("mrq")
                     or plan.cache
                     or (st.get("rate") and st["rate"][0] == "vbr2"))
            and (not st.get("profile") or str(st["profile"]).lower() in
                 (("baseline", "high", "main") if fmt == "h264" else ("main",)))
            and plan.plain and not plan.pr.settings.get("sdr709"))


def commands(cmd):
    # Keep exactly the scheduled FPS, audio mapping, metadata, TC and output.
    # The existing CLI supplies both the quality and bitrate options.
    start = cmd.index("-c:v")
    end = cmd.index("-pix_fmt", start)
    codec = cmd[start+1].split("_")[0]
    options = []
    for k, v in zip(cmd[start+2:end:2], cmd[start+3:end:2]):
        if k == "-tag:v":
            continue
        if k == "-look_ahead" and codec == "hevc":
            continue
        options.extend((k[1:].removesuffix(":v"), v))
    mux = (cmd[:cmd.index("rawvideo")] + ["nut"] + cmd[cmd.index("-i"):start]
           + ["-c:v", "copy"] + (["-tag:v", "hvc1"] if codec == "hevc" else []) + cmd[end+2:])
    # Both inputs are finite. Truncating at the shorter input can lose
    # the last scheduled picture when a mix ends between two frames.
    if cmd[end+2] == "-c:a" and "-shortest" in mux:
        mux.remove("-shortest")
    return options, mux


class Packets:
    """Carry exact timestamps across stdin, even for HEVC with negative parser DTS."""
    def __init__(self, pipe, name, size, fps):
        import av
        rate = Fraction(fu.rate_arg(fps))
        self.tick = 1/rate
        self.container = av.open(pipe, mode="w", format="nut")
        self.stream = self.container.add_mux_stream(name.split("_")[0], rate=rate, width=size[0],
                                                    height=size[1], time_base=self.tick)

    def write(self, data, index, key):
        import av
        packet = av.Packet(data)
        packet.stream = self.stream
        packet.time_base = self.tick
        packet.pts = packet.dts = index
        packet.duration = 1
        packet.is_keyframe = key
        self.container.mux(packet)


def verify(path, size, fps, count, audio):
    import av
    with av.open(path) as f:
        v = f.streams.video[0]
        tick = 1/Fraction(fu.rate_arg(fps))
        if ((v.width, v.height) != size or v.frames != count or v.start_time != 0
                or abs(v.duration*v.time_base - count*tick) > v.time_base
                or bool(f.streams.audio) != audio):
            raise ValueError("GPU export stream or timing mismatch")


class Stack:
    """Private decoders. Pin only the first device for the encoder across edits."""
    def __init__(self):
        self.streams = []
        self.paths = ()
        self.host = self.mixer = self.bridge = None
        self.marks = []

    def select(self, paths):
        from .gpu_preview import Stream
        if paths == self.paths:
            return
        if self.mixer:
            self.mixer.close()
            self.mixer = None
        for presenter, mark in self.marks:
            presenter.release_since(mark)
        self.marks.clear()
        self.bridge = None
        keep = 0
        for a, b in zip(self.paths, paths):
            if a != b:
                break
            keep += 1
        for s in self.streams[keep:]:
            if s is not self.host:
                s.close()
        self.streams = self.streams[:keep]
        for i in range(keep, len(paths)):
            if i == 0 and self.host and paths[i] == self.host.path:
                self.streams.append(self.host)
            else:
                self.streams.append(Stream())
        self.paths = paths

    def render(self, renderer, project, t, size):
        from .gpu_preview import scene
        from .gpu_composite import Mixer, SharedLayer
        reasons = []
        layers = scene(renderer, project, t, size, reasons, export_pass=True)
        if not layers:
            raise ValueError(", ".join(reasons) or "Unsupported sequence")
        self.select(tuple(x.media.path for x in layers))
        for s, x in zip(self.streams, layers):
            s.prepare(x.media, x.index, None, size, export_pass=True)
            if s.frame.color_range == 2 or s.frame.colorspace not in (1, 2, 5, 6):
                raise ValueError("Unsupported source range or matrix")
            s.presenter.convert(s.frame, x.curve)
        base = self.streams[0]
        if self.host is None:
            self.host = base
        p = base.presenter
        if base is not self.host and not self.bridge:
            self.marks = [(d, len(d.refs)) for d in (p, self.host.presenter)]
            self.bridge = SharedLayer(p, self.host.presenter)
        if len(layers) == 1 and layers[0].simple:
            return p.output, p.output_view
        if not self.mixer:
            self.mixer = Mixer([s.presenter for s in self.streams])
        self.mixer.draw(layers, renderer, project, present=False)
        return self.mixer.result, self.mixer.result_view

    def write(self, frame, encoder, i, pipe):
        from .gpu_composite import locked
        texture, view = frame
        if self.bridge is None:
            encoder.write(view, i, pipe)
        else:
            b = self.bridge
            with locked(b.writer, 0):
                b.source.copy(b.shared, texture)
                b.flush()
            with locked(b.reader, 1):
                encoder.write(b.view, i, pipe)

    def close(self):
        self.select(())
        if self.host:
            self.host.close()


def encode(job, plan, layers, times, count, size, fps, cmd, work, log):
    import subprocess
    from .render import Renderer
    options, mux = commands(cmd)
    renderer = Renderer(export=True)
    renderer.export_layers = layers
    stack = Stack()
    proc = encoder = packets = None
    start = time.monotonic()
    with open(log, "wb") as err:
        try:
            for i, (t, _, weight) in enumerate(times):
                if job.cancelled:
                    raise InterruptedError()
                if weight > 1e-3:
                    raise ValueError("Interpolated output")
                frame = stack.render(renderer, plan.pr, t, size)
                if not i:
                    encoder = Encoder(stack.host.presenter.dev, size, fps, cmd[cmd.index("-c:v")+1], options)
                    proc = fu.popen_in(mux, 1 << 20, stderr=err, stdout=subprocess.DEVNULL, cwd=work)
                    packets = Packets(proc.stdin, cmd[cmd.index("-c:v")+1], size, fps)
                stack.write(frame, encoder, i, packets)
                if i % 5 == 0:
                    job.progress.emit((i+1)/count, f"GPU • Frame {i+1}/{count}")
            if job.cancelled:
                raise InterruptedError()
            if not encoder or i+1 != count:
                raise ValueError("Unexpected frame count")
            encoder.write(None, count, packets)
            packets.container.close()
            packets = None
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("GPU mux failed")
            verify(cmd[-1], size, fps, count, "-c:a" in mux)
            return time.monotonic()-start
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
            if proc:
                for resource in (packets.container if packets else None, proc.stdin):
                    if resource is not None:
                        try:
                            resource.close()
                        except (OSError, ValueError):
                            pass
            if encoder:
                encoder.close()
            stack.close()
            renderer.clear()
