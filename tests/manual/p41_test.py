"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")
from editor import ffmpeg_utils as fu, sound, livemix, transitions
from editor.model import new_id
import wave
import numpy as np

from PyQt6.QtWidgets import QSlider
src = str(out / "A long clip name for stereo calibration.wav")
with wave.open(src, "wb") as wav:
    wav.setparams((2, 2, 48000, 0, "NONE", ""))
    tone = np.sin(np.arange(96000)*2*np.pi*500/48000)
    wav.writeframes((tone[:, None]*[16384, 8192]).astype("<i2").tobytes())
s.ensure_media(src)
tr = p.tracks_of("audio")[0]
a, b = [Clip("audio", tr.id, i * 2., 2., path=src) for i in range(2)]
a.keyframes = {"volume": [[0., 1., "linear"], [1., .5, "linear"]],
               "pan": [[0., 0., "linear"], [1., .5, "linear"]]}
b.volume = .25
p.clips.extend([a,b])
s.structure()
w.show_panel("clip_mixer")
pump()
mix = w.clip_mixer
mix.grab().save(str(out/"clip41.png"))
s.set_playhead(1.)
pump()
assert mix.findChildren(QSlider)[0].value() == -60, "animated fader must follow the playhead"
_, fader, pan, mode, db, meter, keys = mix.controls[tr.id]
assert not fader.isEnabled() and pan.value() == 50 and "◆" in keys.text()
count = s.history.index
s.set_playhead(.5)
assert round(fader.value()) == -25 and pan.value() == 25
strip_row = mix.widget()
s.set_playhead(2.)
assert mix.widget() is strip_row and mix.controls[tr.id][1] is fader
from unittest.mock import patch
with patch.object(mix, "menu") as menu, patch.object(mix, "release") as release:
    mix.headers[tr.id][1].click()
    menu.assert_called_once_with(b, mix.headers[tr.id][1])
    pan.editingFinished.emit()
    release.assert_called_once_with(b, "pan", b.pan)
assert mix.controls[tr.id][0] is b and mix.controls[tr.id][1].value() == -120
s.set_playhead(4.)
assert mix.controls[tr.id][0] is None
assert mix.widget() is strip_row and not keys.text() and not mix.headers[tr.id][1].isEnabled()
s.set_playhead(1.2)
assert s.history.index == count
print("PASS read, interpolate, exact cut and gap")
raw = str(out / "41.raw")
assert livemix.render_stem(p, tr.id, raw, str(out))
signal = np.fromfile(raw, "<f4").reshape(-1,2)
w.live.stems[tr.id] = signal
w.live.running = True
mix.follow()
meter = mix.controls[tr.id][5]
assert np.allclose(meter.levels, [-18.06, -18.06], atol=.15), meter.levels
s.set_playhead(.0)
assert np.allclose(meter.peaks, [-6.02, -12.04], atol=.15), meter.peaks
mix.grab().save(str(out / "levels41.png"))
w.live.running = False
w.live.stems.clear()
wav = str(out / "check41.wav")
result = fu.run(fu.build_audio_mix_command(p, wav, str(out)))
assert result.returncode == 0, result.stderr
with wave.open(wav) as f:
    pcm = np.frombuffer(f.readframes(f.getnframes()), "<i2").reshape(-1,2)/32768.
assert np.max(np.abs(pcm - signal)) < .0001
print("PASS calibrated stereo peaks, live stem and WAV")
s.set_playhead(.5)
mode = mix.controls[tr.id][3]
mode.setCurrentText("Touch")
mix.playing = True
w.live.running = True
w.live.stems[tr.id] = signal
mix.adjust(a, "volume", .1)
assert np.max(np.abs(w.live.mix(p, 24000, 480))) < .05
s.set_playhead(.6)
mix.adjust(a, "volume", .2)
mix.release(a, "volume", .2)
assert s.history.index == count
w.live.running = False
w.live.stems.clear()
mix.playback_stopped()
pump()
assert abs(a.value("volume", .6)-.2) < .001
assert abs(a.value("volume", .8)-.6) < .001
assert s.history.index == count+1
s.undo()
pump()
a = s.project.clip(a.id)
assert len(a.keyframes["volume"]) == 2
print("PASS Touch, return, single Undo")
assert mix.controls[tr.id][0] is a
mix.playing = True
mix.controls[tr.id][3].setCurrentText("Latch")
mix.adjust(a, "pan", -.75)
mix.release(a, "pan", -.75)
for i in range(20, 52):
    s.set_playhead(i / 30)
mix.playback_stopped()
pump()
assert s.history.index == count+1
assert abs(a.value("pan", 1.6) + .75) < .001
assert a.pan == 0
print("PASS Latch until stop, single Undo")
s.undo()
pump()
b = s.project.clip(b.id)
s.set_playhead(2.)
mix.controls[tr.id][3].setCurrentText("Base")
mix.release(b, "volume", .125)
assert b.volume == .125 and not b.keyframes
print("PASS base level without automation")
b.keyframes["pan"] = [[i/150., float(.7*np.sin(i/10)), "linear"] for i in range(300)]
result = fu.run(fu.build_audio_mix_command(s.project, str(out / "long41.wav"), str(out)))
assert result.returncode == 0, result.stderr
print("PASS 300 automation keys")
# Compare every sample, including silence and the seam of adjacent regions.
from editor import livemix
long = Project()
long.media[src] = p.media[src]
lane = long.tracks_of("audio")[0].id
long.clips = [Clip("audio",lane,t,2.,path=src,gain=-3) for t in (0., 2., 16., 30.)]
ref = str(out/"unpacked.f32")
assert livemix.render_stem(long,lane,ref,str(out))
packed = livemix._compact(long,lane,str(out/"compact.f32"))
assert packed and os.path.getsize(packed) < os.path.getsize(ref)//10
samples = livemix._open(packed)
regular = livemix._open(ref)
assert len(samples)==len(regular)
for at in range(0,len(samples),61001):
    assert np.array_equal(samples[at:at+61001],regular[at:at+61001])
