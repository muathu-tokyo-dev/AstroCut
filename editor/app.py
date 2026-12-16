"""Switches between the Home screen and the editor window."""
from __future__ import annotations

import os
import shutil

from PyQt6.QtWidgets import QMessageBox

from . import recent, shortcuts
from .home import StartScreen
from .model import Project


class AppController:
    def __init__(self):
        self.home: StartScreen | None = None
        self.win = None

    # windows ---------------------------------------------------------------
    def editor(self):
        if self.win is None:
            from .mainwindow import MainWindow   # heavy import: only when the editor is needed
            self.win = MainWindow()
            self.win.backToStart.connect(self.show_home)
        return self.win

    def _home(self) -> StartScreen:
        if self.home is None:
            self.home = StartScreen()
            self.home.openRequested.connect(self.open_project)
            self.home.createRequested.connect(self.create_project)
            self.home.quickStartRequested.connect(self.quick_start)
            self.home.shortcutsRequested.connect(lambda: shortcuts.show(self.home))
        return self.home

    def show_home(self):
        h = self._home()
        h.refresh()
        h.show()
        h.raise_()
        h.activateWindow()

    def _show_editor(self, workspace: str | None = None):
        w = self.editor()
        if workspace:
            w.set_workspace(workspace)
        w.show()
        w.raise_()
        w.activateWindow()
        if self.home is not None:
            self.home.hide()

    # startup -----------------------------------------------------------------
    def start(self, argv):
        path = next((a for a in argv[1:] if a.lower().endswith(".hcproj")), None)
        if path:
            if self.open_project(os.path.abspath(path), ""):
                return
        elif str(recent.settings().value("show_home", "true")).lower() == "false":
            self._show_editor()
            return
        self.show_home()

    # actions -----------------------------------------------------------------
    def open_project(self, path: str, load_from: str = "") -> bool:
        w = self.editor()
        if not w.open_project(path, load_from=load_from or None, confirm=False):
            return False
        self._show_editor()
        return True

    def quick_start(self, paths: list):
        w = self.editor()
        w.new_project()
        w.start_with_media(paths, place=True)
        self._show_editor("Editing")

    def create_project(self, d: dict):
        parent = self.home
        try:
            os.makedirs(d["folder"], exist_ok=True)
            media = list(d["media"])
            if d.get("copy") and media:
                media = self._copy_media(media, os.path.join(d["folder"], "Media"))
            pr = Project()
            pr.width, pr.height, pr.fps = d["width"], d["height"], d["fps"]
            pr.save(d["path"])
        except Exception as ex:
            QMessageBox.critical(parent, "New Project", f"Could not create the project:\n{ex}")
            return
        w = self.editor()
        if not w.open_project(d["path"], confirm=False):
            return
        if media:
            w.start_with_media(media, place=d.get("place", True))
            w.save_project()
        self._show_editor("Editing")

    @staticmethod
    def _copy_media(paths, dest) -> list:
        os.makedirs(dest, exist_ok=True)
        out = []
        for p in paths:
            base, ext = os.path.splitext(os.path.basename(p))
            target = os.path.join(dest, base + ext)
            i = 2
            while os.path.exists(target):
                target = os.path.join(dest, f"{base} ({i}){ext}")
                i += 1
            shutil.copy2(p, target)
            out.append(target)
        return out
