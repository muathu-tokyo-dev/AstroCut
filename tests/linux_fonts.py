"""Run Qt in the extracted app with system font discovery disabled."""
import os
import sys
from pathlib import Path

bundle = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(bundle))
config = Path(os.environ["TMPDIR"]) / "isolated-fonts.conf"
config.write_text("<fontconfig><cachedir>" + str(config.parent) + "</cachedir></fontconfig>")
os.environ["FONTCONFIG_FILE"] = str(config)
os.environ.pop("QT_QPA_FONTDIR", None)

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont, QFontInfo, QTextLayout
from editor.theme import apply_theme
from editor.app import AppController

app = QApplication([])
apply_theme(app)
ctl = AppController()
ctl.start(["AstroCut"])
app.processEvents()
assert ctl.home.isVisible()
assert not ctl.home.grab().isNull()
for font in (app.font(), ctl.home.font(), QFont("Consolas"), QFont("Segoe UI")):
    for line in ("AstroCut — Tệp dự án Đường dẫn ổ đĩa tiếng Việt Ỹ ự", "00:01:29 → • ✓ …", "日本語 中文 한글"):
        layout = QTextLayout(line, font)
        layout.beginLayout()
        layout.createLine().setLineWidth(2000)
        layout.endLayout()
        runs = layout.glyphRuns()
        assert runs and all(run.glyphIndexes() and 0 not in run.glyphIndexes() for run in runs), (line, font.family())
    print("Font OK", font.family(), QFontInfo(font).family(), app.platformName(), flush=True)
ctl.home.close()
