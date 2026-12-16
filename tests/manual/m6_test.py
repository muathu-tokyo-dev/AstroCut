"""Medium #6: Text-Based Editing — transcript model, Text panel (select -> In/Out, click -> seek, Delete ->
Extract, Lift, search, playhead follow), From Captions, Speech-to-Text result routing, undo, save/load.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m6_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import transcript as tx
from editor.model import Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# ---------- 1. transcript model
segs = tx.from_segments([(0.0, 2.0, "hello there my friend"), (2.5, 4.0, "this is a test", None),
                         (4.0, 6.0, "real words", [(4.1, 4.6, " real"), (4.7, 5.5, " words")])])
check(len(segs) == 3 and [w[2] for w in segs[0]["words"]] == ["hello", "there", "my", "friend"],
      "segments split into words")
check(segs[0]["words"][0][0] == 0.0 and segs[0]["words"][-1][1] == 2.0 and
      all(a[1] <= b[0] + 1e-6 for a, b in zip(segs[0]["words"], segs[0]["words"][1:])), "estimated word times tile the segment")
check(segs[2]["words"] == [[4.1, 4.6, "real"], [4.7, 5.5, "words"]], "Whisper word timestamps are kept (trimmed)")
check(tx.word_at(segs, 4.2) == (2, 0) and tx.word_at(segs, 4.65) is None, "word_at finds the playing word")
c1 = tx.cut(segs, 2.5, 4.0, ripple=True)
check(len(c1) == 2 and abs(c1[1]["words"][0][0] - 2.6) < 1e-6, "ripple cut removes words and shifts later ones")
c2 = tx.cut(segs, 2.5, 4.0, ripple=False)
check(len(c2) == 2 and c2[1]["words"][0][0] == 4.1, "lift cut keeps later times")

# ---------- 2. app
src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
check("text" in w.docks and w.docks["text"].windowTitle() == "Text", "Text panel exists (Window menu / workspaces)")
tp = w.text_panel
check(not tp.extract_b.isEnabled() and "No transcript" in tp.view.toPlainText(), "empty: placeholder, buttons off")

A = s.place_media(src, 0.0, None, 0.0, 4.0)
B = s.place_media(src, 4.0, None, 0.0, 4.0)
s.structure()
dur0 = s.project.duration()
tp.set_transcript(tx.from_segments([(0.0, 2.0, "hello there my friend"), (2.4, 4.0, "this is a test"),
                                    (4.0, 8.0, "second clip words go here now")]))
pump()
txt = tp.view.toPlainText()
check("hello there my friend" in txt and "00:00:00:00" in txt and len(tp.spans) == 14, f"transcript shown ({len(tp.spans)} words)")
check(tp.extract_b.isEnabled(), "buttons enabled")

# select "there my" -> In / Out
tp.select_words(1, 2)
pump()
pr = s.project
k1, k2 = tp.spans[1], tp.spans[2]
check(abs(pr.in_point - k1[2]) < 1e-3 and abs(pr.out_point - k2[3]) < 1e-3, f"selection sets In/Out ({pr.in_point:.2f}-{pr.out_point:.2f})")
check("2 words" in tp.info.text(), "selection info")

# click a word -> seek
tp._on_click(tp.spans[5][0] + 1)
pump()
check(abs(s.playhead - tp.spans[5][2]) < 1e-3, "clicking a word moves the playhead to it")
check(tp.current_word() == 5 and tp.view.extraSelections(), "current word is highlighted")
s.set_playhead(tp.spans[9][2] + 0.01)
pump()
check(tp.current_word() == 9, "highlight follows the playhead")

# Delete key -> Extract ("this is a test": 2.4-4.0)
s.select([next(c for c in A if c.kind == "video").id])
tp.select_words(4, 7)
a, b = tp.spans[4][2], tp.spans[7][3]
ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
QApplication.sendEvent(tp.view, ev)
check(ev.isAccepted(), "Delete is claimed by the transcript (not the timeline's Delete Clip)")
n_clips = len(s.project.clips)
QApplication.sendEvent(tp.view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
pump()
pr = s.project
check(abs(pr.duration() - (dur0 - (b - a))) < 0.02, f"Delete extracts the words' time ({dur0:.2f} -> {pr.duration():.2f})")
check(all(c.start >= 0 for c in pr.clips) and len(pr.clips) >= n_clips - 0, "clips kept (trimmed, not deleted)")
words = [x[4] for x in tx.flat(pr.transcript)]
check("this" not in words and "test" not in words and len(words) == 10, f"words removed from the transcript ({len(words)})")
sec = next(g for g in pr.transcript if g["words"][0][2] == "second")
check(abs(sec["s"] - (4.0 - (b - a))) < 0.05, "later words moved left with the video")
check(pr.in_point < 0 and pr.out_point < 0, "In/Out cleared after extract")
check("this is a test" not in tp.view.toPlainText(), "panel refreshed")
s.undo()
pump()
pr = s.project
check(abs(pr.duration() - dur0) < 1e-3 and len(tx.flat(pr.transcript)) == 14, "one undo restores video and transcript")
check("this is a test" in tp.view.toPlainText(), "panel follows undo")

# Lift: gap stays
tp.select_words(1, 2)
a, b = tp.spans[1][2], tp.spans[2][3]
tp.lift_b.click()
pump()
pr = s.project
vids = sorted((c for c in pr.clips if c.kind == "video"), key=lambda c: c.start)
check(abs(pr.duration() - dur0) < 1e-3 and any(abs(c.start - b) < 0.02 for c in vids), "Lift leaves a gap")
check(len(tx.flat(pr.transcript)) == 12 and tx.flat(pr.transcript)[1][2] > 1.0, "Lift removes words, keeps times")
s.undo()
pump()

# nothing selected -> message, no change
msgs = []
s.message.connect(lambda t, ms=0: msgs.append(t))
c = tp.view.textCursor()
c.clearSelection()
tp.view.setTextCursor(c)
check(not tp.cut(True) and msgs and "Select" in msgs[-1], "Extract with no selection explains")

# search
tp.search.setText("clip")
pump()
check(tp.count.text() == "1 found" and tp._matches, "search finds words")
tp.next_match(1)
pump()
k = tp.words_in(*tp._matches[0])[0]
check(abs(s.project.in_point - tp.spans[k][2]) < 1e-3, "next result selects it and marks In/Out")
tp.search.setText("")

# From Captions
for cc in list(s.project.clips):
    s.project.clips.remove(cc)
s.project.transcript = []
s.structure()
trk = w.captions.caption_track()
for t0, body in ((0.0, "first caption here"), (3.0, "and another one")):
    cap = w.captions.new_caption(t0, 2.0, body)
    cap.track_id = trk.id
    s.project.clips.append(cap)
s.structure()
tp.from_captions()
pump()
check([x[4] for x in tx.flat(s.project.transcript)][:3] == ["first", "caption", "here"] and len(tp.spans) == 6,
      "From Captions builds the transcript")

# Speech-to-Text routing (no Whisper needed): word timestamps -> transcript only
subs = [(0.5, 1.5, "xin chào", [(0.5, 0.9, " xin"), (1.0, 1.5, " chào")])]
n_caps = len(w.captions.captions())
w._stt_target = "text"
w._on_transcribed(subs, "")
pump()
check(s.project.transcript[0]["words"] == [[0.5, 0.9, "xin"], [1.0, 1.5, "chào"]] and len(w.captions.captions()) == n_caps,
      "Transcribe Sequence stores word-timed transcript, adds no captions")
w._stt_target = "captions"
w._on_transcribed(subs, "")
pump()
check(len(w.captions.captions()) == n_caps + 1 and s.project.transcript, "Speech to Text from Captions still adds captions")
check(w.docks["captions"].isVisible() and w.docks["text"].isVisible(), "Captions workspace includes the Text panel")

# save / load
p2 = Project.from_dict(s.project.to_dict())
check(p2.transcript == s.project.transcript, "transcript survives save / load")
w.set_workspace("Editing")
pump()
w.show_panel("text")
pump()
w.docks["text"].grab().save(os.path.join(out, "m6_text_panel.png"))

print(f"FAILS: {len(fails)}")
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
