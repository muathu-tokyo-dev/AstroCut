"""Text panel > Transcript: Text-Based Editing.

Select words to set In / Out on the sequence, click a word to jump there, press Delete (or Extract) to cut
those words out of the video, Lift to leave a gap. The current word follows the playhead.
"""
from __future__ import annotations

import bisect

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QToolButton, QVBoxLayout,
                             QWidget)

from .. import theme
from .. import transcript as tx
from ..session import Session
from ..timeline import fmt_tc

PLACEHOLDER = ("No transcript yet.\n\nClick “Transcribe Sequence” to turn the speech in the timeline into text "
               "(Whisper, runs on this computer), or “From Captions” to use the captions you already have.\n\n"
               "Then select words to set In / Out, click a word to jump to it, and press Delete to cut it "
               "out of the video.")


class _View(QTextEdit):
    clicked = pyqtSignal(int)          # character position of a plain click
    deleteRequested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                     Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            e.accept()                     # not the timeline's Delete (that would delete clips)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.deleteRequested.emit()
            return
        super().keyPressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and not self.textCursor().hasSelection():
            self.clicked.emit(self.cursorForPosition(e.position().toPoint()).position())


class TranscriptPanel(QWidget):
    transcribe = pyqtSignal()

    def __init__(self, session: Session, controller=None):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.spans: list = []            # (char start, char end, t start, t end) per word, in order
        self._starts: list = []
        self._sig = None
        self._matches: list = []
        self._match_i = -1
        self._sel_range = None
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(5)
        top = QHBoxLayout()
        self.btn_tx = QPushButton("Transcribe Sequence")
        self.btn_tx.setToolTip("Speech to Text for the whole sequence (with word timing)")
        self.btn_tx.clicked.connect(self.transcribe.emit)
        self.btn_caps = QPushButton("From Captions")
        self.btn_caps.setToolTip("Build the transcript from the caption track (word timing is estimated)")
        self.btn_caps.clicked.connect(self.from_captions)
        top.addWidget(self.btn_tx)
        top.addWidget(self.btn_caps)
        top.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search transcript…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(180)
        self.search.textChanged.connect(self.find)
        self.search.returnPressed.connect(lambda: self.next_match(1))
        top.addWidget(self.search)
        self.prev_b = QToolButton()
        self.prev_b.setIcon(theme.icon("up", 12, "#b8b8b8"))
        self.prev_b.setToolTip("Previous result")
        self.prev_b.clicked.connect(lambda: self.next_match(-1))
        self.next_b = QToolButton()
        self.next_b.setIcon(theme.icon("down", 12, "#b8b8b8"))
        self.next_b.setToolTip("Next result")
        self.next_b.clicked.connect(lambda: self.next_match(1))
        self.count = QLabel("")
        self.count.setObjectName("Dim")
        for wdg in (self.prev_b, self.next_b, self.count):
            top.addWidget(wdg)
        v.addLayout(top)
        self.view = _View()
        f = QFont(theme.UI_FONT)
        f.setPixelSize(14)
        self.view.setFont(f)
        self.view.selectionChanged.connect(self._on_selection)
        self.view.clicked.connect(self._on_click)
        self.view.deleteRequested.connect(lambda: self.cut(True))
        self.warning = QLabel("Timeline changed or source unknown. Review the transcript before editing.")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color:#f5c36b")
        v.addWidget(self.warning)
        actions = QHBoxLayout()
        self.review = QPushButton("Review Changes")
        self.review.clicked.connect(self.review_changes)
        self.keep = QPushButton("Keep Current")
        self.keep.clicked.connect(self.keep_current)
        edit = QPushButton("Edit Word")
        edit.clicked.connect(self.edit_word)
        for button in (self.review, self.keep, edit):
            actions.addWidget(button)
        actions.addStretch()
        v.addLayout(actions)
        v.addWidget(self.view, 1)
        bot = QHBoxLayout()
        self.info = QLabel("")
        self.info.setObjectName("Dim")
        bot.addWidget(self.info, 1)
        self.lift_b = QPushButton("Lift")
        self.lift_b.setToolTip("Remove the selected words' video and audio, leaving a gap")
        self.lift_b.clicked.connect(lambda: self.cut(False))
        self.extract_b = QPushButton("Extract  (Delete)")
        self.extract_b.setToolTip("Remove the selected words' video and audio and close the gap (ripple)")
        self.extract_b.clicked.connect(lambda: self.cut(True))
        bot.addWidget(self.lift_b)
        bot.addWidget(self.extract_b)
        v.addLayout(bot)
        session.projectReset.connect(lambda: self.reload(force=True))
        session.changed.connect(self.reload)
        session.playheadChanged.connect(self._follow)
        self.reload(force=True)

    # ------------------------------------------------ document
    def _signature(self):
        tr = self.s.project.transcript
        return (id(self.s.project), len(tr), tuple((g["s"], g["e"], tuple(w[2] for w in g["words"])) for g in tr))

    def reload(self, force=False):
        stale = self.s.project.transcript_stale()
        for widget in (self.warning,self.review,self.keep):
            widget.setVisible(stale)
        self.btn_caps.setText("Rebuild from Captions" if self.s.project.transcript else "From Captions")
        if stale:
            a,b,reason = self.s.project.transcript_source.get("review",[0,self.s.project.duration(),"Timeline changed"])
            self.warning.setText(f"{reason} • {fmt_tc(a,self.s.project.fps)} – {fmt_tc(b,self.s.project.fps)}")
        sig = self._signature()
        if sig == self._sig and not force:
            return
        self._sig = sig
        tr = self.s.project.transcript
        self.view.blockSignals(True)
        self.view.clear()
        self.spans = []
        cur = QTextCursor(self.view.document())
        head = QTextCharFormat()
        head.setForeground(QColor(theme.TEXT_DIM))
        f = QFont(theme.UI_FONT)
        f.setPixelSize(11)
        f.setBold(True)
        head.setFont(f)
        body = QTextCharFormat()
        body.setForeground(QColor("#dedede"))
        bf = QFont(theme.UI_FONT)
        bf.setPixelSize(14)
        body.setFont(bf)
        if not tr:
            dim = QTextCharFormat()
            dim.setForeground(QColor(theme.TEXT_DIM))
            cur.insertText(PLACEHOLDER, dim)
        for i, g in enumerate(tr):
            if i:
                cur.insertText("\n\n", body)
            cur.insertText(fmt_tc(g["s"], self.s.project.fps) + (" • Estimated" if g.get("estimated") else "") + "\n", head)
            for j, (s, e, w) in enumerate(g["words"]):
                if j:
                    cur.insertText(" ", body)
                p0 = cur.position()
                cur.insertText(w, body)
                self.spans.append((p0, cur.position(), s, e))
        self._starts = [sp[0] for sp in self.spans]
        self.view.blockSignals(False)
        has = bool(tr)
        for b in (self.lift_b, self.extract_b, self.search, self.prev_b, self.next_b):
            b.setEnabled(has)
        self._sel_range = None
        self.info.setText(f"{len(self.spans)} words" if has else "")
        self.find(self.search.text())

    def words_in(self, a: int, b: int) -> list:
        """Indices of words whose characters overlap [a, b)."""
        return [k for k, (p0, p1, _, _) in enumerate(self.spans) if p1 > a and p0 < b]

    def time_range(self, a: int, b: int):
        ks = self.words_in(a, b)
        if not ks:
            return None
        return self.spans[ks[0]][2], self.spans[ks[-1]][3]

    def select_chars(self, a: int, b: int):
        c = self.view.textCursor()
        c.setPosition(a)
        c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        self.view.setTextCursor(c)

    def select_words(self, k0: int, k1: int):
        """Select words k0..k1 (inclusive) — as if dragged over them."""
        self.select_chars(self.spans[k0][0], self.spans[k1][1])

    # ------------------------------------------------ selection -> In / Out, click -> seek
    def _on_selection(self):
        c = self.view.textCursor()
        if not c.hasSelection():
            return
        rng = self.time_range(c.selectionStart(), c.selectionEnd())
        self._sel_range = rng
        if rng is None:
            return
        a, b = rng
        pr = self.s.project
        pr.in_point, pr.out_point = round(a, 4), round(b, 4)
        n = len(self.words_in(c.selectionStart(), c.selectionEnd()))
        self.info.setText(f"{n} word{'s' if n != 1 else ''} • In {fmt_tc(a, pr.fps)}  Out {fmt_tc(b, pr.fps)}"
                          f"  ({b - a:.2f} s)")
        self.s.changed.emit()

    def _on_click(self, pos: int):
        k = bisect.bisect_right(self._starts, pos) - 1
        if 0 <= k < len(self.spans) and pos <= self.spans[k][1]:
            self._sel_range = None
            if self.ctl is not None and hasattr(self.ctl, "seek"):
                self.ctl.seek(self.spans[k][2])
            else:
                self.s.set_playhead(self.spans[k][2])

    def cut(self, ripple: bool = True) -> bool:
        c = self.view.textCursor()
        rng = self.time_range(c.selectionStart(), c.selectionEnd()) if c.hasSelection() else None
        if rng is None:
            self.s.message.emit("Select the words to remove first.", 3000)
            return False
        ok = self.s.text_cut(rng[0], rng[1], ripple)
        if ok:
            self.reload(force=True)
            self.s.message.emit(("Extracted" if ripple else "Lifted") + f" {rng[1] - rng[0]:.2f} s", 3000)
        return ok

    # ------------------------------------------------ transcript sources
    def review_changes(self):
        a,b,_ = self.s.project.transcript_source.get("review",[0,self.s.project.duration(),""])
        self.s.set_playhead(a)
        hits = [i for i,(_,_,s,e) in enumerate(self.spans) if s<b and e>a]
        if hits:
            self.select_words(hits[0],hits[-1])

    def keep_current(self):
        pr = self.s.project
        pr.mark_transcribed(pr.transcript_source.get("captions",False))
        self.s.commit(audio=False)

    def edit_word(self):
        from PyQt6.QtWidgets import QInputDialog
        pos = self.view.textCursor().selectionStart()
        k = bisect.bisect_right(self._starts,pos)-1
        if k<0 or pos>self.spans[k][1]:
            self.s.message.emit("Select a word in the transcript.",3000)
            return
        tr = self.s.project.transcript
        i,j,_,_,word = tx.flat(tr)[k]
        value,ok = QInputDialog.getText(self,"Edit Word","Transcript only",text=word)
        if ok and value.strip():
            tr[i]["words"][j][2] = value.strip()
            self.s.commit(audio=False)

    def from_captions(self):
        ids = {t.id for t in self.s.project.tracks_of("caption")}
        caps = [c for c in self.s.project.clips if c.track_id in ids]
        if not caps:
            self.s.message.emit("There are no captions to build a transcript from.", 4000)
            return
        self.set_transcript(tx.from_captions(caps), captions=True)

    def set_transcript(self, segs: list, captions=False):
        self.s.project.mark_transcribed(captions)
        self.s.project.transcript = segs
        self.s.commit()
        self.reload(force=True)

    # ------------------------------------------------ playhead highlight + search
    def _follow(self, t: float):
        if not self.spans:
            return
        k = bisect.bisect_right([sp[2] for sp in self.spans], t) - 1
        cur = None
        if 0 <= k < len(self.spans) and t < self.spans[k][3] + 1e-6:
            cur = k
        if cur == getattr(self, "_cur_word", None):
            return
        self._cur_word = cur
        self._paint_extra()
        if cur is not None and getattr(self.ctl, "playing", False) and not self.view.hasFocus():
            c = QTextCursor(self.view.document())
            c.setPosition(self.spans[cur][0])
            r = self.view.cursorRect(c)
            if not self.view.viewport().rect().contains(r):
                self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().value() + r.top() - 40)

    def _paint_extra(self):
        sels = []
        for a, b in self._matches:
            s_ = QTextEdit.ExtraSelection()
            s_.format.setBackground(QColor(120, 100, 20))
            c = QTextCursor(self.view.document())
            c.setPosition(a)
            c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
            s_.cursor = c
            sels.append(s_)
        k = getattr(self, "_cur_word", None)
        if k is not None and k < len(self.spans):
            s_ = QTextEdit.ExtraSelection()
            s_.format.setForeground(QColor(theme.ACCENT_2))
            s_.format.setFontUnderline(True)
            c = QTextCursor(self.view.document())
            c.setPosition(self.spans[k][0])
            c.setPosition(self.spans[k][1], QTextCursor.MoveMode.KeepAnchor)
            s_.cursor = c
            sels.append(s_)
        self.view.setExtraSelections(sels)

    def current_word(self):
        return getattr(self, "_cur_word", None)

    def find(self, text: str):
        self._matches = []
        q = (text or "").strip().lower()
        if q and self.spans:
            doc = self.view.toPlainText().lower()
            i = doc.find(q)
            while i >= 0:
                if self.words_in(i, i + len(q)):
                    self._matches.append((i, i + len(q)))
                i = doc.find(q, i + 1)
        self._match_i = -1
        self.count.setText(f"{len(self._matches)} found" if q else "")
        self._paint_extra()

    def next_match(self, step: int):
        if not self._matches:
            return
        self._match_i = (self._match_i + step) % len(self._matches)
        a, b = self._matches[self._match_i]
        ks = self.words_in(a, b)
        self.select_words(ks[0], ks[-1])
        self.view.ensureCursorVisible()
        self.count.setText(f"{self._match_i + 1} of {len(self._matches)}")
