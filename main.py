"""AstroCut — trình dựng video kiểu Premiere Pro (Python + PyQt6 + FFmpeg).

Chạy:  python main.py
"""
import sys

from PyQt6.QtWidgets import QApplication

from editor.mainwindow import MainWindow
from editor.theme import apply_theme


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("AstroCut")
    apply_theme(app)
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".hcproj"):
        w.open_project(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
