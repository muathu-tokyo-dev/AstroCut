"""Voice cleanup tests. An optional speech.wav in scratch enables local ASR validation."""
import sys
import wave
from pathlib import Path

import numpy as np
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, sys.argv[1])
from editor import vo_cleanup as vo
from editor.model import Project, Clip
from editor.session import Session

app = QApplication(sys.argv)
scratch = Path(sys.argv[2])
work = scratch / "out"
session = Session()


def decide(texts, reject=False, bad=-1):
    db = np.full(300*len(texts), -100.)
    peaks = np.zeros_like(db)
    words = []
    for i, text in enumerate(texts):
        for j, token in enumerate(text.split()):
            a = i*300 + 30 + 25*j
            db[a:a+25] = -15
            peaks[a:a+25] = 1. if i == bad else .2
            words.append(vo.Word(a, a+25, token, .95))
    return [e for e in vo.plan(db, peaks, [], words, lambda *_: not reject) if e.reason != "Pause"]


same = ["Hôm nay mình đi chơi.", "Hôm nay mình đi chơi."]
assert decide(same, bad=0)[0].start == 0
assert decide(same, bad=1)[0].start > 0
assert not decide(same, reject=True)
assert not decide(["năm 2023.", "năm 2024."])
assert not decide(["nhiệt độ -10", "nhiệt độ 10"])
assert not decide(["đúng 7 giờ", "đúng 7 giờ tối"])
assert not decide(["anh đi rồi.", "anh đi rồi sao"])
assert abs(vo.pitch(np.sin(np.arange(16000)*2*np.pi/100), 0, 100)-160) < 3
assert vo.pitch(np.zeros(16000), 0, 100) is None
assert not decide(["tôi thích nó", "tôi không thích nó"])
assert not decide(["rất", "rất", "rất khó"])
assert decide(["mình sẽ", "mình sẽ đi"])[0].reason == "Restart"
assert decide(["tôi", "tôi muốn nói"])[0].reason == "Restart"
assert decide(["bây giờ", "ừm", "chúng ta đi"])[0].reason == "Filler"
assert not vo.plan(np.full(400, -90.), np.zeros(400), [(0, 400)])
assert not vo.plan(np.full(400, -90.), np.zeros(400), [])
x = np.zeros((vo.RATE*4, 2), np.float32)
x[:vo.RATE] = .125
x[-vo.RATE:] = -.25
x[2*vo.RATE:2*vo.RATE+4800, 1] = .005
edits = vo.plan(*vo.levels(x), [])
assert len(edits) == 2 and all(not (e.start < 2*vo.RATE < e.end) for e in edits)


def source(path):
    p = Project()
    t, other = p.tracks_of("audio")[:2]
    session.reset(p, None)
    m = session.ensure_media(str(path))
    assert m and m.has_audio
    p.clips.extend([Clip("audio", t.id, .5, m.duration, path=m.path),
                    Clip("audio", other.id, 0, m.duration, path=m.path)])
    session.commit()
    return t, other, vo.isolate(p, t.id)


check = lambda: None
original = work/"Lời thoại.wav"
vo.write_wav(x, [], original, 1., check)
t, other, isolated = source(original)
assert len(isolated[0].clips) == 1 and isolated[1] == .5
edits, before, after, n = vo.analyze(isolated, work, "vi", None, print, check)
assert before == len(x) and after == before-sum(e.end-e.start+vo.FADE for e in edits)
clean = work/"Cleaned.wav"
with wave.open(str(clean)) as wav:
    assert wav.getparams()[:4] == (2, 3, 48000, after)
    assert wav.readframes(1) == b"\x00\x00\x10"*2
    wav.setpos(after-1)
    assert wav.readframes(1) == b"\x00\x00\xe0"*2
new = vo.apply_track(session, t.id, .5, clean)
assert t.muted and not other.muted and session.project.clips_on(new.id)[0].start == .5
assert len(session.project.clips) == 3
saved = str(work/"VO.hcproj")
session.project.save(saved)
loaded = Project.load(saved)
assert loaded.track(t.id).muted and loaded.clips_on(new.id)[0].path == str(clean)
session.undo()
assert not session.project.track(t.id).muted and not session.project.track(new.id)
session.redo()
assert session.project.track(t.id).muted and session.project.track(new.id)
assert len(session.project.clips_on(other.id)) == 1
from editor.vo_cleanup_dialog import CleanupDialog, copy_new
from PyQt6.QtTest import QTest

session.path = saved
dlg = CleanupDialog(None, session, t.id, work)
dlg.model.setCurrentIndex(3)
dlg.clean.click()
for _ in range(1000):
    if dlg.job is None:
        break
    QTest.qWait(10)
assert dlg.job is None and dlg.analysis, dlg.status.text()
dlg.before.click()
dlg.player.setPosition(3000)
dlg.after.click()
assert dlg.player.position() < 3000
dlg.before.click()
assert abs(dlg.player.position()-3000) < 2
dlg.pause.click()
try:
    copy_new(clean, original)
except FileExistsError:
    pass
else:
    raise AssertionError("Overwrote existing media")
dlg.apply.click()
assert dlg.analysis is not None and len(session.project.clips) == 4, dlg.status.text()
assert Path(session.project.clips[-1].path).parent == work/"Voice Overs"
session.undo()
assert len(session.project.clips) == 3

for name, language in (("speech", "en"), ("vietnamese", "vi")):
    fixture = scratch/(name+".wav")
    if not fixture.exists():
        continue
    t, other, isolated = source(fixture)
    size = "medium" if language == "vi" else "small"
    edits, before, after, n = vo.analyze(isolated, work, language, size, print, check)
    print("ASR", language, edits, before/vo.RATE, after/vo.RATE, n)
    assert n > 0 and after < before
    assert [e.reason for e in edits if e.reason != "Pause"] == ["Retake"]
    from faster_whisper import WhisperModel
    model = WhisperModel(size, device="cpu", compute_type="int8", local_files_only=True)
    for filename in ("Original.wav", "Cleaned.wav"):
        segments, _ = model.transcribe(str(work/filename), language=language, temperature=0.)
        text = " ".join(s.text for s in segments)
        print(filename, text)
        if filename == "Cleaned.wav":
            required = ("hòn đảo", "7 giờ", "không mở", "8 giờ", "1234") if language == "vi" else (
                "island", "7", "not open", "8")
            assert all(t in text.casefold() for t in required)
    del model
print("OK")
