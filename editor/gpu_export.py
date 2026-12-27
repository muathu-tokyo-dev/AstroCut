"""Direct D3D11 export. Never present or read back the composite."""
import ctypes as c
from fractions import Fraction
from functools import lru_cache
import os
from .gpu_decode import Device, Decoder, Frame, libraries, check
import time

from . import ffmpeg_utils as fu

AVERROR_EOF = -541478725
P, I, S = c.c_void_p, c.c_int, c.c_char_p


@lru_cache(maxsize=2)
def nv12_code(depth=8):
    from .gpu_d3d11 import compile_cs
    # Match the ordinary 8-bit OpenCV I420 conversion (limited 601, co-sited chroma).
    src = b"""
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
    """
    if depth == 10:
        from .gpu_color import encode_code
        return encode_code(0)
    return compile_cs(src, "export_nv12")


class Encoder:
    def __init__(self, gpu, size, fps, name, options, depth=8, hdr=0):
        self.lib, self.util, self.codec = libraries()
        lib = self.lib
        from .gpu_color import encode_code
        code = encode_code(hdr) if hdr else nv12_code(depth)
        self.bframes = 0 if "baseline" in options else 2
        self.next_pts = 0
        self.pending = set()
        self.last_dts = None
        rate = Fraction(fu.rate_arg(fps))
        args = (S * (len(options)+1))(*(x.encode() for x in options))
        self.ptr = P()
        self.count = 0
        try:
            check(lib.astro_open_v2(c.byref(self.ptr), self.util._handle, self.codec._handle, gpu,
                                 code, len(code), name.encode(), *size, rate.numerator, rate.denominator, args,
                                 self.bframes, depth, hdr))
        except BaseException:
            self.close()
            raise

    def write(self, view, index, pipe):
        if isinstance(view, Frame):
            copy = self.lib.astro_copy10 if view.depth == 10 else self.lib.astro_copy8
            check(copy(self.ptr, view.texture, view.slice, index))
        else:
            check(self.lib.astro_send(self.ptr, view, index))
        data, pts, dts, key = P(), c.c_int64(), c.c_int64(), I()
        while True:
            n = self.lib.astro_receive_v2(self.ptr, c.byref(data), c.byref(pts), c.byref(dts), c.byref(key))
            if n == AVERROR_EOF and view is None and self.count == self.next_pts == index:
                return
            if n == 0 and view is not None:
                return
            check(n)
            t, dt = pts.value, dts.value
            if (not n or t < self.next_pts or t in self.pending or t > index
                    or dt > t or dt < -16 or (self.last_dts is not None and dt <= self.last_dts)
                    or len(self.pending) > 32):
                raise ValueError("Invalid packet order or timestamp")
            self.last_dts = dt
            self.pending.add(t)
            while self.next_pts in self.pending:
                self.pending.remove(self.next_pts)
                self.next_pts += 1
            pipe.write(c.string_at(data, n), t, dt, bool(key.value))
            self.count += 1

    def close(self):
        self.lib.astro_close(self.ptr)
        self.ptr = P()


class Prepared:
    """Move an entire device and encoder together after the audio-prep overlap."""
    def __init__(self, st, fps, opts):
        self.encoder = None
        self.device = Device()
        try:
            cmd = fu.encode_command(st["format"], *st["size"], fps, "-", "",
                                    crf=st.get("crf", 19), hw=st["hw"], opts=opts)
            self.options, _ = commands(cmd)
            self.encoder = Encoder(self.device.gpu, st["size"], fps, st["hw"], self.options,
                                   st.get("bit_depth", 8), st.get("hdr", 0))
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.encoder:
            self.encoder.close()
        self.device.close()


def hdr_source(pr, st):
    a, b = st["range"]
    return any(x.enabled and x.kind == "video" and x.start < b and x.end > a
               and x.path in pr.media and pr.media[x.path].video_format.get("color_transfer")
               in ("smpte2084", "arib-std-b67") for x in pr.clips)


def request(st, pr=None):
    override = os.getenv("ASTROCUT_GPU_EXPORT")
    if override in ("0", "1"):
        return override == "1"
    if st.get("bit_depth") == 10:
        return st.get("gpu_mode") != "off"
    if st.get("gpu_mode") != "auto":
        return bool(st.get("gpu_export"))
    if pr is None or not (st.get("hw") or "").endswith("_qsv"):
        return False
    a, b = st["range"]
    clips = [x for x in pr.clips if x.enabled and x.start < b and x.end > a and x.kind != "audio"]
    video = [x for x in clips if x.kind == "video"]
    if not video or any(x.reverse or x.interp not in ("sampling", "blend", "flow") for x in video):
        return False
    # Short plain cuts can spend more time initializing D3D11 than rendering.
    heavy = any(x.interp != "sampling" or x.effects or x.lumetri or x.mask or x.trans_in or x.kind != "video" for x in clips)
    if b-a < 3 and not heavy and not hdr_source(pr, st) and len({x.track_id for x in video}) < 2:
        return False
    return all(x.path in pr.media and pr.media[x.path].vcodec in ("h264", "hevc") for x in video)


