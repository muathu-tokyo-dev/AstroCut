"""P-84 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p84"
root.mkdir(exist_ok=True)
os.environ.update(ASTROCUT_SETTINGS=str(root / "test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
import numpy as np
from PyQt6.QtWidgets import QApplication
from editor.model import Clip, Project, Track

app = QApplication.instance() or QApplication([])
from editor.theme import apply_theme
apply_theme(app)


def capture(widget):
    widget.show()
    for width, height in ((1366, 768), (1920, 1080)):
        widget.resize(width, height)
        app.processEvents()
        image = widget.grab()
        assert image.width() == width and image.height() == height, image.size()
        assert image.save(str(root / f"ui-{width}.png"))
        print("UI", width, height, widget.logicalDpiX(), widget.devicePixelRatioF())


import ctypes
import hashlib
import json
import platform
import subprocess
import time
import wave
from copy import deepcopy
from unittest.mock import patch

import cv2
from PyQt6.QtCore import QT_VERSION_STR
from editor import (cadence, cfr, clip_tools, export_settings as es, ffmpeg_utils as fu, flatten,
                    multicam, packaging, queue_store as store, recovery, transcript)
from editor.color import region_grade
from editor.loudness import Measurement, analyze
from editor.model import parse_srt
from editor.output_verify import FullCheck
from editor.panels.caption_check import inspect
from editor.panels.export import ExportJob, ExportQueue, ExportDialog, FramePlan
from editor.render import Renderer
from editor.session import Session
from angle_media import source


seed = 8401
started = time.monotonic()
report = dict(seed=seed, platform=platform.platform(), python=platform.python_version(), qt=QT_VERSION_STR,
              qpa=app.platformName(), dpi=app.primaryScreen().logicalDotsPerInch(), numpy=np.__version__,
              cv2=cv2.__version__, cpu=os.getenv("PROCESSOR_IDENTIFIER"), logical=os.cpu_count(),
              ffmpeg=fu.run([fu.FFMPEG, "-version"]).stdout.decode().splitlines()[0],
              head=subprocess.check_output(["rtk", "proxy", "git", "rev-parse", "HEAD"],
                                           cwd=sys.argv[1], text=True).strip(),
              script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), exports={})


def working():
    if os.name != "nt":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                    ("peak", ctypes.c_size_t), ("working", ctypes.c_size_t), ("rest", ctypes.c_size_t*6)]
    row = Counters()
    handle = ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentProcess())
    assert ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(row), ctypes.sizeof(row))
    return [round(n/1048576, 2) for n in (row.working, row.peak)]


def record():
    report.update(seconds=round(time.monotonic()-started, 3), python_current_peak_mib=working())
    (root/"acceptance.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")


def settings(p, name, **kw):
    st = dict(out=str(root/(name+".mp4")), format="mp4_h264", range=(0., p.duration()),
              fps=p.rate, size=(p.width, p.height), audio=True, captions="none", caption_files=[],
              preset="veryfast", hw="", crf=14, qc=False)
    st.update(kw)
    return st


def encode(p, st):
    then = time.monotonic()
    job = ExportJob(p.to_dict(), st)
    done = []
    job.done.connect(lambda ok, msg: done.append((ok, msg)))
    job.run()
    assert done[0][0], done
    seconds = time.monotonic()-then
    st = dict(st, out=done[0][1])
    path = Path(st["out"])
    verify = FullCheck(st, p.to_dict(), path.stem)
    verify.run()
    assert verify.report["status"] == "Pass", verify.report
    for file in verify.report["files"]:
        assert hashlib.sha256((root/file["name"]).read_bytes()).hexdigest() == file["sha256"]
    report["exports"][path.name] = dict(qc=verify.report, encode_s=round(seconds, 3),
                                        python_current_peak_mib=working())
    print("PASS verified", path.name, st["range"], round(seconds, 2))
    record()
    return path


def audio(path, channels=1):
    raw = fu.run([fu.FFMPEG, "-v", "error", "-i", str(path), "-vn", "-ar", "48000",
                  "-ac", str(channels), "-f", "f32le", "-"], check=True).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, channels)


def pictures(path):
    reader = cv2.VideoCapture(str(path))
    while True:
        ok, pic = reader.read()
        if not ok:
            break
        yield pic
    reader.release()


def recovery_case():
    p = Project(width=320, height=180)
    s = Session()
    s.reset(p, None)
    sample = str(Path(sys.argv[2])/"sample.mp4")
    p.media[sample] = fu.probe(sample)
    m, v = p.tracks_of("video")
    tr = Track("caption", "Text")
    p.tracks.append(tr)
    p.clips = [Clip("color", v.id, 0, 3, fill="#ff0000", track_matte=dict(track=m.id, reverse=True))]
    p.clips.extend(Clip("color", m.id, i, 1., fill="#ffffff", opacity=x)
                   for i, x in enumerate((0., .5, 1.)))
    p.clips += [Clip("video", v.id, 3.2, 1., path=sample, in_point=.2, link_id="pair"),
                Clip("audio", p.tracks_of("audio")[0].id, 3., 1.4, path=sample, link_id="pair"),
                Clip("text", tr.id, 3.2, .8, text="Lời gốc")]
    p.transcript = transcript.from_captions(p.clips[-1:])
    p.mark_transcribed(True)
    p.transcript[0]["words"][0][2] = "Sửa"
    ids = [p.seq_id]
    for i in range(2):
        layer = Project(width=320, height=180)
        layer.clips = [Clip("nest", layer.tracks_of("video")[-1].id, 0., 4.4, seq_ref=ids[-1])]
        ids.append(p.add_sequence("Nest "+str(i), layer._pack_active()))
    s.structure()
    original = deepcopy([p.seq_data(key) for key in ids])
    clones = s.duplicate_sequences(ids)
    assert len(clones) == 3 and original == [p.seq_data(key) for key in ids]
    file = root/"safe.hcproj"
    p.save(str(file))
    previous = file.read_bytes()
    s.reset(p, str(file))
    s.switch_sequence(clones[0])
    assert not p.transcript_stale() and p.transcript[0]["words"][0][2] == "Sửa"
    p.clips[-1].text = "Changed"
    assert p.transcript_stale()
    stale = s.duplicate_sequences([clones[0]])[0]
    with patch("editor.recovery.os.fsync", side_effect=OSError("Simulated disk full")):
        try:
            p.save(str(file))
            raise AssertionError("save succeeded")
        except OSError:
            pass
    writer = recovery.Writer(s, 2)
    writer.run()
    assert not writer.error
    backup = next((recovery.root()/writer.owner).glob("*.hcproj"))
    q = Project.load(str(backup))
    assert previous == file.read_bytes() and original == [q.seq_data(key) for key in ids]
    q.switch(stale)
    assert q.transcript_stale() and q.transcript[0]["words"][0][2] == "Sửa"
    av = q.clips[4:6]
    assert av[0].link_id == av[1].link_id and av[0].link_id != "pair"
    assert av[1].start < av[0].start and av[1].end > av[0].end
    assert q.track(q.clips[0].track_matte["track"]).id == q.clips[1].track_id != m.id
    for sid in (ids[0], *clones):
        q.switch(sid)
        r = Renderer(export=True)
        pixels = []
        for i in range(3):
            img, arr = r.render(q, i+.5, 320, 180)
            pixels.append(arr[90, 160, :3].tolist())
        r.clear()
        assert pixels == [[0, 0, 255], [0, 0, 128], [0, 0, 0]], pixels
    report["A"] = dict(reverse_bgr=pixels, copies=3, nesting=2, old_intact=True, stale_preserved=True)
    print("PASS A", report["A"])
    record()


def phone():
    s = Session()
    p = s.project
    p.width, p.height = 320, 180
    cuts = [(30, 2), (32, 3), (90, 1)]
    oracle = [(n-int(n%5 == 3) if n < 30 or n >= 90 else n,
               0 if n < 30 or n >= 90 else 1 if n < 32 else 2) for n in range(120)]
    bursts = [48000*i+12000 for i in range(4)]
    originals = [source(s, root, "angle"+str(i), i) for i in range(3)]
    vfr = str(root/"phone.mov")
    fu.run([fu.FFMPEG, "-v", "error", "-i", originals[0], "-vf", "select='not(eq(mod(n,5),3))'",
            "-fps_mode", "vfr", "-output_ts_offset", "0.25", "-c:v", "libx264", "-crf", "10",
            "-c:a", "copy", vfr], check=True)
    scan = cadence.Scan(vfr)
    scan.run()
    assert scan.result.startswith("Variable"), scan.result
    s.ensure_media(vfr)
    items = s.place_media(vfr, 0., vtrack=p.tracks_of("video")[-1].id)
    s.structure()
    dest = root/"copy.mov"
    cfr.convert(s, items, dest, "30")
    assert items[0].unrendered["start_pts"] == .25
    s.select([c.id for c in items])
    p.clips.clear()
    s.select([])
    s.structure()
    originals[0] = str(dest)
    for i, path in enumerate(originals):
        proxy = str(root/f"proxy{i}.mov")
        fu.run([fu.FFMPEG, "-v", "error", "-i", path, "-vf", "drawbox=x=260:y=120:w=50:h=50:c=white:t=fill",
                "-af", "volume=0", "-c:v", "libx264", "-crf", "12", "-c:a", "pcm_s16le", proxy], check=True)
        p.media[path].proxy = proxy
    angles = [Clip("video", "", 0., 4., path=path) for path in originals]
    sid = clip_tools.merge(s, angles, "In Points", angles[0], 0, "Three cameras", "", multicam=True, master=angles[0])
    s.place_sequence(sid, 0.)
    s.structure()
    for n, k in cuts:
        s.set_playhead(n/30)
        assert multicam.switch(s, multicam.current(s), k, True)
    assert flatten.duplicate(s)
    assert len([c for c in p.clips if c.kind == "video"]) == 4
    modes = []
    for review in (False, True):
        path = encode(p, settings(p, "review" if review else "master", use_proxies=review))
        decoded = []
        for n, frame in enumerate(pictures(path)):
            code = sum((1 << i) for i in range(7) if frame[10, 12+20*i, 0] > 128)
            camera = int(np.argmax(frame[150, 160]))
            assert abs(code-oracle[n][0]) <= 1 and camera == oracle[n][1], (n, code, camera)
            assert (frame[140, 280].min() > 220) == review
            decoded.append([code, camera])
        assert len(decoded) == 120
        sound = audio(path)[:, 0]
        assert all(np.max(np.abs(sound[n:n+960])) > .15 and
                   np.max(np.abs(sound[n-1500:n-500])) < .1 for n in bursts)
        modes.append(dict(review=review, decoded=decoded, samples=len(sound)))
    report["B"] = dict(cadence=scan.result, cuts=cuts, oracle=oracle, burst_samples=bursts, outputs=modes)
    print("PASS B", scan.result, cuts)
    record()


def portrait():
    p = Project(width=180, height=320)
    folder = root/"Original"
    folder.mkdir()
    rng = np.random.default_rng(seed)
    colors = rng.integers(35, 200, (8, 6, 3), dtype=np.uint8)
    chart = np.repeat(np.repeat(colors, 40, axis=0), 30, axis=1)
    ref = np.clip(chart.astype(int)+10, 0, 255).astype(np.uint8)
    png = folder/"strip.png"
    cv2.imencode(".png", chart)[1].tofile(png)
    src = str(folder/"vertical.mov")
    fu.run([fu.FFMPEG, "-v", "error", "-loop", "1", "-i", str(png), "-r", "30", "-t", "2",
            "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", "-timecode", "01:02:03:00", src], check=True)
    p.media[src] = fu.probe(src)
    tr = p.tracks_of("video")[-1]
    sample_box = (0., 0., .7, .7)
    grade = region_grade(chart, ref, sample_box, sample_box, {}, 100)
    p.clips = [Clip("video", tr.id, 0., 2., path=src, lumetri=grade)]
    vi, en = Track("caption", "VI"), Track("caption", "EN")
    p.tracks[:0] = [vi, en]
    texts = ["Chào Việt Nam", "Hello"]
    for i, caption in enumerate((vi, en)):
        caption.caption_style = dict(font_size=54, color="#ffffff")
        p.clips.append(Clip("text", caption.id, 0., 2., text=texts[i], pos_y=.75 if not i else .35,
                            font_size=64, color="#ffffff", caption_overrides=["font_size"]))
    span = (.5, 1.5)
    bad = Clip("text", vi.id, .7, .2, text="")
    p.clips.append(bad)
    issues, _ = inspect(p, [vi.id, en.id], span)
    assert {"Overlap", "Too short", "Empty"} <= {i[2] for i in issues if i[0] == bad.id}
    p.clips.remove(bad)
    assert not inspect(p, [vi.id, en.id], span)[0]
    p.in_point, p.out_point = span
    data, files = packaging.plan(p.to_dict(), [p.seq_id], proxies=True)
    bundle = packaging.collect(data, files, root, "Portrait", lambda: False, lambda *_: None)
    folder.rename(root/"Renamed")
    moved = bundle.parent.rename(root/"Transferred")/bundle.name
    assert not packaging.verify(moved)
    q = Project.load(str(moved))
    assert all(Path(path).is_file() and (root/"Transferred") in Path(path).parents
               for path in packaging.sources(q.to_dict()))
    assert q.track(vi.id).caption_style == vi.caption_style
    assert q.clips[1].font_size == 64 and q.clips[1].caption_overrides == ["font_size"]
    fx = {"timecode": dict(on=True, track=tr.id, source="source", position="Top Center", size=5)}
    st = settings(q, "portrait", range=span, captions="burn", caption_track=vi.id,
                  caption_files=[[vi.id, "vi"], [en.id, "en"]], audio=False, effects=fx)
    clean = settings(q, "portrait-clean", range=span, audio=False)
    r = Renderer(export=True)
    review = FramePlan(q, st, 180, 320)
    base = FramePlan(q, clean, 180, 320)
    expected = review.picture(r, .5).copy()[:, :, :3]
    plain = base.picture(r, .5).copy()[:, :, :3]
    assert review.ctx["labels"]["source"] == "01:02:03:15", review.ctx
    assert not np.any(expected[78:154] != plain[78:154])
    assert np.sum(expected[200:275] != plain[200:275]) > 100 and np.any(expected[:60] != plain[:60])
    # Centers of held-out colour cells, outside both sample regions.
    points = [(y*40+20, 165) for y in range(8)]
    diff = max(abs(plain[y, x].astype(int) - ref[y, x]).max() for y, x in points)
    assert diff <= 8, diff
    r.clear()
    d = ExportDialog(q, str(root), "Portrait", playhead=.5)
    d.tabs.setCurrentIndex(4)
    d.captions.setCurrentIndex(d.captions.findData("burn"))
    d.caption_track.setCurrentIndex(d.caption_track.findData(vi.id))
    d.split_srt.setChecked(True)
    for k, suffix in ((vi.id, "vi"), (en.id, "en")):
        d.caption_rows[k][1].setText(suffix)
    d._set_effects(fx)
    d._render_preview()
    capture(d)
    d.close()
    metrics = {}
    for opt, target in ((clean, plain), (st, expected)):
        path = encode(q, opt)
        decoded = list(pictures(path))
        assert len(decoded) == 30
        error = np.abs(decoded[0].astype(float)-target)
        assert error.mean() < 6 and error[200:275].mean() < 8
        metrics[path.name] = dict(mae=float(error.mean()), caption_mae=float(error[200:275].mean()))
        cv2.imencode(".png", target)[1].tofile(root/(path.stem+"-raw.png"))
        cv2.imencode(".png", decoded[0])[1].tofile(root/(path.stem+"-decoded.png"))
    for suffix, word in zip(("vi", "en"), texts):
        assert parse_srt((root/f"portrait.{suffix}.srt").read_text(encoding="utf8")) == [(0., 1., word)]
    report["C"] = dict(package=moved.relative_to(root).as_posix(), verified=True, in_out=span, tc="01:02:03:15",
                       raw_max_color_error=int(diff), decoded=metrics, cue_flags=[i[2] for i in issues])
    print("PASS C", report["C"])
    record()


def delivery():
    p = Project(width=160, height=90, fps=12)
    t = np.arange(48000)/48000.
    one = np.sin(2*np.pi*440*t)*np.where((t >= .25) & (t < .27), .6, .04)
    stereo = np.column_stack([one, one*.5])
    wav = str(root/"pulses.wav")
    with wave.open(wav, "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", ""))
        for _ in range(120):
            stream.writeframes((stereo*32767).astype("<i2").tobytes())
    p.media[wav] = fu.probe(wav)
    at = p.tracks_of("audio")[0]
    at.output_bus = "2"
    p.submixes = {"2": {"fx": "Swap Channels", "output": "3"}, "3": {"fx": "Invert Polarity"}}
    cap = Track("caption", "EN")
    p.tracks.insert(0, cap)
    lut = root/"delivery.cube"
    cube = "LUT_3D_SIZE 2\n"+"".join(f"{r}.0 {g}.0 {b}.0\n" for b in (0, 1) for g in (0, 1) for r in (0, 1))
    lut.write_text(cube)
    p.clips = [Clip("audio", at.id, 0., 120., path=wav),
               Clip("color", p.tracks_of("video")[-1].id, 0., 120., fill="#004455"),
               Clip("text", cap.id, 1., 2., text="One")]
    st = settings(p, "long", captions="sidecar", caption_files=[[cap.id, "en"]],
                  effects={"lut": dict(on=True, path=str(lut), intensity=100)})
    taken = Path(st["out"])
    taken.write_bytes(b"OLD")
    side = root/"long.en.srt"
    side.write_bytes(b"PRIOR")
    queue_file = root/"queue.json"
    queue = ExportQueue(queue_file)
    queue.pause.setChecked(True)
    fingerprints = store.fingerprints(store.dependencies(p, st))
    for state in ("Encoding", "Checking"):
        queue.add(p, dict(st, replace=True), verified=fingerprints)
        queue.jobs[-1].state = state
    queue.persist()
    resume = ExportQueue(queue_file)
    assert not resume.busy() and not resume.pending and len(resume.jobs) == 2
    assert all(j.state=="Interrupted" and not j.st.get("replace") for j in resume.jobs)
    stamp = lut.stat()
    lut.write_text(cube.replace("1.0", "0.5"))
    os.utime(lut, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert stamp.st_size == lut.stat().st_size and stamp.st_mtime_ns == lut.stat().st_mtime_ns
    blocked = resume.jobs[0]
    result = []
    blocked.done.connect(lambda ok, msg: result.append((ok, msg)))
    blocked.run()
    assert not result[0][0] and "Changed" in result[0][1] and not (root/"long_2.mp4").exists()
    lut.write_text(cube)
    errors, free = store.review(p, st, set())
    assert not errors and Path(free).name == "long_2.mp4", errors
    path = encode(p, st)
    assert path.name == "long_2.mp4" and taken.read_bytes() == b"OLD" and side.read_bytes() == b"PRIOR"
    assert len(list(root.glob("long_*.mp4"))) == 1
    pcm = audio(path, 2)
    assert 5760000 <= len(pcm) <= 5762048, len(pcm)
    levels = abs(pcm[:5760000]).reshape(120, 48000, 2)
    assert (levels[:, 12000:12960, 1].max(1) > .5).all() and levels[:, :9600].max() < .1
    assert np.mean(abs(pcm[:48000] + stereo[:, ::-1])) < .01
    meter = Measurement(p, (0., 120.))
    meter.run()
    assert meter.result
    raw = analyze(meter._read, wav)
    compressed = analyze(meter._read, str(path))
    assert abs(meter.result["integrated"]-raw["integrated"]) <= .2
    assert abs(meter.result["peak"]-raw["peak"]) <= .3
    assert abs(compressed["integrated"]-raw["integrated"]) < 1
    sub = root/"long_2.en.srt"
    before = sub.read_bytes()
    sub.write_bytes(before.replace(b"One", b"Two"))
    baseline = report["exports"][path.name]["qc"]["files"]
    check = FullCheck(dict(st, out=str(path)), p.to_dict(), "long", baseline)
    check.run()
    assert check.report["status"] == "Fail" and any(row[0]=="Previous verified set" and row[3]=="Fail"
                                                   for row in check.report["rows"])
    sub.write_bytes(before)
    report["D"] = dict(samples=len(pcm), bursts=120, interrupted=2, lut_blocked=True, corrupt_srt=check.report,
                       lufs_dbtp=[[r["integrated"], r["peak"]] for r in (raw, meter.result, compressed)])
    print("PASS D", len(pcm), report["D"]["lufs_dbtp"])
    record()


def four_k():
    p = Project(width=3840, height=2160, fps=24)
    source_file = str(root/"source4k.mp4")
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=3840x2160:rate=24:duration=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-threads", "4", source_file], check=True)
    p.media[source_file] = fu.probe(source_file)
    p.clips.append(Clip("video", p.tracks_of("video")[-1].id, 0, 1, path=source_file))
    encode(p, settings(p, "software4k", audio=False, preset="ultrafast"))
    print("PASS separate 4K software check")


if os.environ.get("ASTROCUT_P84_4K") == "1":
    four_k()
else:
    recovery_case()
    phone()
    portrait()
    delivery()

print("FAILS: 0")
