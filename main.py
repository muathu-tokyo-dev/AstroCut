"""AstroCut — trình dựng video kiểu Premiere Pro (Python + PyQt6 + FFmpeg).

Chạy:  python main.py
"""
import os
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from editor.app import AppController
from editor.theme import apply_theme


ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")


def main():
    if os.name == "nt":
        # để Windows hiện icon của AstroCut trên taskbar thay vì icon Python
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Huylord.AstroCut")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("AstroCut")
    app.setWindowIcon(QIcon(ICON))
    apply_theme(app)
    if sys.argv[1:2] == ["--benchmark-preview"]:
        from editor.preview_benchmark import run
        sys.exit(run(sys.argv[2:]))
    if sys.argv[1:2] == ["--benchmark-export"]:
        from editor.export_benchmark import run
        sys.exit(run(sys.argv[2:]))
    ctl = AppController()
    ctl.start(sys.argv)   # Home screen, or straight to the editor when a .hcproj is passed
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
