"""Project metadata queries shared by Find and dynamic Search Bins."""
import os

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout,
                             QLabel, QLineEdit, QVBoxLayout)

COLUMNS = ("All Metadata", "Name", "Media Type", "File Name", "File Path", "Bin", "Label",
           "Scene", "Shot", "Description", "Log Note", "Frame Rate", "Frame Size", "Duration", "Status")
OPS = ("Contains", "Does Not Contain", "Equals", "Does Not Equal", "Starts With", "Ends With")


def metadata(panel, entry):
    key, m, name, kind, duration, _, fields, folder = entry
    path = m.path if m.kind in ("video", "image", "audio") else ""
    return dict(zip(COLUMNS[1:], (
        name, kind, os.path.basename(path), path, folder, panel.s.project.item_labels.get(key, ""),
        fields["scene"], fields["shot"], fields["description"], fields["log_note"],
        f"{m.fps:g}" if m.fps else "", f"{m.width}x{m.height}", duration,
        "Offline" if panel.is_offline_key(key) else "Online")))


def matches(values, query):
    normalize = str if query.get("case") else lambda v: str(v).casefold()
    tests = []
    for column, op, text in query.get("rules", []):
        if not text:
            continue
        needle = normalize(text)
        hay = values.values() if column == COLUMNS[0] else [values.get(column, "")]
        check = {"Equals": str.__eq__, "Does Not Equal": str.__eq__, "Starts With": str.startswith,
                 "Ends With": str.endswith}.get(op, str.__contains__)
        hit = any(check(normalize(v), needle) for v in hay)
        tests.append(not hit if op.startswith("Does Not") else hit)
    return bool(tests) and (any(tests) if query.get("any") else all(tests))


class FindDialog(QDialog):
    def __init__(self, parent, query, saved=False):
        super().__init__(parent)
        self.setWindowTitle(("Edit Search Bin" if query.get("id") else "Create Search Bin") if saved else "Find")
        self.setMinimumWidth(555)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        grid = QGridLayout()
        outer.addLayout(grid)
        self.name = QLineEdit(query.get("name", ""))
        if saved:
            self.name.setPlaceholderText("Automatic name")
            grid.addWidget(QLabel("Bin Name:"), 0, 0)
            grid.addWidget(self.name, 0, 1, 1, 2)
        self.scope = QComboBox()
        self.scope.addItem("Entire Project", "")
        for b in parent.s.project.bins:
            self.scope.addItem(b.replace("/", " › "), b)
        self.scope.setCurrentIndex(max(0, self.scope.findData(query.get("scope", ""))))
        grid.addWidget(QLabel("Look In:"), 1, 0)
        grid.addWidget(self.scope, 1, 1, 1, 2)
        for j, text in enumerate(("Column", "Operator", "Find What")):
            grid.addWidget(QLabel(text), 2, j)
        self.rows = []
        rules = query.get("rules", [])
        for i in range(2):
            col, op, value = rules[i] if i < len(rules) else (COLUMNS[0], OPS[0], "")
            fields = QComboBox(), QComboBox(), QLineEdit(value)
            self.rows.append(fields)
            for j, widget in enumerate(fields):
                if j < 2:
                    widget.addItems((COLUMNS, OPS)[j])
                    widget.setCurrentText((col, op)[j])
                grid.addWidget(widget, 3 + i, j)
        grid.setColumnStretch(2, 1)
        self.join = QComboBox()
        self.join.addItems(["And", "Or"] if saved else ["All", "Any"])
        self.join.setCurrentIndex(int(query.get("any", False)))
        grid.addWidget(QLabel("Match:"), 5, 0)
        grid.addWidget(self.join, 5, 1)
        self.case = QCheckBox("Case Sensitive")
        self.case.setChecked(query.get("case", False))
        grid.addWidget(self.case, 5, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("OK" if saved else "Find")
        self.ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        for _, _, line in self.rows:
            line.textChanged.connect(self.validate)
        self.validate()
        self.rows[0][2].setFocus()
        self.rows[0][2].selectAll()

    def validate(self):
        self.ok.setEnabled(any(line.text().strip() for _, _, line in self.rows))

    def values(self):
        rules = [[c.currentText(), o.currentText(), t.text().strip()] for c, o, t in self.rows if t.text().strip()]
        return dict(name=self.name.text().strip() or " ".join([rules[0][0] + ":", rules[0][2]]),
                    scope=self.scope.currentData(), rules=rules, any=bool(self.join.currentIndex()),
                    case=self.case.isChecked())
