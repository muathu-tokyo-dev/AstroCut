"""Live audio mix for playback.

Instead of one pre-mixed WAV (where every fader move meant re-rendering and stopping playback), each audio
track is rendered once by FFmpeg as a *pre-fader stem*: the clips' own processing (Essential Sound, clip
volume/pan keyframes, fades) and the track effect rack, but with the track's volume = 1, pan = 0, no
automation, not muted / soloed. Audio inside nests goes to one extra "rest" stem. The stems are raw float32
files read through ``np.memmap`` (no memory cost), and the track fader, pan, automation, mute and solo are
applied live in numpy while playing — so moving a fader, muting or recording automation is heard at once.

Only clip-level changes (move, trim, clip effects, Essential Sound…) change a stem; ``LiveMix.keys``
tells which stems are out of date, and only those are rendered again.

Not covered (``supported`` is False → the old pre-mixed path is used): music ducking under dialogue,
because the side-chain spans tracks.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
from operator import attrgetter

import numpy as np
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from . import ffmpeg_utils as fu
from . import sound, stem_cache
from .model import Clip, Project, db_gain, media_missing, mix_curve_gain

SR = 48000
REST = "__rest__"       # stem key of the audio inside nests


# ------------------------------------------------------------------ what goes into which stem
# Stable column order avoids sorting the same field names for every clip.
_clip_values = attrgetter(*(f.name for f in fields(Clip)))


def _clip_sig(c, project) -> dict:
    d = {"values": _clip_values(c)}
    if c.seq_ref:
        d["_nested"] = project.packed
        if c.follow_track:
            d["_angles"] = [(a.camera, a.camera_id, a.start, a.duration, a.in_point)
                            for a in project.followed_angles(c)]
        d["_sources"] = [(k, v.offline, v.channels_mode, v.fps, media_missing(k)) for k,v in project.media.items()]
    m = project.media.get(c.path)
    if m:
        d["_media"] = (m.channels_mode, m.offline, m.fps, m.native_fps)
    d["_offline"] = media_missing(c.path)      # a file that goes offline / comes back: rebuild the stem
    tr = getattr(c, "_tr", None)
    if tr is not None:
        d["_tr"] = [tr.volume, tr.pan, tr.effects]
    return d


def supported(project: Project) -> bool:
    if "surround" in project.settings:
        return False
    clips = [c for c in project.clips if c.kind == "audio" and c.enabled and not c.muted]
    ducked = any(c.role == "music" and c.duck for c in clips)
    return not (ducked and any(c.role == "dialogue" for c in clips))


def has_audio(project: Project) -> bool:
    """Any audio at all, whatever the track mute / solo state (those are applied live)."""
    return bool(fu.audible_clips(stem_project(project, None, copy_=False, all_tracks=True)))


def stem_project(project: Project, tid: str | None, copy_: bool = True, all_tracks: bool = False) -> Project:
    """The project as FFmpeg should render one stem: track ``tid`` pre-fader (or, ``tid`` None, only the
    audio inside nests). ``all_tracks``: every audio track un-muted (to ask whether there is any audio)."""
    if not copy_:
        # cheap view for has_audio(): same clips, tracks swapped for neutral copies
        p = copy.copy(project)
        p.tracks = [copy.copy(t) for t in project.tracks]
    else:
        p = Project.from_dict(project.to_dict())
    p.master_volume = 0.0          # the Mix track is applied live, like the faders
    p.mix_keys = []
    for t in p.tracks:
        if t.kind != "audio":
            continue
        t.solo = False
        if all_tracks or t.id == tid:
            t.muted = False
            t.send_db = -96.
            t.sends = {}
            t.output_bus = ""
            # effect automation stays (it is pre-fader, rendered into the stem); volume / pan go live
            fx_auto = {k: v for k, v in (t.automation or {}).items() if k.startswith("fx:")}
            t.volume, t.pan, t.automation = 1.0, 0.0, fx_auto
            if not fx_auto:
                t.auto_mode = "off"
        else:
            t.muted = True
    if tid is not None and not all_tracks:
        # Split multicam pictures are silent but determine the audio cuts for a following stem.
        p.clips = [c for c in p.clips if c.kind != "nest" or (c.camera and c.split_audio)]
    return p


def short_prime(project):
    """Skip expensive graphs. Only prepare short, independent audio tracks on open."""
    audio = [c for c in project.clips if c.kind == "audio" and c.enabled and not c.muted]
    return (0 < project.duration() < 30 and 0 < len(audio) <= 64
            and not any(t.effects or any(k.startswith("fx:") for k in t.automation or {})
                        for t in project.tracks_of("audio"))
            and not any(c.seq_ref or c.follow_track or c.reverse or c.speed != 1 or c.audio_fx
                        or c.duck or sound.clip_filters(c) for c in audio))


def keys(project: Project) -> dict[str, str]:
    """Stem key → content hash, for every stem with audio. A key changes only when what that stem
    sounds like changes (not with the track's fader / pan / automation / mute / solo)."""
    out = {}
    sources = {}
    for tr in project.tracks_of("audio"):
        cl = [c for c in project.clips if c.track_id == tr.id and c.kind == "audio" and c.enabled
              and not c.muted]
        if not cl:
            continue
        fx_auto = {k: v for k, v in (tr.automation or {}).items() if k.startswith("fx:")} \
            if tr.auto_mode != "off" else {}
        paths = sorted({c.path for c in cl if c.path and not c.path.startswith(("seq:", "syn:"))})
        for path in paths:
            if path not in sources:
                try:
                    stat = os.stat(path)
                    sources[path] = stat.st_size, stat.st_mtime_ns, stat.st_ino
                except OSError:
                    sources[path] = None
        sig = {"fx": tr.effects, "fxauto": fx_auto, "sources": [sources[p] for p in paths],
               "clips": [_clip_sig(c, project) for c in sorted(cl, key=lambda c: (c.start, c.id))]}
        out[tr.id] = hashlib.sha1(json.dumps(sig, sort_keys=True, default=str).encode()).hexdigest()
    nests = []
    for c in project.clips:
        if c.kind == "nest" and c.enabled and not c.muted and not c.split_audio:
            nests += fu._nest_audio(project, c, 0)
    if nests:
        sig = [_clip_sig(c, project) for c in nests]
        out[REST] = hashlib.sha1(json.dumps(sig, sort_keys=True, default=str).encode()).hexdigest()
    return out


def render_stem(project: Project, tid: str | None, out_raw: str, work: str) -> bool:
    """Render one stem to raw float32 stereo 48 kHz (blocking)."""
    return _write_stem(stem_project(project, tid), out_raw, work)


def _plain_pcm(args, out_raw):
    """Avoid launching a process for a neutral, untrimmed 48 kHz stereo PCM16 stem.

    Check the resolved graph, including stream mapping, rather than maintaining a
    second list of clip, bus and automation rules. Any graph change falls back.
    """
    if (len(args) < 20 or args[5:8] != ["-ss", "0", "-t"] or args[9] != "-i"
            or not isinstance(args[10], str)
            or not args[10].lower().endswith(".wav") or args[11:14] != ["-f", "lavfi", "-t"]
            or args[15:17] != ["-i", "anullsrc=r=48000:cl=stereo"]
            or args[17] not in ("-/filter_complex", "-filter_complex_script")):
        return False
    import wave
    try:
        with wave.open(args[10], "rb") as source:
            channels, width, rate, count, encoding, _ = source.getparams()
            if ((channels, width, rate, encoding) != (2, 2, SR, "NONE")
                    or not 0 < count <= 90*SR or abs(float(args[8])*SR-count) > .01
                    or abs(float(args[14])*SR-count) > .01):
                return False
            fmt = fu.AFMT
            graph = [
                f"[0:a:0]asetpts=PTS-STARTPTS,{fmt},atrim=end_sample={count},apad=whole_len={count},{fmt}[a0]",
                "[a0]anull[otL0]",
                f"[1:a]{fmt}[bed]",
                "[otL0][bed]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[mixed]",
                f"[mixed]atrim=start_sample=0:end_sample={count},asetpts=PTS-STARTPTS[aout]",
            ]
            with open(args[18], encoding="utf-8") as script:
                if script.read() != ";\n".join(graph):
                    return False
            with open(out_raw, "wb") as output:
                while count:
                    frames = min(count, 65536)
                    block = source.readframes(frames)
                    if len(block) != frames * 4:
                        return False
                    samples = np.frombuffer(block, "<i2").astype("<f4")
                    samples *= 1./32768.
                    output.write(samples.tobytes())
                    count -= frames
        return True
    except (OSError, EOFError, ValueError, wave.Error):
        return False


def _write_stem(p, out_raw, work):
    args = fu.build_audio_mix_command(p, out_raw + ".wav", work)
    if _plain_pcm(args, out_raw):
        return True
    i = args.index("pcm_s16le")
    args[i] = "pcm_f32le"
    args = args[:-1] + ["-f", "f32le", out_raw]
    # Multiple tracks are already rendered in parallel.
    args[1:1] = ["-filter_complex_threads", "2"]
    r = fu.run(args)
    return r.returncode == 0 and os.path.exists(out_raw)


class _PackedFile(str):
    """Path plus the timeline ranges backed by this file. Never serialized."""

    def __new__(cls, path, spans):
        obj = super().__new__(cls, path)
        obj.spans = tuple(spans)
        return obj


class _Regions:
    """Read slices of a pre-fader stem without materializing silence or repeats."""

    def __init__(self, data, spans):
        self.data = data
        self.spans = spans
        self.ends = tuple(end for _, end, _ in spans)

    def __len__(self):
        return self.ends[-1]

    def __getitem__(self, key):
        from bisect import bisect_right
        start, end, step = key.indices(len(self))
        if step != 1:
            raise ValueError("Expected a contiguous PCM slice")
        i = bisect_right(self.ends, start)
        if i < len(self.spans):
            lo, hi, pos = self.spans[i]
            if lo <= start and end <= hi:
                return self.data[pos+start-lo:pos+end-lo]
        out = np.zeros((max(0, end-start), 2), np.float32)
        while i < len(self.spans):
            lo, hi, pos = self.spans[i]
            if lo >= end:
                break
            a, b = max(lo, start), min(hi, end)
            out[a-start:b-start] = self.data[pos+a-lo:pos+b-lo]
            i += 1
        return out


def _compact(project, tid, path, max_samples=None, cache_key=None):
    """Only independent, sample-aligned audio edits. Keep stateful graphs intact."""
    if tid == REST or project.duration() < 30:
        return None
    track = project.track(tid)
    if not track or track.effects or any(k.startswith("fx:") for k in (track.automation or {})):
        return None
    p = stem_project(project, tid, copy_=False)
    p.clips = [c for c in p.clips if c.kind == "audio" and c.track_id == tid]
    unique, spans, offsets = [], [], {}
    cursor = 0
    for c in fu.audible_clips(p):
        start, end = round(c.start * SR), round(c.end * SR)
        if (c.seq_ref or c.reverse or c.speed != 1 or c.keyframes or c.duck
                or c.audio_fade_in or c.audio_fade_out or c.audio_fx or sound.clip_filters(c)
                or c.follow_track or start < 0 or end <= start or (spans and start < spans[-1][1])
                or abs(c.start * SR-start) > 1e-5 or abs(c.end * SR-end) > 1e-5):
            return None
        # Include every clip setting except identity, link and timeline offset.
        key = {field.name: getattr(c, field.name) for field in fields(c)}
        for field in ("id", "link_id", "start"):
            key.pop(field, None)
        sig = json.dumps(key, sort_keys=True, default=str)
        if sig not in offsets:
            item = copy.copy(c)
            item.start = cursor/SR
            unique.append(item)
            offsets[sig] = cursor
            cursor += end-start
        spans.append((start, end, offsets[sig]))
    if not spans or cursor > project.duration()*SR*.75 or (max_samples and cursor > max_samples):
        return None
    p.clips = unique
    cache = stem_cache.entry(cache_key, cursor/SR, fu.FFMPEG, packed=True)
    if stem_cache.restore(cache, path):
        return _PackedFile(path, spans)
    if _write_stem(p, path, os.path.dirname(path)) and os.path.getsize(path) >= cursor*8:
        stem_cache.store(cache, path)
        return _PackedFile(path, spans)
    return None


def _open(path: str):
    n = os.path.getsize(path) // 8
    if n <= 0:
        return None
    data = np.memmap(str(path), np.float32, "r", shape=(n, 2))
    return _Regions(data, path.spans) if isinstance(path, _PackedFile) else data


# ------------------------------------------------------------------ mixer + output
class LiveMix(QObject):
    """Holds the stems of the open sequence, mixes them with the live track settings and plays them."""

    BUFFER_S = 0.12         # audio device buffer (latency of a fader move)

    def __init__(self, work_dir: str, parent=None):
        super().__init__(parent)
        self.work = work_dir
        self.clip_overrides = {}  # clip id -> original clip before this automation pass
        self.stems: dict[str, np.memmap | _Regions | None] = {}     # stem key → samples
        self.files: dict[str, str] = {}                   # content hash → raw file
        self._doomed: list[str] = []                     # unused stem files not deleted yet (still mapped)
        self.current: dict[str, str] = {}                 # stem key → content hash installed
        self.project: Project | None = None
        self.running = False
        self.volume = 0.85
        self.channel_solo = (False, False)                # audio meter S buttons (left, right)
        self._cursor = 0                                  # next sample to write
        self.gpu_monitor = self._shared = False
        self._qt_sink = self._sink = self._idle_output = None
        self._expiry = QTimer(self)
        self._expiry.setSingleShot(True)
        self._expiry.timeout.connect(self._drop_output)
        self._dev = None
        self._feed = QTimer(self)
        self._feed.setInterval(10)
        self._feed.timeout.connect(self._pump)

    # ---------------------------------------------------------- stems
    def missing(self, project: Project) -> dict[str, str]:
        """Stems (key → hash) that must be rendered before ``project`` can play live."""
        return {k: h for k, h in keys(project).items() if h not in self.files}

    def valid(self, project: Project) -> bool:
        return keys(project) == self.current

    def render(self, project: Project, todo: dict[str, str], *, prime=False) -> dict[str, str]:
        """Render the stems in ``todo`` (blocking; run off the UI thread on a snapshot). → hash → file."""
        if not todo:
            return {}
        short = short_prime(project)
        duration = project.duration()

        def one(item):
            k, h = item
            out = os.path.join(self.work, f"stem_{h[:16]}.f32")
            if prime and not short:
                return h, _compact(project, k, out, max_samples=90*SR, cache_key=h)
            if not short:
                packed = _compact(project, k, out, cache_key=h)
                if packed is not None:
                    return h, packed
            cache = stem_cache.entry(h, duration, fu.FFMPEG) if short and k != REST else None
            if stem_cache.restore(cache, out):
                return h, out
            ok = render_stem(project, None if k == REST else k, out, self.work)
            if ok:
                stem_cache.store(cache, out)
            return h, (out if ok else "")

        with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
            results = dict(ex.map(one, todo.items()))
            if prime:
                return {h: path for h, path in results.items() if path}
            return results

    def install(self, project: Project, made: dict[str, str]) -> bool:
        """Use the freshly rendered files; drop stems no longer used. False if a render failed."""
        if any(not f for f in made.values()):
            return False
        self.files.update(made)
        want = keys(project)
        if any(h not in self.files for h in want.values()):
            return False
        self.stems = {k: _open(self.files[h]) for k, h in want.items()}
        self.current = want
        keep = set(want.values())
        for h in [h for h in self.files if h not in keep]:
            self._doomed.append(self.files.pop(h))
        self._sweep()
        return True

    def _sweep(self):
        """Delete stem files no longer used; one still mapped (Windows refuses) is tried again later."""
        left = []
        for f in self._doomed:
            try:
                if os.path.exists(f):
                    os.remove(f)
            except OSError:
                left.append(f)
        self._doomed = left

    # ---------------------------------------------------------- mixing
    def strip_samples(self, project, tid, start, n):
        """Pre-fader stereo stem, including changes being written since the last render."""
        seg = np.asarray(self.stems[tid][start:start + n], np.float32)
        for cid, original in self.clip_overrides.items():
            if original.track_id != tid:
                continue
            current = project.clip(cid)
            lo = max(0, round(original.start * SR) - start)
            hi = min(len(seg), round(original.end * SR) - start)
            if current is None or hi <= lo:
                continue
            t = (start + (lo + hi) / 2) / SR
            def gain(c):
                p = max(-1., min(1., c.value("pan", t)))
                return c.value("volume", t) * np.array([min(1., 1-p), min(1., 1+p)])
            before = gain(original)
            # A silent channel cannot be recovered from a rendered stem until the next render.
            factor = np.divide(gain(current), before, out=np.ones(2), where=before > 1e-6)
            seg = seg.copy()
            seg[lo:hi] *= factor
        return seg

    def mix(self, project: Project, s0: int, n: int) -> np.ndarray:
        """n stereo frames from sample s0, with the tracks' current fader / pan / automation / mute / solo."""
        out = np.zeros((n, 2), np.float32)
        if n <= 0 or s0 < 0:
            return out
        from . import routing
        matrices = None
        tracks = project.tracks_of("audio")
        solo = any(t.solo for t in tracks)
        t = None
        for tr in tracks:
            a = self.stems.get(tr.id)
            if a is None or tr.muted or (solo and not tr.solo) or s0 >= len(a):
                continue
            seg = self.strip_samples(project, tr.id, s0, n)
            m = len(seg)
            if (not tr.output_bus and not tr.sends and tr.send_db <= -96 and tr.volume == 1.
                    and tr.pan == 0. and not sound.track_auto(tr, "volume") and not sound.track_auto(tr, "pan")):
                # The neutral strip is an identity matrix. No per-sample pan or gain arrays.
                out[:m] += seg
                continue
            if matrices is None:
                matrices = routing.returns(project.submixes, project.submix_db)
            if t is None or len(t) != m:
                t = (s0 + np.arange(m)) / SR
            kv = sound.track_auto(tr, "volume")
            g = np.interp(t, [k[0] for k in kv], [k[1] for k in kv]).astype(np.float32) if kv else tr.volume
            pre, post = routing.routes(tr, matrices)
            kp = sound.track_auto(tr, "pan")
            p = (np.interp(t, [k[0] for k in kp], [k[1] for k in kp]) if kp
                 else np.full(m, tr.pan)).clip(-1, 1).astype(np.float32)
            if pre.any():
                out[:m] += seg @ pre
            from . import native_core
            if native_core.mix(out, seg, g, p, post):
                continue
            left = seg[:, 0] * g * np.minimum(1, 1 - p)
            right = seg[:, 1] * g * np.minimum(1, 1 + p)
            out[:m, 0] += left * post[0, 0] + right * post[1, 0]
            out[:m, 1] += left * post[0, 1] + right * post[1, 1]
        a = self.stems.get(REST)
        if a is not None and s0 < len(a):
            seg = np.asarray(a[s0:s0 + n], np.float32)
            out[:len(seg)] += seg
        mg = db_gain(getattr(project, "master_volume", 0.0))     # the sequence's Mix track
        if abs(mg - 1) > 1e-6:
            out *= mg
        mk = getattr(project, "mix_keys", None)
        if mk:                                                   # its volume keyframes
            out *= mix_curve_gain(mk, (s0 + np.arange(n)) / SR).astype(np.float32)[:, None]
        return out

    def levels(self, project: Project, t: float, rate: int = 60) -> tuple[float, float]:
        """Meter levels (dBFS per channel) around time t, from the live mix."""
        n = SR // rate
        blk = self.mix(project, int(t * SR), n)
        rms = np.sqrt((blk ** 2).mean(axis=0)) if len(blk) else np.zeros(2)
        lv = 20 * np.log10(np.maximum(rms * 1.41, 1e-5))
        return float(lv[0]), float(lv[1])

    # ---------------------------------------------------------- output
    def prime_output(self):
        """Overlap driver startup with stem rendering. No audio writes until Play."""
        if (self.running or self._shared or self._idle_output or os.name != "nt"
                or os.getenv("ASTROCUT_CPU_RUNNER") or os.getenv("ASTROCUT_WASAPI", "1") == "0"):
            return
        try:
            from .wasapi_output import OutputPrime
            identifier = bytes(QMediaDevices.defaultAudioOutput().id())
            self._idle_output = OutputPrime(identifier, self.BUFFER_S)
            self._expiry.start(15000)
            return self._idle_output
        except (OSError, ValueError):
            pass  # Start rechecks the current endpoint and retains the normal Qt fallback.

    def start(self, project: Project, t: float):
        self.project = project
        self._cursor = max(0, int(round(t * SR)))
        self.running = True
        if self._shared:
            self._close_shared()
        if (self.gpu_monitor and os.name == "nt" and not os.getenv("ASTROCUT_CPU_RUNNER")
                and os.getenv("ASTROCUT_WASAPI", "1") != "0"):
            try:
                from .wasapi_output import OutputPrime, SharedOutput
                identifier = bytes(QMediaDevices.defaultAudioOutput().id())
                if self._idle_output and self._idle_output.identifier != identifier:
                    self._drop_output()
                output = self._idle_output
                if output is None or isinstance(output, OutputPrime):
                    output = SharedOutput(identifier, self.BUFFER_S, primed=output)
                self._use_shared(output)
            except (OSError, ValueError):
                self._drop_output()  # Qt handles other formats or unavailable endpoints.
        self._start_sink()
        self._pump()
        self._feed.start()

    def _start_sink(self):
        if self._sink is None:
            fmt = QAudioFormat()
            fmt.setSampleRate(SR)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            dev = QMediaDevices.defaultAudioOutput()
            if dev.isNull():
                self._sink = False          # no output device: the mix still runs (meters), silently
            else:
                self._sink = QAudioSink(dev, fmt, self)
                self._sink.setBufferSize(int(SR * 4 * self.BUFFER_S))
        if self._sink:
            self._sink.setVolume(self.volume)
            self._dev = self._sink.start()

    def _use_shared(self, output):
        self._expiry.stop()
        self._idle_output = None
        self._qt_sink, self._sink = self._sink, output
        self._shared = True

    def _drop_output(self):
        self._expiry.stop()
        if self._idle_output:
            self._idle_output.close()
            self._idle_output = None

    def _close_shared(self, keep=False):
        if keep:
            try:
                self._sink.reset()
                self._idle_output = self._sink
                self._expiry.start(6000)
            except OSError:
                keep = False
        if not keep:
            self._sink.close()
        self._shared = False
        self._sink, self._qt_sink = self._qt_sink, None
        self._dev = None

    def _fallback(self):
        self._close_shared()
        self.gpu_monitor = False
        self._start_sink()

    def stop(self):
        self.clip_overrides.clear()
        self.running = False
        self._feed.stop()
        if self._shared:
            self._close_shared(keep=True)
        elif self._sink:
            self._sink.reset()  # discard queued samples on stop, loop and direction changes
        self._dev = None
        self._cursor = 0

    def seek(self, t: float):
        if self.running:
            self.stop()
            self.start(self.project, t)

    def has_output(self) -> bool:
        return bool(self._sink) and self._dev is not None

    def release(self):
        """Stop and delete every stem file (window closing)."""
        self.stop()
        self._drop_output()
        self.stems, self.current = {}, {}
        self._doomed += list(self.files.values())
        self.files = {}
        self._sweep()

    def position(self) -> float:
        """Time (s) being heard now: written samples minus what still waits in the device buffer."""
        queued = 0
        if self._sink and self._dev is not None:
            try:
                queued = max(0, self._sink.bufferSize() - self._sink.bytesFree()) // 4
            except OSError:
                if not self._shared:
                    raise
                self._fallback()
        return max(0, self._cursor - queued) / SR

    def _pump(self):
        if not self.running or self.project is None:
            return
        if not self._sink or self._dev is None:
            return
        try:
            self._write_available()
        except OSError:
            if not self._shared:
                raise
            self._fallback()

    def _write_available(self):
        frames = self._sink.bytesFree() // 4
        if frames <= 0:
            return
        blk = self.mix(self.project, self._cursor, frames)
        gl, gr = fu.monitor_gains(self.channel_solo)
        if (gl, gr) != (1.0, 1.0):
            blk[:, 0] *= gl
            blk[:, 1] *= gr
        from .native_core import pcm
        accepted = self._dev.write(pcm(blk))
        self._cursor += min(frames, max(0, accepted)//4)