assert [x.start for x in long.clips]==[0.,2.,16.,30.]
long.clips[0].audio_fade_out=.2
assert livemix._compact(long,lane,ref) is None
long.clips[0].audio_fade_out=0.
long.clips[1].start=1.
assert livemix._compact(long,lane,ref) is None
print("PASS compact pre-fader PCM, gaps, joins and full-render fallback")

# Speculative work must remain bounded, isolated and transport-neutral.
long.clips[1].start = 2.
assert livemix._compact(long, lane, str(out/"limited.f32"), max_samples=48000) is None
before = livemix.keys(long)
long.clips[0].gain += 1
assert livemix.keys(long) != before
long.clips[0].gain -= 1
assert livemix.keys(long) == before
assert not w.playing
w._priming = w._prime_wait = w._mixing = True
w._mix_cancelled = False
w.stop()
w._on_prime_ready({})
pump()
assert not w.playing and not w._mixing and not w._priming and not w._prime_wait
print("PASS pending Play cancelled, limited warm-up, changed audio invalidates the stem")

# Exercise the same short-track warm-up and file reuse as a fresh project open.
from editor import stem_cache
from unittest.mock import patch
stem_cache.prune(0)
short = Project()
short.media[src] = p.media[src]
tid = short.tracks_of("audio")[0].id
short.clips = [Clip("audio", tid, 0., 2., path=src, gain=-3)]
neutral = Project.from_dict(short.to_dict())
neutral.clips[0].gain = 0
direct, reference = out/"direct.f32", out/"reference.f32"
with patch.object(fu, "run", side_effect=AssertionError("unnecessary subprocess")):
    assert livemix.render_stem(neutral, tid, str(direct), str(out))
with patch.object(livemix, "_plain_pcm", return_value=False):
    assert livemix.render_stem(neutral, tid, str(reference), str(out))
assert direct.read_bytes() == reference.read_bytes()
for key, value in (("gain", -3), ("volume", .4), ("duration", .5), ("in_point", .1)):
    changed = Project.from_dict(neutral.to_dict())
    setattr(changed.clips[0], key, value)
    args = fu.build_audio_mix_command(livemix.stem_project(changed, tid), str(out/"mix.wav"), str(out))
    assert not livemix._plain_pcm(args, str(direct))
print("PASS direct PCM matches FFmpeg, gain and trimmed clips use the graph")
assert livemix.short_prime(short)
assert not livemix.short_prime(long)
short.clips[0].reverse = True
assert not livemix.short_prime(short)
short.clips[0].reverse = False
warm = livemix.LiveMix(str(out))
want = warm.missing(short)
made = warm.render(short, want, prime=True)
assert warm.install(short, made)
original = warm.stems[tid].copy()
assert original.shape == (96000, 2) and original.max() > .1
warm.release()
entry = next(stem_cache.folder().glob("v1-*.pcm"))
assert stem_cache.size() == original.nbytes + 32
reopened = Project.from_dict(short.to_dict())
reopened.track(tid).volume = .4
assert livemix.keys(reopened) == want
with patch.object(livemix, "render_stem", side_effect=AssertionError("cache miss")):
    made = warm.render(reopened, want, prime=True)
assert warm.install(reopened, made) and np.array_equal(warm.stems[tid], original)
warm.release()
entry.write_bytes(b"damaged")
with patch.object(livemix, "render_stem", wraps=livemix.render_stem) as fallback:
    assert warm.install(short, warm.render(short, want))
    assert fallback.call_count == 1 and np.array_equal(warm.stems[tid], original)
stem_cache.prune(0)
assert not stem_cache.size() and np.array_equal(warm.stems[tid], original)
warm.release()
stamp = os.stat(src)
os.utime(src, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2000000000))
assert livemix.keys(short) != want
os.utime(src, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
assert livemix.keys(short) == want
print("PASS bounded stem reuse, pre-fader identity, corruption fallback and source replacement")

# A cache hit still rebuilds sparse offsets, including silent gaps.
want = warm.missing(long)
assert warm.install(long, warm.render(long, want, prime=True))
warm.release()
with patch.object(livemix, "_write_stem", side_effect=AssertionError("packed miss")):
    assert warm.install(long, warm.render(long, want))
for at in range(0, len(regular), 61001):
    assert np.array_equal(warm.stems[lane][at:at+61001], regular[at:at+61001])
warm.release()
stem_cache.prune(1)
assert not stem_cache.size()
with patch.dict(os.environ, ASTROCUT_STEM_CACHE="0"):
    assert stem_cache.entry("example", 3., fu.FFMPEG) is None
assert stem_cache.entry("example", 91., fu.FFMPEG) is None
print("PASS packed reopen, silent gaps, eviction, duration cap and opt-out")

s.dirty = False
w.close()
print("FAILS: 0")
