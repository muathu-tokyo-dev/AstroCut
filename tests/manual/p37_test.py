"""P-37 Timeline frame accuracy against Premiere Pro 2021: Source Patching, Track Targeting, Sync Lock, a locked
track. argv: app_dir scratch_dir
Fixture V1–V3 / A1–A3, V3 with Sync Lock off, A3 locked, at 29.97 DF and at 25 fps. After every command: clip
ids, first / last frames (whole frames), A/V offsets of linked clips, playhead, and Undo back to the same state.
Commands: Extract and Lift on targeted tracks, Ripple Delete, Add Edit, Paste and Paste Insert (Premiere 2021:
to the lowest targeted track, never a locked one), edit-point navigation, Insert / Overwrite from the Source
monitor with a source track switched off."""
import json
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"p37-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, Track, new_id
from editor.theme import apply_theme
from editor.timecode import DF, exact_rate
from editor import ffmpeg_utils as fu

app = QApplication(sys.argv)
apply_theme(app)
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def pump(ms=20):
    QTest.qWait(ms)


work = Path(sys.argv[2])
src = str(work / "sample.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=8", "-f",
            "lavfi", "-i", "sine=frequency=330:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", src], check=True)
tone = str(work / "p37_tone.wav")
if not os.path.exists(tone):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=20", tone], check=True)

w = MainWindow()
w.resize(1600, 940)
w.show()
pump(150)
s = w.s


def fixture(rate):
    """V1 A[0,120) + A1 a[0,120) linked, V2 B[60,150), V3 C[30,90) (Sync Lock off), A2 D[0,180),
    A3 E[0,180) locked; frames at `rate`."""
    p = Project()
    p.width, p.height = 640, 360
    p.fps = int(round(rate))
    p.settings = {"rate": rate, **({"display_format": DF} if abs(rate - 29.97) < 0.01 else {})}
    p.media[src] = fu.probe(src)
    p.media[tone] = fu.probe(tone)
    vids, auds = p.tracks_of("video"), p.tracks_of("audio")
    while len(vids) < 3:
        p.tracks.insert(0, Track("video", f"Video {len(vids) + 1}"))
        vids = p.tracks_of("video")
    while len(auds) < 3:
        p.tracks.append(Track("audio", f"Audio {len(auds) + 1}"))
        auds = p.tracks_of("audio")
    V1, V2, V3 = vids[-1], vids[-2], vids[-3]
    A1, A2, A3 = auds[0], auds[1], auds[2]
    V3.sync_lock = False
    A3.locked = True
    f = lambda n: n / exact_rate(rate)
    link = new_id()
    p.clips += [Clip("video", V1.id, f(0), f(120), path=src, link_id=link),
                Clip("audio", A1.id, f(0), f(120), path=src, link_id=link),
                Clip("color", V2.id, f(60), f(90), fill="#4060a0"),
                Clip("color", V3.id, f(30), f(60), fill="#a04060"),
                Clip("audio", A2.id, f(0), f(180), path=tone),
                Clip("audio", A3.id, f(0), f(180), path=tone)]
    for c, n in zip(p.clips, "AaBCDE"):
        c.label = n          # a tag for the checks (the colour label field)
    return p, {"V1": V1.id, "V2": V2.id, "V3": V3.id, "A1": A1.id, "A2": A2.id, "A3": A3.id}


def layout(rate, T):
    """{track: [(name, first frame, end frame)]}, whole frames only (else the raw value)."""
    names = {v: k for k, v in T.items()}
    res = {k: [] for k in T}
    for c in s.project.clips:
        a, b = c.start * rate, c.end * rate
        fa = round(a) if abs(a - round(a)) < 1e-6 else a
        fb = round(b) if abs(b - round(b)) < 1e-6 else b
        res[names[c.track_id]].append((c.label, fa, fb))
    return {k: sorted(v, key=lambda x: x[1]) for k, v in res.items()}


def state():
    d = s.project.to_dict()
    return json.dumps(d, sort_keys=True, default=str)


def target(T, *names):
    for t in s.project.tracks:
        t.targeted = any(T[n] == t.id for n in names)
    s.commit()


def synced_links():
    """Linked video/audio pairs: same start and in point (no A/V offset)."""
    by = {}
    for c in s.project.clips:
        if c.link_id:
            by.setdefault(c.link_id, []).append(c)
    return all(len({(round(c.start, 6), round(c.in_point, 6)) for c in cs}) == 1 for cs in by.values())


