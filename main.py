"""AstroCut — trình dựng video kiểu Premiere Pro (Python + PyQt6 + FFmpeg).

Chạy:  python main.py
"""
import os
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from editor.mainwindow import MainWindow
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
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".hcproj"):
        w.open_project(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
