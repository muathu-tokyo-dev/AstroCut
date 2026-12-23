"""P-24. Frame labels, sequence time, monitor navigation and embedded timecode."""
import os
import sys
from pathlib import Path

app_dir, scratch = sys.argv[1:3]
out = Path(scratch) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"p24-{os.getpid()}.ini"))
sys.path.insert(0, app_dir)
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from editor.timecode import FrameClock, formats, source_clock, DF, NDF, FEET, FRAMES
from editor.theme import apply_theme
from editor.mainwindow import MainWindow
from editor.model import Project, Clip
from editor.panels.new_sequence import NewSequenceDialog, StartTimeDialog
from editor.panels.export import ExportJob
from editor import ffmpeg_utils as fu

app = QApplication(sys.argv)
apply_theme(app)
for rate, scale in ((29.97, 1), (59.94, 2)):
    clock = FrameClock(rate, DF)
    assert clock.fps == scale * 30000 / 1001
    for frame, label in [(1800 * scale - 1, f"00:00:59;{30*scale-1}"),
                         (1800 * scale, f"00:01:00;0{2*scale}"),
                         (17982 * scale, "00:10:00;00"), (107892 * scale, "01:00:00;00")]:
        assert clock.label(frame) == label
        assert clock.parse_label(label) == frame
    for frame in range(0, 107893 * scale, 29):
        assert clock.parse_label(clock.label(frame)) == frame
    assert FrameClock(rate, NDF).label(1800 * scale) == "00:01:00:00"
    dlg = StartTimeDialog(clock)
    dlg.entry.setText("00:01:00;01")
    dlg.accept()
    assert not dlg.result()
    dlg.entry.setText("01.00.00.00")
    dlg.accept()
    assert dlg.result() and dlg.frame == 107892 * scale
assert DF not in formats(23.976) and DF not in formats(30)
assert FrameClock(23.976).show(3603.6) == "01:00:00:00"
for mode in (*FEET, FRAMES):
    clock = FrameClock(24, mode, 123)
    assert clock.seek(clock.show(10)) == 10
print("OK fractional frames, SMPTE minute boundaries, film and frame counters")

w = MainWindow()
w.resize(1600, 930)
w.show()
app.processEvents()
s = w.s
p = s.project
p.width, p.height = 320, 180
p.clips.append(Clip("color", p.tracks_of("video")[-1].id, 0., 90., fill="#286291"))
s.commit()
def configure(d):
    d.set_rate(29.97)
    assert d.display.currentData() == DF
    d.accept()
w._seq_dialog_hook = configure
w.sequence_settings()
QTimer.singleShot(0, lambda: set_start(app.activeModalWidget()))
def set_start(dialog):
    dialog.entry.setText("01000000")
    dialog.accept()
menu = w.panel_menu(w.docks["timeline"])
next(a for a in menu.actions() if a.text() == "Start Time…").trigger()
assert s.project.clock.start == 107892
s.undo()
assert s.project.clock.start == 0
s.redo()
p = s.project
assert Project.from_dict(p.to_dict()).clock == p.clock
tc, pg = w.timeline_panel.tc, w.program.tc
assert tc.text() == pg.text() == "01:00:00;00"
def enter(label, text):
    QTest.mouseClick(label, Qt.MouseButton.LeftButton)
    label.field.setText(text)
    QTest.keyClick(label.field, Qt.Key.Key_Return)