def undo_back(before, what):
    n = 0
    while state() != before and n < 6:
        s.undo()
        n += 1
    check(state() == before, f"{what}: Undo brings everything back ({n} step{'s' if n != 1 else ''})")


for nominal, label in ((29.97, "29.97 DF"), (25.0, "25 fps")):
    p, T = fixture(nominal)
    rate = exact_rate(nominal)          # 30000/1001: the frame grid of the app
    s.reset(p, None)
    pump(100)
    F = 1 / rate
    pr = s.project
    base = state()
    L0 = layout(rate, T)
    check(L0["V1"] == [("A", 0, 120)] and L0["A3"] == [("E", 0, 180)], f"[{label}] fixture")

    # ------------------------------------------------ Extract [30,60) on V1 / A1
    target(T, "V1", "A1")
    pr.in_point, pr.out_point = 30 * F, 60 * F
    s.commit()
    before = state()
    s.extract()
    pump()
    L = layout(rate, T)
    check(L["V1"] == [("A", 0, 30), ("A", 30, 90)] and L["A1"] == [("a", 0, 30), ("a", 30, 90)],
          f"[{label}] Extract: the targeted tracks lose 30 frames and close up ({L['V1']})")
    check(L["V2"] == [("B", 30, 120)], f"[{label}] Extract: a sync-locked track follows ({L['V2']})")
    check(L["V3"] == [("C", 30, 90)], f"[{label}] Extract: Sync Lock off stays put ({L['V3']})")
    check(L["A2"] == [("D", 0, 30), ("D", 30, 150)], f"[{label}] Extract: sync-locked audio loses the range too ({L['A2']})")
    check(L["A3"] == [("E", 0, 180)], f"[{label}] Extract: the locked track is untouched")
    check(synced_links(), f"[{label}] Extract: linked clips keep their A/V offset")
    undo_back(before, f"[{label}] Extract")

    # ------------------------------------------------ Lift
    s.lift()
    pump()
    L = layout(rate, T)
    check(L["V1"] == [("A", 0, 30), ("A", 60, 120)] and L["V2"] == [("B", 60, 150)] and L["A2"] == [("D", 0, 180)],
          f"[{label}] Lift: a gap on the targeted tracks only ({L['V1']})")
    undo_back(before, f"[{label}] Lift")
    pr = s.project
    pr.in_point = pr.out_point = -1.0
    s.commit()

    # ------------------------------------------------ Add Edit on the targeted track only
    target(T, "V3")
    s.set_playhead(45 * F)
    before = state()
    s.razor(s.playhead)
    pump()
    L = layout(rate, T)
    check(L["V3"] == [("C", 30, 45), ("C", 45, 90)] and L["V1"] == [("A", 0, 120)] and L["A2"] == [("D", 0, 180)],
          f"[{label}] Add Edit cuts the targeted track only ({L['V3']})")
    undo_back(before, f"[{label}] Add Edit")

    # ------------------------------------------------ edit points follow the targeting
    s.set_playhead(0.0)
    w.jump_edit(1)
    first = round(s.playhead * rate, 6)
    w.jump_edit(1)
    second = round(s.playhead * rate, 6)
    check((first, second) == (30, 90), f"[{label}] Down arrow stops at the targeted track's edits ({first}, {second})")
    target(T, *T)

    # ------------------------------------------------ Paste: the lowest targeted track (Premiere 2021)
    c = next(x for x in s.project.clips if x.label == "C")
    s.select([c.id], linked=False)
    s.copy_selection()
    target(T, "V2", "A1")
    s.set_playhead(150 * F)
    before = state()
    s.paste()
    pump()
    L = layout(rate, T)
    check(L["V2"] == [("B", 60, 150), ("C", 150, 210)] and L["V3"] == [("C", 30, 90)],
          f"[{label}] Paste goes to the lowest targeted track ({L['V2']})")
    undo_back(before, f"[{label}] Paste")
    target(T, "V1", "V2")
    s.project.track(T["V1"]).locked = True
    s.commit()
    s.set_playhead(150 * F)
    s.paste()
    pump()
    L = layout(rate, T)
    check(L["V1"] == [("A", 0, 120)] and ("C", 150, 210) in L["V2"],
          f"[{label}] …never onto a locked track ({L['V1']} / {L['V2']})")
    s.undo()
    s.project.track(T["V1"]).locked = False
    s.commit()

    # ------------------------------------------------ Paste Insert: ripples at the playhead, sync-locked tracks follow
    target(T, "V2")
    s.set_playhead(60 * F)
    before = state()
    s.paste(insert=True)
    pump()
    L = layout(rate, T)
    check(L["V2"] == [("C", 60, 120), ("B", 120, 210)], f"[{label}] Paste Insert pushes the target track ({L['V2']})")
    check(L["V1"] == [("A", 0, 60), ("A", 120, 180)] and L["A2"] == [("D", 0, 60), ("D", 120, 240)],
          f"[{label}] Paste Insert: sync-locked tracks open the same gap ({L['V1']})")
    check(L["V3"] == [("C", 30, 90)] and L["A3"] == [("E", 0, 180)], f"[{label}] …Sync Lock off and locked stay put")
    check(synced_links(), f"[{label}] Paste Insert: linked clips keep their A/V offset")
    undo_back(before, f"[{label}] Paste Insert")

    # ------------------------------------------------ Ripple Delete
    b = next(x for x in s.project.clips if x.label == "C")
    target(T, *T)
    before = state()
    s.delete([b.id], ripple=True)
    pump()
    L = layout(rate, T)
    check(not L["V3"] and L["A3"] == [("E", 0, 180)] and L["V1"] == [("A", 0, 120)],
          f"[{label}] Ripple Delete on a Sync Lock off track moves nothing else ({L['V1']})")
    undo_back(before, f"[{label}] Ripple Delete")

    # ------------------------------------------------ Insert / Overwrite from the Source monitor, audio patch off
    pr = s.project
    pr.patch_audio = "off"
    s.commit()
    s.set_playhead(30 * F)
    before = state()
    w._source_insert(src, 0.0, 30 * F, "insert")
    pump()
    L = layout(rate, T)
    new_v = [x for x in L["V1"] if x[0] not in ("A",)]
    check(len(new_v) == 1 and new_v[0][1:] == (30, 60) and L["A1"] == [("a", 0, 30), ("a", 60, 150)],
          f"[{label}] Insert with A1 unpatched: video only, sync-locked A1 opens the gap ({L['V1']} / {L['A1']})")
    check(L["V3"] == [("C", 30, 90)] and L["A3"] == [("E", 0, 180)] and abs(s.playhead * rate - 60) < 1e-6,
          f"[{label}] Insert: Sync Lock off / locked stay, playhead after the new clip ({s.playhead * rate:.3f})")
    undo_back(before, f"[{label}] Insert")
    pr = s.project
    pr.patch_audio = ""
    s.commit()
    s.set_playhead(30 * F)
    before = state()
    w._source_insert(src, 0.0, 30 * F, "overwrite")
    pump()
    L = layout(rate, T)
    check(len(L["V1"]) == 3 and L["V1"][1][1:] == (30, 60) and len(L["A1"]) == 3 and L["V2"] == [("B", 60, 150)],
          f"[{label}] Overwrite: replaces 30 frames on V1 and A1, nothing moves ({L['V1']})")
    check(synced_links(), f"[{label}] Overwrite: new linked clips in sync")
    undo_back(before, f"[{label}] Overwrite")
    check(state() == base, f"[{label}] every command undone leaves the fixture as it was")

