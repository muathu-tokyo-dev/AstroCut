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



from editor.shortcuts import ShortcutsDialog, Registry
from PyQt6.QtWidgets import QLineEdit, QDialog, QSpinBox, QTextEdit
reg=w.shortcut_reg
d=ShortcutsDialog(reg,w)
d.quiet=True
undo,copy="Edit/Undo","Edit/Copy"
d.scope.setCurrentText("Timeline")
assert d.assign(undo,0,"C") is None
assert "shadows" in d.describe(undo)
assert d.assign(copy,1,"C")
assert d.assign(undo,1,"F10") is None
d.scope.setCurrentText("Project")
assert d.assign(copy,0,"C") is None
d.reset_defaults()
assert not d.map[copy][0] and d.maps["Timeline"][undo][0]=="C"
d.undo()
assert d.map[copy][0]=="C"
d.accept()
other=Registry()
other.items=reg.items.copy()
other.load()
assert other.panels==reg.panels
assert reg.panels["Timeline"][undo][1]=="F10"
hits=[]
for cid in (undo,copy):
    action=reg.items[cid][0]
    action.setEnabled(True)
    action.triggered.connect(lambda checked=False,cid=cid:hits.append(cid))

def focus(panel,widget):
    w.show_panel(panel)
    widget.window().activateWindow()
    widget.setFocus()
    pump()
    assert QApplication.focusWidget() is widget

for panel,widget,cid in (("Timeline",w.timeline,undo),("Project",w.project_panel,copy)):
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    focus(panel.lower(),widget)
    assert w.panel_keys.scope(widget)==panel
    reg.items[cid][0].setEnabled(True)
    QTest.keyClick(widget,Qt.Key.Key_C)
    assert hits and hits[-1]==cid,hits
w.docks["project"].setFloating(True)
focus("project",w.project_panel)
reg.items[copy][0].setEnabled(True)
QTest.keyClick(w.project_panel,Qt.Key.Key_C)
assert hits==[undo,copy,copy],hits
for klass in (QLineEdit,QTextEdit,QSpinBox):
    widget=klass(w.project_panel)
    widget.show()
    widget.setFocus()
    pump()
    if klass==QLineEdit:
        widget.setText("Đổi tên ")
    before=s.tool
    QTest.keyClick(widget,Qt.Key.Key_C)
    assert s.tool==before, (klass,before,s.tool)
    if klass==QLineEdit:
        assert widget.text().endswith("c")
    widget.hide()
modal=QDialog(w)
modal.setModal(True)
modal.show()
pump()
assert not w.panel_keys.scope(w.project_panel)
modal.reject()
assert hits==[undo,copy,copy],hits
w.docks["project"].setFloating(False)

from editor.model import History
large=Project()
track=large.tracks_of("video")[0].id
large.clips=[Clip("color",track,i,1.,keyframes={"opacity":[[0,.5]]}) for i in range(260)]
history=History()
history.reset(large)
large.clips[0].duration=.8
assert history.push(large)
large.clips[-1].keyframes["opacity"][0][1]=.75
assert history.push(large)
previous=history.undo()
assert previous.clips[-1].keyframes["opacity"][0][1]==.5
assert history.redo().clips[-1].keyframes["opacity"][0][1]==.75
s.dirty=False
w.close()
print("FAILS: 0")