enter(tc, "01010002")
assert abs(s.playhead - 60.06) < 1e-8, s.playhead
enter(pg, "-1")
assert pg.text() == tc.text() == "01:00:59;29", pg.text()
w.step(1)
assert pg.text() == tc.text() == "01:01:00;02"
assert w.program.dur.text() == p.clock.show(90, duration=True)
t = s.playhead
QTest.mouseClick(pg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
assert tc.text() == pg.text() and ":" in pg.text() and ";" not in pg.text()
assert p.clock.mode == NDF and s.playhead == t and p.clips[0].duration == 90
tc.formatChanged.emit(DF)
assert pg.text() == "01:01:00;02"
app.processEvents()
assert dict(w.properties_rows("seq:" + p.seq_id)[1])["Start Time"] == "01:00:00;00"
d = NewSequenceDialog(w, "Sequence 01", 1920, 1080, p.rate,
                      dict(p.settings, preview_w=1920, preview_h=1080), settings_only=True)
d.show()
app.processEvents()
assert d.start_btn.text() == "01:00:00;00"
d.grab().save(str(out / "settings24.png"))
d.set_rate(25)
assert d.display.findData(DF) == -1 and d.start_btn.text() == "01:00:00:00"
d.reject()
assert p.clock.mode == DF
print("OK settings, cancel, undo/redo, round trip, absolute and relative entry, Ctrl-click")

path = str(out / "tc24.mp4")
st = dict(out=path, format="mp4_h264", size=(320, 180), crf=20, preset="veryfast", hw="",
          range=(t, t + 10 / p.clock.fps), audio=False)
job = ExportJob(p.to_dict(), st)
result = []
job.done.connect(lambda ok, msg: result.append((ok, msg)))
job.run()
assert result and result[0][0], result
media = fu.probe(path)
assert media.timecode == pg.text(), (media.timecode, pg.text())
assert source_clock(media).frame(media.duration) == 10
w.source.load(media)
assert w.source.tc.text() == pg.text()
w.source.step(1)
assert w.source.tc.text() == "01:01:00;03"
w.source.tc.formatChanged.emit(FRAMES)
assert w.source.tc.text() == str(107892 + 1801) and pg.text() == "01:01:00;02"
w.source.tc.formatChanged.emit(DF)
app.processEvents()
w.grab().save(str(out / "monitors24.png"))
s.dirty = False
w.close()
print("OK export range, exact frame count and source timecode")

# MP4 XMP is a Source Monitor fallback, not a new timeline or export origin.
from editor.mp4_xmp import mp4_start_timecode

def box(kind, payload):
    return (len(payload) + 8).to_bytes(4, "big") + kind + payload

def packet(fmt, label):
    data = (f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
            f'xmlns:dm="http://ns.adobe.com/xmp/1.0/DynamicMedia/"><rdf:Description>'
            f'<dm:startTimecode rdf:parseType="Resource"><dm:timeFormat>{fmt}</dm:timeFormat>'
            f'<dm:timeValue>{label}</dm:timeValue></dm:startTimecode></rdf:Description></rdf:RDF>')
    return box(b"uuid", bytes.fromhex("be7acfcb97a942e89c71999491e3afac") + data.encode())

xmp = out / "xmp.mp4"
def read(data, fps=23.976):
    xmp.write_bytes(data)
    return mp4_start_timecode(xmp, fps)

tc = "16:20:22:08"
one = packet("23976Timecode", tc)
zero = packet("23976Timecode", "00:00:00:00")
assert read(one + one) == tc and read(zero) == "00:00:00:00"
assert not read(one + zero) and not read(one, 24)
assert not read(one[:-1]) and not read(box(b"mdat", one))
assert not read(packet("23976Timecode", "16:20:22:24"))
assert not read(packet("2997DropTimecode", "00:01:00;01"), 29.97)
assert read(packet("2997DropTimecode", "00:01:00;02"), 29.97) == "00:01:00;02"
assert read(packet("5994DropTimecode", "00:01:00;04"), 59.94) == "00:01:00;04"
assert read(packet("5994NonDropTimecode", "00:01:00:00"), 59.94) == "00:01:00:00"
assert not read(box(b"uuid", one[8:24] + b"<!DOCTYPE x>" + one[24:]))
assert not read(box(b"uuid", one[8:] + b" " * (256 * 1024)))
assert not read(box(b"free", b"") * 256 + one)
# Probe actual media with and without a native tag.
xmp.write_bytes(Path(path).read_bytes() + packet("2997DropTimecode", "02:00:00;00"))
tagged = fu.probe(str(xmp))
assert tagged.timecode == media.timecode and "xmp_start_timecode" not in tagged.video_format
xmp.write_bytes((Path(scratch) / "sample.mp4").read_bytes() + packet("30Timecode", tc))
plain = fu.probe(str(xmp))
assert not plain.timecode and source_clock(plain).start == 0
assert source_clock(plain, use_xmp=True).show(5 / 30) == "16:20:22:13"
from editor.session import Session
links = Session()
links.project.media[plain.path] = plain
for new, expected in ((path, media.timecode), (str(xmp), tc)):
    assert links.relink(next(iter(links.project.media)), new)
    current = next(iter(links.project.media.values()))
    assert source_clock(current, use_xmp=True).show(0) == expected
print("OK bounded MP4 XMP, tag priority, relink, conflicts, invalid labels and DF")
print("FAILS: 0")