# ------------------------------------------------ Edit menu: Paste Insert (Ctrl+Shift+V) next to Paste
from PyQt6.QtGui import QAction, QKeySequence
acts = {a.text(): a for a in w.findChildren(QAction)}
pi = acts.get("Paste Insert")
check(pi is not None and pi.shortcut() == QKeySequence("Ctrl+Shift+V"), "Edit > Paste Insert is on Ctrl+Shift+V")
same = [a.text() for a in w.findChildren(QAction) if a is not pi and a.shortcut() == QKeySequence("Ctrl+Shift+V")]
check(not same, f"Ctrl+Shift+V is used by nothing else ({same})")
p, T = fixture(25.0)
s.reset(p, None)
pump(100)
target(T, "V2", "A2")
c = next(c for c in s.project.clips if c.label == "C")
s.select([c.id], linked=False)
w.timeline.setFocus()
pump()
s.copy_selection()
s.set_playhead(60 / 25)
pi.trigger()
pump()
L = layout(25, T)
check(L["V2"] == [("C", 60, 120), ("B", 120, 210)], f"the menu action does Paste Insert on the timeline ({L['V2']})")

# ------------------------------------------------ mouse on the timeline: Alt+drag duplicates, Alt+click, snapping
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
from editor.timeline import HEADER_W
NM, ALT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.AltModifier