def eligible(st, plan, filters, tags, order):
    hw = st.get("hw") or ""
    fmt = {"mp4_h264": "h264", "mp4_hevc": "hevc"}.get(st.get("format"))
    w, h = st["size"]
    return (fmt and hw in {fmt+"_"+backend for backend in ("qsv", "nvenc", "amf")}
            and 0 < w <= 4096 and 0 < h <= 2160 and not (w%2 or h%2)
            and ((st.get("bit_depth", 8) == 8 and not st.get("hdr")
                  and st.get("pix_fmt", "yuv420p") == "yuv420p") or
                 (fmt == "hevc" and st.get("bit_depth") == 10
                  and st.get("pix_fmt") == "p010le" and st.get("hdr", 0) in (0, 16, 18)))
            and st.get("interp", "sampling") == "sampling"
            and not (filters or tags or order or st.get("use_proxies") or st.get("mrq")
                     or plan.cache
                     or (st.get("rate") and st["rate"][0] == "vbr2"))
            and (not st.get("profile") or str(st["profile"]).lower() in
                 (("baseline", "high", "main") if fmt == "h264" else ("main10",) if st.get("bit_depth") == 10 else ("main",)))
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

    def write(self, data, index, dts, key):
        import av
        packet = av.Packet(data)
        packet.stream = self.stream
        packet.time_base = self.tick
        packet.pts, packet.dts = index, dts
        packet.duration = 1
        packet.is_keyframe = key
        self.container.mux(packet)


def verify(path, size, fps, count, audio, depth, hdr):
    import av
    with av.open(path) as f:
        v = f.streams.video[0]
        cc = v.codec_context
        if depth == 10 and cc.pix_fmt != "yuv420p10le":
            raise ValueError("Encoder did not produce HEVC Main10")
        expected = (hdr, 9, 9, 1) if hdr else (1, 1, 1, 1)
        if depth == 10 and (cc.color_trc, cc.color_primaries, cc.colorspace, cc.color_range) != expected:
            raise ValueError("Unexpected Main10 output metadata")
        tick = 1/Fraction(fu.rate_arg(fps))
        if ((v.width, v.height) != size or v.frames != count or v.start_time != 0
                or abs(v.duration*v.time_base - count*tick) > v.time_base
                or bool(f.streams.audio) != audio):
            raise ValueError("GPU export stream or timing mismatch")


class Stack:
    """One device and a bounded cache of readers, including repeated inputs at different times."""
    def __init__(self, hdr=0, device=None):
        self.device = device or Device()
        self.streams = []
        self.parked = []
        self.paths = ()
        self.hdr = hdr
        self.mixer = None
        self.opens = self.reuses = self.copied = 0
        self.blends = self.flows = self.evictions = self.draws = 0
        self.pressure = False

    def trim(self):
        from .gpu_d3d11 import residency
        info = residency(self.device.gpu)
        budget = info.get("local_budget")
        if budget:
            # Hysteresis prevents opening and closing the cache on every cut.
            self.pressure = info["local"] >= budget*(.7 if self.pressure else .85)
        if self.pressure:
            while self.parked:
                self.parked.pop().close()
                self.evictions += 1

    def select(self, layers):
        paths = tuple(x.media.path for x in layers)
        self.draws += 1
        if self.draws % 120 == 1 or paths != self.paths:
            self.trim()
        if paths == self.paths:
            return
        if self.mixer:
            self.mixer.close()
            self.mixer = None
        self.parked.extend(self.streams)
        self.streams = []
        for x in layers:
            choices = [s for s in self.parked if s.path == x.media.path]
            if choices:
                s = min(choices, key=lambda s: abs(s.index-x.index))
                self.parked.remove(s)
                self.reuses += 1
            else:
                s = Decoder(self.device, x.media)
                self.opens += 1
            self.streams.append(s)
        while (len(self.parked) > (0 if self.pressure else 2) or (self.parked and
               (len(self.parked)+len(self.streams) > 6 or
                sum(s.size[0]*s.size[1] for s in self.parked+self.streams) > 2*4096*2160))):
            self.parked.pop(0).close()
            self.evictions += 1
        self.paths = paths

    def render(self, renderer, project, t, size):
        from .gpu_preview import scene
        from .gpu_composite import Mixer
        reasons = []
        layers = scene(renderer, project, t, size, reasons, export_pass=True)
        if not layers:
            raise ValueError(", ".join(reasons) or "Unsupported sequence")
        from .gpu_preview import IDENTITY
        x = layers[0]
        direct = ((self.hdr or not renderer.fp16) and not x.fraction and len(layers) == 1 and x.simple and x.curve == IDENTITY and not x.flip
                  and (x.media.width, x.media.height) == size)
        # Reserve companion decoders across integer frames to avoid reopening at every half step.
        from dataclasses import replace
        extra = {i: replace(x, index=x.index+1) for i, x in enumerate(layers)
                 if x.interpolation != "sampling"}
        all_layers = [*layers, *extra.values()]
        if extra and (len(all_layers) > (6 if size[0]*size[1] <= 1280*720 else 4)
                      or sum(l.media.width*l.media.height for l in all_layers) > 2*4096*2160):
            raise ValueError("Interpolation decoder budget exceeded")
        self.select(all_layers)
        primary = self.streams[:len(layers)]
        for s, x in zip(primary, layers):
            if s.prepare(x.media, x.index, size, self.hdr, fp16=renderer.fp16, direct=direct):
                self.copied += 1
                return s.frame
            s.presenter.convert(s.frame, x.curve, flip=x.flip)
        views = [s.presenter.output_view for s in primary]
        for (i, x), s in zip(extra.items(), self.streams[len(layers):]):
            if not x.fraction:
                continue
            from .gpu_motion import interpolate
            s.prepare(x.media, x.index, size, self.hdr, fp16=renderer.fp16)
            s.presenter.convert(s.frame, x.curve, flip=x.flip)
            flow = x.interpolation == "flow"
            views[i] = interpolate(primary[i].presenter, s.presenter, x.fraction, flow)
            self.flows += int(flow)
            self.blends += int(not flow)
        if len(layers) == 1 and layers[0].simple:
            return views[0]
        if not self.mixer or len(self.mixer.local) != len(primary):
            if self.mixer:
                self.mixer.close()
            self.mixer = Mixer([s.presenter for s in primary])
        self.mixer.first = views[0]
        self.mixer.local = views
        self.mixer.draw(layers, renderer, project, present=False)
        return self.mixer.result_view

    def close(self):
        if self.mixer:
            self.mixer.close()
        for s in self.streams+self.parked:
            s.close()
        self.device.close()


def encode(job, plan, layers, times, count, size, fps, cmd, work, log):
    import subprocess
    from .render import Renderer
    options, mux = commands(cmd)
    renderer = Renderer(export=True)
    renderer.export_layers = layers
    depth, hdr = job.st.get("bit_depth", 8), job.st.get("hdr", 0)
    renderer.fp16 = depth == 10 or hdr_source(plan.pr, job.st)
    start = time.monotonic()
    monitor = getattr(job, "gpu_sample", None)
    sample_every = max(1, round(fps*5))
    with open(log, "wb") as err:
        ready = job.take_gpu()
        stack = Stack(hdr, ready.device if ready else None)
        proc = packets = None
        encoder = ready.encoder if ready else None
        try:
            if ready and ready.options != options:
                raise ValueError("Encoder settings changed during preparation")
            for i, (t, _, weight) in enumerate(times):
                if job.cancelled:
                    raise InterruptedError()
                if weight > 1e-3:
                    raise ValueError("Interpolated output")
                frame = stack.render(renderer, plan.pr, t, size)
                if not i:
                    if not encoder:
                        encoder = Encoder(stack.device.gpu, size, fps, cmd[cmd.index("-c:v")+1], options, depth, hdr)
                    job.attempts[-1]["first_frame_ms"] = round((time.monotonic()-job.render_started)*1000, 2)
                    proc = fu.popen_in(mux, 1 << 20, stderr=err, stdout=subprocess.DEVNULL, cwd=work)
                    packets = Packets(proc.stdin, cmd[cmd.index("-c:v")+1], size, fps)
                encoder.write(frame, i, packets)
                if monitor and (i % sample_every == 0 or i+1 == count):
                    monitor(stack.device.gpu, i+1)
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
            verify(cmd[-1], size, fps, count, "-c:a" in mux, depth, hdr)
            job.attempts[-1].update(decoder_opens=stack.opens, decoder_reuses=stack.reuses,
                                    b_frame_limit=encoder.bframes, devices=1, bit_depth=depth, hdr=hdr,
                                    fp16_frames=count-stack.copied if renderer.fp16 else 0,
                                    direct_p010=stack.copied if hdr else 0,
                                    direct_nv12=stack.copied if depth == 8 else 0, flow_layers=stack.flows,
                                    blend_layers=stack.blends, decoder_evictions=stack.evictions,
                                    vector_rasters=getattr(renderer, "vector_rasters", 0))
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
