"""Keyboard shortcut reference, shown from the editor and the Home screen."""
from PyQt6.QtWidgets import QMessageBox

TEXT = """
Playback: Space • J / K / L (reverse / stop / forward, press repeatedly to go faster)
Frames: ← / → (Shift: 5 frames) • ↑ / ↓ previous / next edit point • Home / End
Marking: I / O mark in / out • Shift+I / Shift+O go to in / out • Ctrl+Shift+X clear • M marker
Tools: V selection • A track select forward • B ripple edit • N rolling edit • R rate stretch • C razor • Y slip • U slide • P pen • H hand • Z zoom • T type
Editing: Ctrl+K add edit • Ctrl+Shift+K add edit to all tracks • Q / W ripple trim previous / next
Delete: Delete • Shift+Delete ripple delete
Source: , insert • . overwrite (to patched tracks) • Program: ; lift • ' extract (In–Out on targeted tracks)
Edit: Ctrl+Z / Ctrl+Shift+Z • Ctrl+C / Ctrl+V • Ctrl+Alt+V paste attributes • Ctrl+L link
Clip: Ctrl+R speed / duration • Ctrl+D video transition • Ctrl+Shift+D audio transition • Ctrl+U make subclip • Ctrl+G / Ctrl+Shift+G group / ungroup
Graphics: Ctrl+T new text layer
Timeline: = / - zoom in / out • \\ zoom to sequence • S toggle snapping • Alt+wheel zoom
Interface: ` maximize panel • Alt+Shift+1…7 switch workspace
File: Ctrl+I import • Ctrl+S save • Ctrl+M export media • Ctrl+Shift+E export frame""".strip()


def show(parent):
    QMessageBox.information(parent, "Keyboard Shortcuts", TEXT)