def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))


def drag(x0, y0, x1, y1, mods=NM):
    mouse(tl, QEvent.Type.MouseButtonPress, x0, y0, mods)
    for i in range(1, 7):
        mouse(tl, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6, mods)
    mouse(tl, QEvent.Type.MouseButtonRelease, x1, y1, mods)
    pump()


R = 25.0
p, T = fixture(R)
s.reset(p, None)
pump(100)
s.set_tool("select")
tl = w.timeline
tl.pps, tl.offset = 100.0, 0.0                 # 4 px a frame
tl.update()
pump()
rowy = {tr.id: ty + h / 2 for tr, ty, h in tl.rows()}
X = lambda f: HEADER_W + f / R * tl.pps
by = lambda tag: [c for c in s.project.clips if c.label == tag]

s.select([])
n0, before = s.history.index, state()
idC = by("C")[0].id
drag(X(60), rowy[T["V3"]], X(150), rowy[T["V3"]], ALT)
L = layout(R, T)
copies = [c for c in by("C") if c.id != idC]
check(L["V3"] == [("C", 30, 90), ("C", 120, 180)] and s.project.clip(idC) is not None,
      f"Alt+drag duplicates: the original stays, the copy lands at the drop place ({L['V3']})")
check(len(copies) == 1 and s.selected == [copies[0].id] and s.history.index - n0 == 1,
      f"…the copy alone is selected, 1 undo step ({len(s.selected)} selected, {s.history.index - n0} steps)")
undo_back(before, "Alt+drag duplicate")

s.select([])
mouse(tl, QEvent.Type.MouseButtonPress, X(20), rowy[T["V1"]])
mouse(tl, QEvent.Type.MouseButtonRelease, X(20), rowy[T["V1"]])
pump()
A0, a0 = by("A")[0], by("a")[0]
check(sorted(s.selected) == sorted([A0.id, a0.id]), "a click on a linked clip selects video and audio")
drag(X(20), rowy[T["V1"]], X(170), rowy[T["V1"]], ALT)
L = layout(R, T)
newA = [c for c in by("A") if c.id != A0.id]
newa = [c for c in by("a") if c.id != a0.id]
check(L["V1"] == [("A", 0, 120), ("A", 150, 270)] and L["A1"] == [("a", 0, 120), ("a", 150, 270)],
      f"Alt+drag of a selected linked clip duplicates video and audio ({L['V1']} / {L['A1']})")
check(newA and newa and newA[0].link_id and newA[0].link_id == newa[0].link_id != A0.link_id
      and A0.link_id == a0.link_id, "…the copies are linked to each other, the originals keep their link")
undo_back(before, "Alt+drag linked duplicate")

s.select([])
mouse(tl, QEvent.Type.MouseButtonPress, X(20), rowy[T["V1"]], ALT)
mouse(tl, QEvent.Type.MouseButtonRelease, X(20), rowy[T["V1"]], ALT)
pump()
check(s.selected == [by("A")[0].id], "Alt+click selects one side of a linked clip")
s.select([by("A")[0].id], linked=True)
mouse(tl, QEvent.Type.MouseButtonPress, X(20), rowy[T["V1"]], ALT)
mouse(tl, QEvent.Type.MouseButtonRelease, X(20), rowy[T["V1"]], ALT)
pump()
check(s.selected == [by("A")[0].id], "…also when both sides were selected")

s.snapping = True
drag(X(100), rowy[T["V2"]], X(161), rowy[T["V2"]])
check(layout(R, T)["V2"] == [("B", 120, 210)], f"Snapping on: the clip start snaps to the edit at frame 120 ({layout(R, T)['V2']})")
undo_back(before, "Snapped move")
s.snapping = False
drag(X(100), rowy[T["V2"]], X(161), rowy[T["V2"]])
check(layout(R, T)["V2"] == [("B", 121, 211)], f"Snapping off: the clip lands where it was dropped ({layout(R, T)['V2']})")
undo_back(before, "Unsnapped move")
s.snapping = True

