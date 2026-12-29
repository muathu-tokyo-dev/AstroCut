"""Exercise the extracted Linux app without recording or changing user preferences."""
import os
import sys
from pathlib import Path

bundle, scratch = map(Path, sys.argv[1:])
sys.path.insert(0, str(bundle))

import cv2
from PyQt6.QtWidgets import QApplication
from editor.app import AppController
from editor.theme import apply_theme
from editor.vo_cleanup_dialog import CleanupDialog
from editor import vo_cleanup
from faster_whisper.vad import get_speech_timestamps
from faster_whisper.audio import decode_audio
from faster_whisper import WhisperModel
import ctranslate2

assert "int8" in ctranslate2.get_supported_compute_types("cpu")
assert Path(sys.executable).resolve().is_relative_to(bundle)
assert Path(cv2.__file__).resolve().is_relative_to(bundle)
voice = decode_audio(str(scratch / "voice.wav"))
assert get_speech_timestamps(voice)
if os.environ["QT_QPA_PLATFORM"] == "offscreen":
    vad, words, verify = vo_cleanup.recognize(voice, "vi", "tiny", print, lambda: None)
    assert vad and words
    print("Vietnamese transcription smoke test", len(words), "words")
app = QApplication(sys.argv)
apply_theme(app)
ctl = AppController()
ctl.start(["AstroCut"])
app.processEvents()
assert ctl.home.isVisible()
assert ctl.open_project(str(scratch / "out" / "VO.hcproj"))
app.processEvents()
win = ctl.win
assert win.isVisible()
track = next(t for t in win.s.project.tracks if t.name == "VO Cleaned")
dialog = CleanupDialog(win.timeline, win.s, track.id, scratch)
dialog.show()
app.processEvents()
assert dialog.isVisible() and dialog.language.currentData() == "vi"
dialog.reject()
win.s.dirty = False
win.close()
print("Home, editor, project reopen, VO dialog, voice detection OK", app.platformName())
