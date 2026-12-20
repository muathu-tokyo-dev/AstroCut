"""Read-only caption inspection and explicit, reversible whitespace/timing repairs."""
from PyQt6.QtCore import QTextBoundaryFinder, Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..export_settings import caption_tracks
from ..model import MIN_CLIP


LIMITS = {"Minimum (s)": .8, "Maximum (s)": 7., "Gap (s)": .08,
          "Lines": 2, "Characters / line": 42, "Characters / s": 20.}


def clusters(text):
    finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Grapheme, text)
    count = 0
    while finder.toNextBoundary() >= 0:
        count += 1
    return count


def inspect(pr, ids, span, limits=None):
    low, high = span
    limits = LIMITS | pr.caption_limits | (limits or {})
    issues, changes = [], {}
    for key in dict.fromkeys(ids):
        tr = pr.track(key)
        if not tr or tr.kind != "caption":
            raise ValueError("Choose an existing caption track.")
        cues = sorted((c for c in pr.clips if c.track_id == key and c.enabled and
                       min(high, c.end) - max(low, c.start) > 1e-6), key=lambda c: c.start)
        previous = None
        for i, c in enumerate(cues):
            a, b = max(low, c.start), min(high, c.end)
            dur = b - a
            text = c.text or ""
            lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            lengths = [clusters(line) for line in lines]
            rate = sum(lengths) / dur
            flags = []
            if previous:
                gap = a - previous.end
                if gap < -1e-6:
                    flags.append(("Overlap", f"{-gap:.3f} s"))
                elif gap < limits["Gap (s)"] - 1e-6:
                    flags.append(("Short gap", f"{gap:.3f} s"))
            if not text.strip():
                flags.append(("Empty", "No visible text"))
            if dur < limits["Minimum (s)"] - 1e-6:
                flags.append(("Too short", f"{dur:.3f} s"))
            if dur > limits["Maximum (s)"] + 1e-6:
                flags.append(("Too long", f"{dur:.3f} s"))
            if len(lines) > limits["Lines"]:
                flags.append(("Too many lines", str(len(lines))))
            if max(lengths) > limits["Characters / line"]:
                flags.append(("Long line", str(max(lengths))))
            if rate > limits["Characters / s"] + 1e-6:
                flags.append(("Reading speed", f"{rate:.1f} chars/s"))
            issues.extend((c.id, a, label, detail) for label, detail in flags)
            if previous is None or previous.end <= c.end:
                previous = c
            if tr.locked or c.start < low or c.end > high:
                continue
            clean = "\n".join(line.strip() for line in lines if line.strip())
            end = c.end
            if i + 1 < len(cues):
                proposed = cues[i + 1].start - limits["Gap (s)"]
                if proposed < end - 1e-6 and proposed - c.start >= max(MIN_CLIP, limits["Minimum (s)"]):
                    end = proposed
            if clean and (clean != text or end != c.end):
                changes[c.id] = (text, clean, c.end, end)
    return issues, changes