# ------------------------------------------------ frame accuracy with Reverse, Frame Hold and Time Remapping
for nominal, label in ((29.97, "29.97 DF"), (25.0, "25 fps")):
    rate = exact_rate(nominal)
    F = 1 / rate
    p, T = fixture(nominal)
    cl = {c.label: c for c in p.clips}
    cl["A"].reverse = True
    cl["A"].trans_in = {"type": "cross", "dur": 10 * F}
    cl["A"].trans_out = {"type": "cross", "dur": 10 * F}
    for tag, kw in (("B", {"hold": 1.0}), ("C", {"keyframes": {"remap": [[0.0, 1.0, "linear"], [40 * F, 0.5, "linear"]]}})):
        old = cl[tag]
        new = Clip("video", old.track_id, old.start, old.duration, path=src, **kw)
        new.label = tag
        p.clips[p.clips.index(old)] = new
    s.reset(p, None)
    pump(100)
    vt = [T["V1"], T["V2"], T["V3"]]

    def srcmap():
        out = {}
        for tid in vt:
            for c in s.project.clips_on(tid):
                f0, f1 = round(c.start * rate), round(c.end * rate)
                for f in range(f0, f1):
                    out[(tid, f)] = c.src_time((f + 0.5) * F)
        return out

    m0 = srcmap()
    names = {v: k for k, v in T.items()}

    def same(a, b):
        # the same source frame: Time Remapping integrates numerically (well under a quarter frame)
        return a is not None and abs(a - b) < 0.25 / 30
    target(T, "V1", "V2", "V3")
    before = state()
    for fr in (45, 75):
        s.set_playhead(fr * F)
        s.razor(s.playhead)
    pump()
    m1 = srcmap()
    bad = [(names[k[0]], k[1], m0[k], m1.get(k)) for k in m0 if not same(m1.get(k), m0[k])]
    check(not bad, f"[{label}] Add Edit on reversed / held / remapped clips: every frame shows the same source {bad[:4]}")
    A = sorted((c for c in s.project.clips if c.track_id == T["V1"]), key=lambda c: c.start)
    check(A[0].trans_in and not A[0].trans_out and A[-1].trans_out and not A[-1].trans_in
          and all(not (c.trans_in or c.trans_out) for c in A[1:-1]),
          f"[{label}] Add Edit: the transitions stay at the clip's outer edges")
    undo_back(before, f"[{label}] Add Edit (reverse/hold/remap)")

    s.project.in_point, s.project.out_point = 30 * F, 60 * F
    s.commit()
    before = state()
    s.extract()
    pump()
    m1 = srcmap()
    bad = [(names[tid], f, v, m1.get((tid, f if f < 30 else f - 30))) for (tid, f), v in m0.items()
           if not 30 <= f < 60 and not same(m1.get((tid, f if f < 30 else f - 30)), v)]
    check(not bad, f"{bad[:4]} " + f"[{label}] Extract on reversed / held / remapped clips: the frames after the gap move up unchanged")
    undo_back(before, f"[{label}] Extract (reverse/hold/remap)")

    s.project.in_point, s.project.out_point = 100 * F, 130 * F
    s.commit()
    before = state()
    s.extract()
    pump()
    A = [c for c in s.project.clips if c.track_id == T["V1"]]
    check(len(A) == 1 and A[0].trans_in and not A[0].trans_out,
          f"[{label}] Extract over a clip end removes its transition there (Premiere), the other edge keeps its own")
    undo_back(before, f"[{label}] Extract over a transition")
    s.project.in_point = s.project.out_point = -1.0
    s.commit()

    # trimming a reversed clip with the mouse keeps the frames that stay
    tl.pps, tl.offset = 100.0, 0.0
    tl.update()
    pump()
    rowy = {tr.id: ty + h / 2 for tr, ty, h in tl.rows()}
    X = lambda f: HEADER_W + f * F * tl.pps
    s.select([])
    for edge, x0, x1, keep in (("Out", X(120) - 2, X(100), range(0, 100)), ("In", X(0) + 2, X(20), range(20, 120))):
        before = state()
        drag(x0, rowy[T["V1"]], x1, rowy[T["V1"]], ALT)        # Alt: the video alone
        m1 = srcmap()
        bad = [f for f in keep if not same(m1.get((T["V1"], f)), m0[(T["V1"], f)])]
        A = [c for c in s.project.clips if c.track_id == T["V1"]]
        check(len(A) == 1 and not bad, f"[{label}] Trim {edge} of a reversed clip: the frames that stay show the same source ({bad[:3]})")
        undo_back(before, f"[{label}] Trim {edge} (reverse)")

s.dirty = False
w.close()
pump()
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
