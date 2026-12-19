"""J / K / L like Premiere Pro: L and J shuttle (each press doubles the speed), K stops. With K held, a tap on L or
J steps one frame; L or J held with K plays slowly until one of the keys is let go. The window keeps the keys it
saw go down: when the app or the window loses the focus the key-ups never arrive, so the held keys are forgotten
and a slow play stops (a playback started by a tap keeps going, as in Premiere)."""
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication

HOLD_MS = 250        # longer than a tap: L or J still down with K -> slow play
SLOW = 0.25          # slow play speed (K+L / K+J)
KEYS = {Qt.Key.Key_J: "J", Qt.Key.Key_K: "K", Qt.Key.Key_L: "L"}


class JKL(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.down: set[str] = set()
        self.slow = None                 # the monitor playing slowly while keys are held
        self.pending = None              # (key, direction, monitor) of a step that may become a slow play
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(HOLD_MS)
        self.timer.timeout.connect(self._held)
        app = QApplication.instance()
        app.installEventFilter(self)
        app.applicationStateChanged.connect(self._state)

    def press(self, key: str):
        """The J, K or L command (its key went down, or the menu)."""
        win = self.win
        target = win._transport_target()
        if key == "K":
            self.down.add("K")
            self._stop_slow()
            target.stop()
            return
        d = -1 if key == "J" else 1
        if win.trim.active and target is win:
            win.shuttle_key(d)
            return
        self.down.add(key)
        if "K" in self.down:
            self._stop_slow()
            target.stop()
            target.step(d)
            self.pending = (key, d, target)
            self.timer.start()
        else:
            target.shuttle_key(d)

    def _held(self):
        if self.pending is None:
            return
        key, d, target = self.pending
        self.pending = None
        if key in self.down and "K" in self.down:
            target.slow_play(d * SLOW)
            self.slow = target

    def release(self, key: str):
        self.down.discard(key)
        if self.pending and self.pending[0] == key:
            self.pending = None
            self.timer.stop()
        if self.slow is not None and key in ("J", "K", "L"):
            self._stop_slow()

    def release_all(self):
        self.down.clear()
        self.pending = None
        self.timer.stop()
        self._stop_slow()

    def _stop_slow(self):
        if self.slow is not None:
            target, self.slow = self.slow, None
            target.stop()

    def _state(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.release_all()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.KeyRelease and not event.isAutoRepeat() and event.key() in KEYS:
            self.release(KEYS[event.key()])
        elif kind == QEvent.Type.WindowDeactivate and obj is self.win:
            self.release_all()
            self.win.audition.stop()
        return False