class CaptionCheck(QDialog):
    def __init__(self, session, parent=None, *, selection=None, span=None, jump=None):
        super().__init__(parent)
        self.setWindowTitle("Check Captions")
        self.resize(880, 510)
        self.s, self.pr, self.jump = session, session.project, jump
        self.seq = self.pr.seq_id
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.track, self.scope = QComboBox(), QComboBox()
        if selection is not None:
            self.track.addItem("Selected export tracks", selection)
        else:
            for key, label in caption_tracks(self.pr):
                self.track.addItem(label, [key])
            self.track.addItem("All caption tracks", [k for k, _ in caption_tracks(self.pr)])
        if span is not None:
            self.scope.addItem("Export range", span)
        else:
            self.scope.addItem("Entire Sequence", (0, self.pr.duration()))
            a = max(0, self.pr.in_point)
            b = self.pr.out_point if self.pr.out_point > a else self.pr.duration()
            if a < min(b, self.pr.duration()):
                self.scope.addItem("In to Out", (a, min(b, self.pr.duration())))
        for title, combo in (("Caption Track", self.track), ("Range", self.scope)):
            row.addWidget(QLabel(title))
            row.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self.scan)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.fields = {}
        for i, (label, default) in enumerate(LIMITS.items()):
            spin = QDoubleSpinBox()
            spin.setDecimals(0 if isinstance(default, int) else 3)
            spin.setRange(0 if label == "Gap (s)" else 1 if isinstance(default, int) else .001, 9999)
            spin.setValue(self.pr.caption_limits.get(label, default))
            spin.valueChanged.connect(self.scan)
            self.fields[label] = spin
            grid.addWidget(QLabel(label), i // 3, i % 3 * 2)
            grid.addWidget(spin, i // 3, i % 3 * 2 + 1)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(["Time", "Track", "Issue", "Measured", "Caption"])
        for i, width in enumerate((130, 140, 140, 130)):
            self.list.setColumnWidth(i, width)
        self.list.itemClicked.connect(self.goto)
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for title, fn in (("Save Project Limits", self.save), ("Review Fixes…", self.review), ("Close", self.reject)):
            button = QPushButton(title)
            button.clicked.connect(fn)
            buttons.addWidget(button)
            if fn == self.review:
                self.fix = button
        self.scan()

    def values(self):
        return {name: field.value() for name, field in self.fields.items()}

    def current(self):
        return self.s.project is self.pr and self.seq == self.pr.seq_id

    def scan(self):
        self.list.clear()
        self.fix.setEnabled(False)
        self.changes = {}
        values = self.values()
        if values["Minimum (s)"] > values["Maximum (s)"]:
            self.summary.setText("Minimum duration must not exceed maximum duration.")
            return
        ids = self.track.currentData()
        if not ids or not self.current():
            self.summary.setText("Choose a caption track in the current sequence.")
            return
        issues, self.changes = inspect(self.pr, ids, self.scope.currentData(), values)
        labels = dict(caption_tracks(self.pr))
        for key, t, issue, detail in issues:
            cue = self.pr.clip(key)
            item = QTreeWidgetItem([self.pr.clock.show(t), labels[cue.track_id], issue, detail,
                                    cue.text.replace("\n", " / ")])
            item.setData(0, Qt.ItemDataRole.UserRole, (key, t))
            self.list.addTopLevelItem(item)
        self.summary.setText(f"{len(issues)} issues  ·  {len(self.changes)} suggested fixes  ·  "
                             "Select an issue to go to the cue. Locked or clipped cues are read-only.")
        self.fix.setEnabled(bool(self.changes))

    def goto(self, item, column):
        key, t = item.data(0, Qt.ItemDataRole.UserRole)
        if self.current() and self.pr.clip(key):
            self.s.select([key], linked=False, grouped=False)
            self.s.set_playhead(t)
            if self.jump:
                self.jump(t)

    def save(self):
        values = self.values()
        if self.current() and values["Minimum (s)"] <= values["Maximum (s)"] and values != self.pr.caption_limits:
            self.pr.caption_limits = values
            self.s.commit(label="Caption Limits", audio=False)
            self.summary.setText("Project limits saved.")

    def review(self):
        self.scan()
        changes = self.changes
        if not changes:
            return
        diff = [f"{self.pr.clock.show(self.pr.clip(key).start)}   {old!r} → {new!r}   "
                f"End {b:.3f} → {end:.3f} s" for key, (old, new, b, end) in changes.items()]
        box = QMessageBox(QMessageBox.Icon.Question, "Review Caption Fixes",
                          "Trim whitespace and shorten eligible cues to restore gaps? Review details before applying.",
                          QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel, self)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText("\n".join(diff[:4]) + ("\n… See Details for all changes." if len(diff) > 4 else ""))
        box.setDetailedText("\n".join(diff))
        if box.exec() != QMessageBox.StandardButton.Apply:
            return
        self.scan()
        if not self.current() or changes != self.changes:
            return
        for key, (_, clean, _, end) in changes.items():
            c = self.pr.clip(key)
            c.text, c.duration = clean, end - c.start
        self.s.commit(label="Fix Captions", audio=False)
        self.scan()
