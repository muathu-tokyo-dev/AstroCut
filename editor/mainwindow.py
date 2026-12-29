"""Cửa sổ chính AstroCut — bố cục panel và workspace kiểu Premiere Pro."""
from __future__ import annotations

import math
import os
import re
import threading
import time
import wave

import numpy as np
from PyQt6.QtCore import QElapsedTimer, QEvent, QPointF, QSettings, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QCursor, QDesktopServices, QKeySequence, QPixmap
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QDockWidget, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                             QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QSizePolicy, QTabWidget, QToolBar,
                             QToolButton, QWidget)

from . import ffmpeg_utils as fu
from . import recent, shortcuts, tempfiles, theme
from .panel_chrome import PanelChrome
from .color import PRESETS
from .effects import EFFECT_DEFS, new_effect
from .model import (DEFAULT_STILL, MASK_DEFAULT, MIN_CLIP, TIMED_KINDS, TRANSITIONS, Clip, Project, Track, make_srt,
                    decode_srt, new_id, parse_srt)
from .panels.audio_panels import AudioMeter, AudioMixer, EssentialSound
from .panels.color_fx import EffectsPanel, LumetriPanel, ScopesPanel
from .panels.effect_controls import EffectControls
from .panels.export import EncodingDialog, ExportDialog, ExportJob, ExportQueue
from .panels.monitors import ProgramMonitor, SourceMonitor
from .panels.monitor_controls import range_duration
from .panels.project_panel import Assets, ProjectPanel
from .panels.text_panels import CaptionsPanel, EssentialGraphics
from .panels.transcript_panel import TranscriptPanel
from .panels.info_panels import HistoryPanel, InfoPanel, MarkersPanel
from . import transcript as tx
from . import livemix
from .livemix import LiveMix
from .render import Renderer, scope_pixels
from .monitor_seek import LatestSeek
from .audio_sync import AudioSync
from .session import Session
from .preview import playback_frame
from .playback import FrameGaps, presentation_priority
from .timeline import TOOLS, TimelinePanel, fmt_tc

SETTLE_MS = 200     # no new frame asked for this long = the scrubbing stopped: draw from the original
SEEK_PROXY_DELAY_MS = 3000      # the timeline quiet this long: make seek proxies for its videos
from .voiceover import VoiceOver

MEDIA_FILTER = ("Media (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.flv *.wmv *.mts *.ts *.3gp *.mxf "
                "*.mp3 *.wav *.aac *.m4a *.flac *.ogg *.opus *.wma *.aiff *.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)"
                ";;All files (*.*)")
PROJECT_FILTER = "AstroCut Project (*.hcproj)"
WORKSPACES = ["Assembly", "Editing", "Color", "Effects", "Audio", "Graphics", "Captions"]
METER_RATE = 50   # mức âm mỗi giây


from .fx_registry import VFX_KINDS   # clip kinds that take video effects


class MainWindow(QMainWindow):
    mixReady = pyqtSignal(str, int, object)
    stemsReady = pyqtSignal(object)
    primeReady = pyqtSignal(object)
    stabilized = pyqtSignal(str, str, object)      # clip id, effect id, analysis (None = failed)
    maskProgress = pyqtSignal(str, int)
    maskTracked = pyqtSignal(str, float, object, bool)   # clip id, start (clip time), [(src t, cx, cy)], backward
    backToStart = pyqtSignal()
    transcribeDone = pyqtSignal(object, str)

    def __init__(self):
        super().__init__()
        self.settings = recent.settings()
        if fu.LINUX and not os.getenv("ASTROCUT_CPU_RUNNER"):
            from . import linux_gpu, playback
            if playback.hw_enabled():
                linux_gpu.warmup()
            threading.Thread(target=fu.available_encoders, daemon=True).start()
        self.s = Session()
        self.assets = Assets()
        self.renderer = Renderer()
        self.gpu_preview = self._idle_gpu = self._gpu_recovery = None
        self.gpu_native = self.settings.value("gpu_native_preview", False, type=bool)
        self.gpu_cap = self.settings.value("gpu_preview_cap", "native")
        if self.gpu_cap not in ("native", "qhd", "dci"):
            self.gpu_cap = "native"
        self._gpu_prime_timer = QTimer(self)
        self._gpu_prime_timer.setSingleShot(True)
        self._gpu_prime_timer.timeout.connect(self._prime_gpu)
        self._gpu_expiry = QTimer(self)
        self._gpu_expiry.setSingleShot(True)
        self._gpu_expiry.timeout.connect(self._drop_idle_gpu)
        self._gpu_check = None
        self._gpu_check_timer = QTimer(self)
        self._gpu_check_timer.setInterval(30)
        self._gpu_check_timer.timeout.connect(self._resolve_gpu)
        self.gpu_preview_status = ""
        self.gpu_device = ""
        self.gpu_preview_enabled = False
        self._configure_gpu()
        self.renderer.seek_proxies = self.assets.seek_proxies     # the same dict: filled as proxies get made
        self.tmp = tempfiles.make()
        from .preview import PreviewCache
        self.previews = PreviewCache(self.s, self.tmp)
        self.preview_job = self.preview_end = None
        threading.Thread(target=tempfiles.sweep_once, daemon=True).start()   # folders left by a killed run
        self.last_frame = None
        self._maximized_state = None

        # phát lại
        self.playing = False
        self.shuttle = 1.0
        self._resume_mix = False
        self.play_t0 = 0.0
        self.clock = QElapsedTimer()
        self.audio_sync = AudioSync()
        self.frame_gaps = FrameGaps()
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.play_timer.setSingleShot(True)
        self.play_timer.timeout.connect(self._play_timeout)
        self._frame_alarm = None
        if os.name == "nt":
            from .playback import FrameAlarm
            try:
                self._frame_alarm = FrameAlarm(self, self._play_timeout)
            except (ImportError, OSError, AttributeError, TypeError):
                pass  # Keep the precise Qt timer on unsupported systems.
        self.audio_out = QAudioOutput(self)
        self.audio_out.setVolume(0.85)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self.mixed_version = -1
        self.mix_file = None
        self.meter_levels = None
        self._mixing = False
        self._audio_pending = False
        self._use_audio = False
        self.mixReady.connect(self._on_mix_ready)
        # live mix: per-track pre-fader stems, fader / pan / automation / mute / solo applied while playing
        self.live = LiveMix(self.tmp, self)
        self._defer_program_paint = False
        self._live_on = False
        self._live_checked = -1
        self.stemsReady.connect(self._on_stems_ready)
        self._priming = False
        self._prime_wait = False
        self._prime_position = None
        self._opening_edit = False
        self.primeReady.connect(self._on_prime_ready)
        self.transcribeDone.connect(self._on_transcribed)

        self._seeks = LatestSeek(self)
        self._release_seek = False
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(0)
        self._render_timer.timeout.connect(self.render_program)
        # scrubbing (frames asked in quick succession while paused) draws from seek proxies; once it stops,
        # the frame is drawn again from the original file
        self._paused_at, self._paused_t = 0.0, -1.0
        self._pending_direct = False
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self.request_render)
        # seek proxies for the videos on the timeline, once it has been quiet a moment (the job reads the file,
        # which Windows then keeps from being moved / renamed: not right after an import or an edit)
        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.setInterval(SEEK_PROXY_DELAY_MS)
        self._seek_timer.timeout.connect(self._request_seek_proxies)

        self._build_panels()
        self.chrome = PanelChrome(self)
        # a monitor unplugged or rearranged: floating panels (and the window) come back where they can be seen
        self._screens_timer = QTimer(self)
        self._screens_timer.setSingleShot(True)
        self._screens_timer.setInterval(300)
        self._screens_timer.timeout.connect(self._recover_docks)
        app = QApplication.instance()
        app.screenRemoved.connect(lambda *_: self._screens_timer.start())
        app.screenAdded.connect(self._watch_screen)
        for scr in app.screens():
            self._watch_screen(scr)
        self._settle_layout = QTimer(self)
        self._settle_layout.setSingleShot(True)
        self._settle_layout.timeout.connect(self._finish_workspace)
        self._titles_timer = QTimer(self)
        self._titles_timer.setSingleShot(True)
        self._titles_timer.timeout.connect(self._update_titles)
        self._build_workspace_bar()
        from .panels.trim_monitor import TrimMonitor
        self.trim = TrimMonitor(self)
        self._build_menus()
        self._connect()
        self.resize(1600, 940)
        geometry = self.settings.value("session/geometry")
        if geometry:                    # the window as it was at the last quit (then fitted to today's screens)
            self.restoreGeometry(geometry)
        self.set_workspace(self.settings.value("workspace", "Editing"))
        self._ws_ready = True
        self.s.reset(Project(), None)
        self.autosave = QTimer(self)
        self._writer = None
        self.autosave.setInterval(max(1, min(1440, self.settings.value("auto_interval", 3, type=int))) * 60000)
        self.autosave.timeout.connect(lambda: self._autosave(background=True))
        self.autosave.start()
        # Media Offline: files deleted or moved while the project is open are noticed within ~2 s
        self.offline_timer = QTimer(self)
        self.offline_timer.setInterval(2000)
        self.offline_timer.timeout.connect(self.poll_offline)
        self.offline_timer.start()
        QApplication.instance().applicationStateChanged.connect(
            lambda st: self.poll_offline() if st == Qt.ApplicationState.ApplicationActive else None)
        if not fu.ffmpeg_ok():
            QTimer.singleShot(400, self._warn_ffmpeg)

    # ================================================================ panel
    def _dock(self, key, title, widget) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(key)
        d.setWidget(widget)
        # Every panel may be squeezed down to its title / tab strip (the content clips), so the splitter
        # between the monitors and the Project panel / Timeline can be dragged all the way up or down,
        # and the one between the Project panel and the Timeline all the way left or right.
        if key in ("tools", "meters"):
            widget.setMinimumHeight(1)
        else:
            widget.setMinimumSize(1, 1)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                      QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                      QDockWidget.DockWidgetFeature.DockWidgetClosable)
        title_w = QWidget()
        title_w.setObjectName("PanelTitle")
        tl = QHBoxLayout(title_w)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(2)
        title_w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lab = QLabel(title)
        lab.setObjectName("PanelTitleLabel")
        tl.addWidget(lab)
        menu_btn = QToolButton()
        menu_btn.setObjectName("PanelMenu")
        menu_btn.setToolTip("Panel menu")
        menu_btn.setIcon(theme.icon("menu", theme.PANEL_ICON, "#a8a8a8"))
        menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        pm = QMenu(menu_btn)
        pm.aboutToShow.connect(lambda pm=pm, d=d: self.fill_panel_menu(pm, d))
        menu_btn.setMenu(pm)
        # right-click the title shows the same menu (tabs and empty panel areas: contextMenuEvent)
        title_w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        title_w.customContextMenuRequested.connect(
            lambda pos, d=d, w=title_w: self.panel_menu(d).exec(w.mapToGlobal(pos)))
        tl.addWidget(menu_btn)
        tl.addStretch(1)
        d._title_widget = title_w
        d._base_title = title
        d._label = lab
        d._empty_title = QWidget()
        if key in ("tools", "meters"):
            d._empty_title.setFixedHeight(0)
            d.setTitleBarWidget(d._empty_title)
        else:
            d.setTitleBarWidget(title_w)
        self.docks[key] = d
        return d

    def _build_panels(self):
        self.docks: dict[str, QDockWidget] = {}
        s = self.s
        self.project_panel = ProjectPanel(s, self.assets)
        self.project_panel.host = self
        self.bin_panels = []
        s.projectOpened.connect(self._clear_bin_panels)
        from .shuttle import Shuttle
        self.audition = Shuttle(self)
        self.source = SourceMonitor(self.assets)
        self.source.audition = self.audition
        self.source.project_provider = lambda: self.s.project
        self.source.starting.connect(self.stop)
        self.source.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.program = ProgramMonitor(s, self)
        self.meter = AudioMeter(width=70, solo_buttons=True)
        self.meter.soloChanged.connect(self._meter_solo)
        self.timeline_panel = TimelinePanel(s, self.assets, ruler=self.program.scrub)
        self.timeline_panel.tc.formatChanged.connect(self._time_format)
        self.program.tc.formatChanged.connect(self._time_format)
        self.timeline = self.timeline_panel.canvas
        self.timeline.scrubFinished.connect(self._finish_seek)
        self.program.scrub.released.connect(self._finish_seek)
        self.timeline.scrubbed.connect(lambda rate: self.audition.start(rate,scrub=True))
        self.timeline.previews = self.previews
        self.effect_controls = EffectControls(s, self)
        self.effects = EffectsPanel()
        self.effects.session = s
        s.selectionChanged.connect(self.effects.compatibility)
        self.lumetri = LumetriPanel(s, lambda: self.last_frame)
        self.lumetri.sampleRequested.connect(lambda: self.program.view.start_pick(self.lumetri.sample_color))
        self.scopes = ScopesPanel()
        self.essential_sound = EssentialSound(s, self)
        from .panels.clip_mixer import ClipMixer
        self.clip_mixer = ClipMixer(s, self.live)
        self.mixer = AudioMixer(s)
        self.mixer.ctl = self
        self.graphics_panel = EssentialGraphics(s)
        self.captions = CaptionsPanel(s)
        self.text_panel = TranscriptPanel(s, self)
        self.markers_panel = MarkersPanel(s, self)
        self.history_panel = HistoryPanel(s)
        self.info_panel = InfoPanel(s)
        from .queue_store import location
        self.queue = ExportQueue(location())
        from .sequence_panes import SequencePanes
        self.sequence_panes = SequencePanes(self.timeline_panel)
        for key, title, w in (
            ("project", "Project", self.project_panel), ("source", "Source", self.source),
            ("program", "Program", self.program), ("timeline", "Timeline", self.sequence_panes),
            ("tools", "Tools", self.timeline_panel.tools_panel), ("meters", "Audio Meters", self.meter),
            ("effect_controls", "Effect Controls", self.effect_controls), ("effects", "Effects", self.effects),
            ("lumetri", "Color", self.lumetri), ("scopes", "Scopes", self.scopes),
            ("essential_sound", "Sound", self.essential_sound), ("mixer", "Audio Track Mixer", self.mixer),
            ("clip_mixer", "Audio Clip Mixer", self.clip_mixer),
            ("graphics", "Graphics", self.graphics_panel), ("captions", "Captions", self.captions),
            ("caption_style", "Caption Style", self.captions.style_panel),
            ("text", "Text", self.text_panel), ("markers", "Markers", self.markers_panel),
            ("history", "History", self.history_panel), ("info", "Info", self.info_panel),
            ("queue", "Export Queue", self.queue),
        ):
            self._dock(key, title, w)
        d = self.docks["timeline"]          # its title bar shows the sequence tabs instead of "Timeline: …"
        d._label.hide()
        d._title_widget.layout().insertWidget(0, self.timeline_panel.seq_tabs)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.DockOption.AllowTabbedDocks | QMainWindow.DockOption.AllowNestedDocks |
                            QMainWindow.DockOption.AnimatedDocks)
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        for corner, area in ((Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea),
                             (Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)):
            self.setCorner(corner, area)
        self.setCentralWidget(None)

    def _build_workspace_bar(self):
        bar = QWidget()
        bar.setObjectName("WorkspaceBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 0, 10, 0)
        bl.setSpacing(0)
        home = QToolButton()
        home.setObjectName("HomeButton")
        home.setIcon(theme.icon("home", 18, "#c8c8c8"))
        home.setToolTip("Home — back to the start screen")
        home.setCursor(Qt.CursorShape.PointingHandCursor)
        home.clicked.connect(self.back_to_start)
        self.home_button = home
        bl.addWidget(home)
        bl.addSpacing(8)
        imp = QPushButton("Import")
        imp.setObjectName("WsButton")
        imp.setToolTip("Import Media (Ctrl+I)")
        imp.clicked.connect(lambda: self.import_dialog())
        bl.addWidget(imp)
        self.ws_group = QButtonGroup(self)
        self.ws_buttons = {}

        def add_workspace(name):
            b = QPushButton("Edit" if name == "Editing" else name)
            b.setObjectName("WsButton")
            b.setCheckable(True)
            b.clicked.connect(lambda _, n=name: self.set_workspace(n))
            self.ws_group.addButton(b)
            self.ws_buttons[name] = b
            bl.addWidget(b)

        add_workspace("Editing")
        add_workspace("Color")
        exp = QPushButton("Export")
        exp.setObjectName("WsButton")
        exp.setToolTip("Export Media (Ctrl+M)")
        exp.setCursor(Qt.CursorShape.PointingHandCursor)
        exp.clicked.connect(self.export_video)
        bl.addWidget(exp)
        self.ws_menu_button = QToolButton()
        self.ws_menu_button.setObjectName("WsMenu")
        self.ws_menu_button.setIcon(theme.icon("menu", 14, "#4da3ff"))
        self.ws_menu_button.setToolTip("Workspace options")
        self.ws_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        wsm = QMenu(self.ws_menu_button)
        wsm.aboutToShow.connect(lambda m=wsm: self._fill_ws_menu(m))
        self.ws_menu_button.setMenu(wsm)
        bl.addWidget(self.ws_menu_button)
        self._ws_layout = bl
        bl.addStretch(1)
        self.quick_export_button = QToolButton()
        self.quick_export_button.setIcon(theme.icon("export", 20))
        self.quick_export_button.setToolTip("Quick Export")
        self.quick_export_button.clicked.connect(lambda: self.export_video(quick=True))
        self.monitor_mute = QToolButton()
        self.monitor_mute.setCheckable(True)
        self.monitor_mute.setIcon(theme.icon("speaker", 20))
        self.monitor_mute.setToolTip("Mute Preview Audio")
        self.monitor_mute.toggled.connect(self._mute_preview)
        for button in (self.quick_export_button, self.monitor_mute, self.program.btn_fullscreen):
            button.setObjectName("WorkspaceAction")
            button.setIconSize(QSize(20, 20))
            button.setFixedSize(38, 30)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bl.addWidget(button)
        bar.setFixedHeight(theme.WORKSPACE_HEIGHT)
        bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._ws_bar = bar

    def _mute_preview(self, muted):
        # Only the listening outputs change. Leave project gain and meters intact.
        if muted:
            self._preview_levels = (self.audio_out.volume(), self.source.audio.volume(), self.live.volume)
        program, source, live = (0., 0., 0.) if muted else self._preview_levels
        self.audio_out.setVolume(program)
        self.source.audio.setVolume(source)
        self.live.volume = live
        if self.live._sink:
            self.live._sink.setVolume(live)
        if self.audition.sink:
            self.audition.sink.setVolume(program)
        self.monitor_mute.setIcon(theme.icon("speaker_off" if muted else "speaker", 20))
        self.monitor_mute.setToolTip("Unmute Preview Audio" if muted else "Mute Preview Audio")

    # ================================================================ workspace
    # the panel left of the Timeline in the bottom row (None = the Timeline spans the whole width)
    BOTTOM_LEFT = {"Editing": "project", "Color": "scopes", "Effects": "project", "Audio": "project",
                   "Graphics": "project"}
    EDITING_BOTTOM = .36

    def _bottom_row(self):
        """(timeline height, timeline width) as it is now, or None when the Timeline is not docked at the bottom."""
        tl = self.docks.get("timeline") if hasattr(self, "docks") else None
        if (tl is None or not tl.isVisible() or tl.isFloating()
                or self.dockWidgetArea(tl) != Qt.DockWidgetArea.BottomDockWidgetArea or tl.height() < 2):
            return None
        return tl.height(), tl.width()

    def _keep_bottom(self, keep, width: bool):
        """Give the Timeline dock back its height (and width): settle the new layout first (else Qt scales the
        sizes given), then correct what title bars / tab bars take, measured."""
        tl = self.docks["timeline"]
        th, tw = keep
        want = [(th, Qt.Orientation.Vertical, tl.height)] + ([(tw, Qt.Orientation.Horizontal, tl.width)] if width else [])
        for _ in range(3):
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            self.layout().activate()
            off = [(size, o, get) for size, o, get in want if abs(get() - size) > 1]
            if not off:
                break
            for size, o, get in off:
                self.resizeDocks([tl], [max(1, 2 * size - get()) if get() > 1 else size], o)

    def set_workspace(self, name: str, reset: bool = False):
        """Lay out the panels of a workspace. The bottom row (Project | Tools | Timeline | Meters) keeps the height and the
        split it has now, so switching workspaces does not move it (like Premiere); `reset` = the preset sizes."""
        if name not in WORKSPACES+self.custom_names():
            name = "Editing"
        self._workspace_label(name)
        old = self.settings.value("workspace", "Editing")
        if self._maximized_state is not None:
            self.toggle_maximize()
        # the layout at the last quit comes back at the next start (until Reset to Saved Layout); switching
        # workspaces inside a session lays them out from their saved layout and keeps the bottom row in place
        # (t1), so a session layout is only read at start-up
        startup = not getattr(self, "_ws_ready", False)
        if reset:
            self.settings.remove("session/layout/" + name)
        keep = None if reset or name not in WORKSPACES else self._bottom_row()
        self.settings.setValue("workspace", name)
        if name in self.ws_buttons:
            self.ws_buttons[name].setChecked(True)
            bl = self._ws_layout
            bl.removeWidget(self.ws_menu_button)
            bl.insertWidget(bl.indexOf(self.ws_buttons[name]) + 1, self.ws_menu_button)
        D = self.docks
        for d in D.values():
            self.removeDockWidget(d)
            d.setFloating(False)
            d.hide()
        L, R, B = (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
                   Qt.DockWidgetArea.BottomDockWidgetArea)
        H, V = Qt.Orientation.Horizontal, Qt.Orientation.Vertical

        def put(area, key):
            self.addDockWidget(area, D[key])
            D[key].show()

        def tab(first, *others):
            for k in others:
                self.tabifyDockWidget(D[first], D[k])
                D[k].show()
            D[first].raise_()

        def split(a, b, orient):
            self.splitDockWidget(D[a], D[b], orient)
            D[b].show()

        def timeline_row(left=None):
            if left:
                split(left, "tools", H)
            else:
                put(B, "tools")
            split("tools", "timeline", H)
            split("timeline", "meters", H)

        W, Hh = max(1, self.width()), max(1, self.height())
        if name == "Assembly":
            put(L, "project")
            put(R, "source")
            tab("source", "program")
            timeline_row()
            self.resizeDocks([D["project"], D["source"]], [int(W * 0.55), int(W * 0.45)], H)
            self.resizeDocks([D["project"], D["timeline"]], [int(Hh * 0.62), int(Hh * 0.38)], V)
        elif name == "Editing" or name in self.custom_names():
            put(L, "source")
            tab("source", "effect_controls", "mixer", "clip_mixer", "text")
            put(R, "program")
            put(B, "project")
            timeline_row("project")
            project_tabs = ("markers", "history", "info", "queue")
            if name == "Editing":
                split("program", "effects", H)
            else:
                # Preserve the fallback for named layouts without a restorable state.
                project_tabs = ("effects", *project_tabs)
                self.resizeDocks([D["source"], D["program"]], [int(W * .46), int(W * .54)], H)
            tab("project", *project_tabs)
            self.resizeDocks([D["project"], D["timeline"]], [int(W * 0.31), int(W * 0.69)], H)
            bottom = round(Hh * (self.EDITING_BOTTOM if name == "Editing" else .44))
            self.resizeDocks([D["program"], D["timeline"]], [Hh - bottom, bottom], V)
        elif name == "Color":
            put(L, "program")
            put(R, "lumetri")
            tab("lumetri", "effect_controls")
            put(B, "scopes")
            timeline_row("scopes")
            self.resizeDocks([D["program"], D["lumetri"]], [int(W * 0.72), int(W * 0.28)], H)
            self.resizeDocks([D["scopes"], D["timeline"]], [int(W * 0.28), int(W * 0.72)], H)
            self.resizeDocks([D["program"], D["timeline"]], [int(Hh * 0.6), int(Hh * 0.4)], V)
        elif name == "Effects":
            put(L, "effect_controls")
            tab("effect_controls", "source")
            put(R, "program")
            split("program", "effects", H)
            put(B, "project")
            timeline_row("project")
            self.resizeDocks([D["effect_controls"], D["program"], D["effects"]],
                             [int(W * 0.3), int(W * 0.48), int(W * 0.22)], H)
            self.resizeDocks([D["project"], D["timeline"]], [int(W * 0.25), int(W * 0.75)], H)
            self.resizeDocks([D["program"], D["timeline"]], [int(Hh * 0.55), int(Hh * 0.45)], V)
        elif name == "Audio":
            put(L, "mixer")
            tab("mixer", "clip_mixer", "effect_controls")
            put(R, "program")
            split("program", "essential_sound", H)
            put(B, "project")
            timeline_row("project")
            self.resizeDocks([D["mixer"], D["program"], D["essential_sound"]],
                             [int(W * 0.32), int(W * 0.43), int(W * 0.25)], H)
            self.resizeDocks([D["project"], D["timeline"]], [int(W * 0.22), int(W * 0.78)], H)
            self.resizeDocks([D["program"], D["timeline"]], [int(Hh * 0.5), int(Hh * 0.5)], V)
        elif name == "Graphics":
            put(L, "program")
            put(R, "graphics")
            tab("graphics", "effect_controls")
            put(B, "project")
            timeline_row("project")
            self.resizeDocks([D["program"], D["graphics"]], [int(W * 0.7), int(W * 0.3)], H)
            self.resizeDocks([D["project"], D["timeline"]], [int(W * 0.22), int(W * 0.78)], H)
            self.resizeDocks([D["program"], D["timeline"]], [int(Hh * 0.58), int(Hh * 0.42)], V)
        elif name == "Captions":
            put(L, "captions")
            tab("captions", "text")
            D["captions"].raise_()
            put(R, "program")
            split("program", "caption_style", H)
            tab("caption_style", "graphics")
            D["caption_style"].raise_()
            timeline_row()
            self.resizeDocks([D["captions"], D["program"], D["caption_style"]],
                             [int(W * .28), int(W * .5), int(W * .22)], H)
            self.resizeDocks([D["program"], D["timeline"]], [int(Hh * 0.6), int(Hh * 0.4)], V)
        if name in self.custom_names():
            geometry = self.settings.value("windowGeometry/"+name)
            if geometry:
                self.restoreGeometry(geometry)
        session = startup and self.settings.value("session/layout/" + name)
        saved = session or self.settings.value("layouts/" + name)
        restored = bool(saved and self.restoreState(saved, 1))
        # Older layouts saved both side panels inside Timeline. Qt appends unknown
        # docks at the end, so put them back around the restored sequence once.
        layout_key = ("session/layout/" if session else "layouts/") + name
        legacy = restored and not self.settings.value(layout_key + "/sidePanels", False, type=bool)
        if restored and session:
            # Qt shows panels of a tab group that were hidden when the state was saved: hide them again
            shown = self.settings.value("session/visible/" + name, None, type=list)
            if shown:
                for key, d in D.items():
                    if legacy and key in ("tools", "meters"):
                        continue
                    if key not in shown and not d.isHidden():
                        d.hide()
        if restored:
            for key in self.settings.value("activeTabs/"+name,[],type=list):
                if key in D and not D[key].isHidden():
                    D[key].raise_()
            QTimer.singleShot(0, self._recover_docks)
        both = bool(self.BOTTOM_LEFT.get(name) and self.BOTTOM_LEFT.get(old))
        if keep and self.dockWidgetArea(D["timeline"]) == B and not D["timeline"].isFloating():
            self._keep_bottom(keep, both)
        key = "session/collapsed/" if session else "collapsed/"
        self._restore_collapsed = restored and self.settings.value(key+name, False, type=bool)
        self._layout_request = (name, keep, both, restored, legacy)
        self._settle_layout.start(0)

    def _finish_workspace(self):
        # Tab strips and toolbar heights are only available after Qt lays out the docks.
        name, keep, both, restored, legacy = self._layout_request
        self._update_titles()
        tl = self.docks["timeline"]
        if self._maximized_state is not None or tl.isHidden() or tl.isFloating():
            return
        if name == "Editing" and not restored:
            # Use the final window width, including when maximized after construction.
            width = self.width() - 2 * theme.DOCK_GAP
            self.resizeDocks([self.docks[k] for k in ("source", "program", "effects")],
                             [round(width * ratio) for ratio in (.40, .41, .19)], Qt.Orientation.Horizontal)
        if self.dockWidgetArea(tl) == Qt.DockWidgetArea.BottomDockWidgetArea:
            if legacy and not self.tabifiedDockWidgets(tl):
                tools, meters = self.docks["tools"], self.docks["meters"]
                horizontal = Qt.Orientation.Horizontal
                left = self.docks[self.BOTTOM_LEFT.get(name, "project")]
                height, width = tl.height(), left.width()
                self.splitDockWidget(tl, tools, horizontal)
                self.splitDockWidget(tools, tl, horizontal)
                self.splitDockWidget(tl, meters, horizontal)
                tools.show()
                meters.show()
                if self.dockWidgetArea(left) == Qt.DockWidgetArea.BottomDockWidgetArea and not left.isHidden():
                    free = self.width() - tools.widget().width() - self.meter.width() - 3 * theme.DOCK_GAP
                    self.resizeDocks([left, tl], [width, max(1, free - width)], horizontal)
                self._keep_bottom((height, 0), False)
            if keep:
                self._keep_bottom(keep, both)
            elif self._restore_collapsed:
                self.chrome.divider.collapse()
            elif name in ("Editing", "Graphics") and not restored:
                program = self.docks["program"]
                available = max(2, self.height() - program.y() - theme.DOCK_GAP)
                bottom = int(available * (self.EDITING_BOTTOM if name == "Editing" else 0.42))
                self.resizeDocks([program, tl], [available - bottom, bottom], Qt.Orientation.Vertical)
                self._keep_bottom((bottom, 0), False)
        graphics = self.docks["graphics"]
        if not graphics.isFloating() and not graphics.visibleRegion().isEmpty():
            width = self.settings.value("graphicWidth/"+name, 0, type=int) if restored else 0
            if width or (name=="Graphics" and not restored):
                self.resizeDocks([graphics],[width or max(370,round(self.width()*.3))], Qt.Orientation.Horizontal)
        if not tl.visibleRegion().isEmpty():
            self.focus_panel(tl)

    def custom_names(self):
        return self.settings.value("customWorkspaces", [], type=list)

    def save_as_workspace(self, name=None):
        if name is None:
            name,ok = QInputDialog.getText(self,"New Workspace","Name")
            if not ok:
                return False
        name = name.strip()
        names = self.custom_names()
        if (not name or any(ch in name for ch in "/\\") or
                name.casefold() in {k.casefold() for k in WORKSPACES+names}):
            self.statusBar().showMessage("Choose a unique workspace name without slashes.", 4000)
            return False
        self.settings.setValue("customWorkspaces",names+[name])
        self.settings.setValue("workspace",name)
        self.save_layout()
        self._workspace_label(name)
        return True

    def _workspace_label(self,name):
        self.ws_menu_button.setToolTip(name+" · Manage Workspaces")
        if name not in self.ws_buttons:
            self.ws_group.setExclusive(False)
            for b in self.ws_buttons.values():
                b.setChecked(False)
            self.ws_group.setExclusive(True)
        if name not in WORKSPACES:
            self.ws_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.ws_menu_button.setText(name)
            self.ws_menu_button.setFixedWidth(min(200,self.ws_menu_button.fontMetrics().horizontalAdvance(name)+48))
        else:
            self.ws_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.ws_menu_button.setText("")
            self.ws_menu_button.setFixedWidth(26)

    def delete_workspace(self):
        cur = self.settings.value("workspace","Editing")
        if cur not in self.custom_names():
            return
        if QMessageBox.question(self,"Delete Workspace",f'Delete workspace "{cur}"?') != QMessageBox.StandardButton.Yes:
            return
        self.settings.setValue("customWorkspaces",[n for n in self.custom_names() if n != cur])
        self.settings.remove("layouts/"+cur)
        self.settings.remove("collapsed/"+cur)
        self.settings.remove("session/collapsed/"+cur)
        self.settings.remove("windowGeometry/"+cur)
        self.settings.remove("graphicWidth/"+cur)
        self.settings.remove("activeTabs/"+cur)
        self.settings.remove("session/layout/"+cur)
        self.set_workspace("Editing",reset=True)

    def save_session_layout(self):
        """The window and the open workspace as they are now, for the next start."""
        name = self.settings.value("workspace", "Editing")
        state = self._maximized_state if self._maximized_state is not None else self.saveState(1)
        self.settings.setValue("session/layout/" + name, state)
        self.settings.setValue("session/layout/" + name + "/sidePanels", True)
        self.settings.setValue("session/collapsed/"+name, self._row_collapsed())
        self.settings.setValue("session/visible/" + name, [k for k, d in self.docks.items() if not d.isHidden()])
        self.settings.setValue("session/geometry", self.saveGeometry())
        self.settings.sync()

    def _watch_screen(self, scr):
        scr.availableGeometryChanged.connect(lambda *_: self._screens_timer.start())
        self._screens_timer.start()

    def _recover_docks(self):
        """Floating panels, and the window itself, whose title bar is on no screen (a monitor was unplugged or
        the layout was saved on another set of screens) move onto a screen that is there, fitted to it."""
        from PyQt6.QtCore import QPoint
        screens = [screen.availableGeometry() for screen in QApplication.screens()]
        if not screens:
            return

        def seen(frame):
            return any(s.intersected(frame).width() >= 60 and s.top() <= frame.top() < s.bottom() - 20
                       for s in screens)

        if not self.isMaximized() and not self.isFullScreen() and not seen(self.frameGeometry()):
            screen = QApplication.primaryScreen().availableGeometry()
            self.resize(self.size().boundedTo(screen.size()))
            self.move(screen.topLeft())
        home = self.screen() or QApplication.primaryScreen()
        screen = home.availableGeometry()
        for dock in self.docks.values():
            if dock.isFloating() and not dock.isHidden() and not seen(dock.frameGeometry()):
                dock.resize(dock.size().boundedTo(screen.size()))
                dock.move(screen.topLeft()+QPoint(12,32))

    def _row_collapsed(self):
        row = self._bottom_row()
        return bool(row and row[0] <= self.docks["timeline"].minimumSizeHint().height()+1)

    def save_layout(self):
        name = self.settings.value("workspace", "Editing")
        state = self._maximized_state if self._maximized_state is not None else self.saveState(1)
        self.settings.setValue("layouts/" + name, state)
        self.settings.setValue("layouts/" + name + "/sidePanels", True)
        self.settings.setValue("collapsed/"+name, self._row_collapsed())
        self.settings.remove("session/layout/" + name)
        if name in self.custom_names():
            self.settings.setValue("windowGeometry/"+name,self.saveGeometry())
            self.settings.setValue("graphicWidth/"+name,self.docks["graphics"].width())
            self.settings.setValue("activeTabs/"+name,[k for k,d in self.docks.items()
                                                        if not d.visibleRegion().isEmpty()])
        self.settings.sync()

    def factory_layout(self):
        name = self.settings.value("workspace", "Editing")
        if name not in WORKSPACES:
            return self.set_workspace("Editing",reset=True)
        self.settings.remove("layouts/" + name)
        self.settings.remove("collapsed/"+name)
        self.set_workspace(name, reset=True)

    def _fill_ws_menu(self, m: QMenu):
        """The ≡ next to the open workspace: switch, reset it, or open the Window menu's panels."""
        m.clear()
        cur = self.settings.value("workspace", "Editing")
        for name in WORKSPACES+self.custom_names():
            a = m.addAction(name, lambda checked=False,n=name: self.set_workspace(n))
            a.setCheckable(True)
            a.setChecked(name == cur)
        m.addSeparator()
        m.addAction("Reset to Saved Layout", lambda: self.set_workspace(cur, reset=True))
        m.addAction("Save Changes to this Workspace", self.save_layout)
        m.addAction("Save as New Workspace…", lambda: self.save_as_workspace())
        if cur in self.custom_names():
            m.addAction("Delete Workspace…", self.delete_workspace)
        elif self.settings.contains("layouts/" + cur):
            m.addAction("Restore Default Layout", self.factory_layout)
        pm = m.addMenu("Panels")
        for key, d in self.docks.items():
            pm.addAction(d._base_title, lambda k=key: self.show_panel(k))

    def update_panel_titles(self):
        """Panel names say what they show, like Premiere: "Project: Lesson", "Source: clip.mp4",
        "Program: Sequence 01", "Timeline: Sequence 01" (tabbed panels show it in the tab)."""
        if not hasattr(self, "docks"):
            return
        name = os.path.splitext(os.path.basename(self.s.path))[0] if self.s.path else "Untitled"
        src = self.source.media.name if self.source.media is not None else "(no clips)"
        titles = {"project": f"Project: {name}", "source": f"Source: {src}",
                  "program": f"Program: {self.s.project.seq_name}",
                  "timeline": f"Timeline: {self.s.project.seq_name}"}
        pp = self.project_panel
        pp.proj_name.setText(os.path.basename(self.s.path) if self.s.path else "Untitled.hcproj")
        pp.proj_name.setToolTip(self.s.path or "Not saved yet")
        for key, d in self.docks.items():
            t = titles.get(key, d._base_title)
            if d.windowTitle() != t:
                d.setWindowTitle(t)
                d._label.setText(t)

    def _update_titles(self):
        """Panel đang ghép tab: ẩn tiêu đề riêng (tab đã hiện tên) — giống Premiere."""
        for d in self.docks.values():
            tabbed = not d.isFloating() and any(not x.isHidden() for x in self.tabifiedDockWidgets(d))
            compact = not d.isFloating() and d.objectName() in ("tools", "meters")
            title = d._empty_title if tabbed or compact else d._title_widget
            if d.titleBarWidget() is not title:
                d.setTitleBarWidget(title)
        self.chrome.refresh.start(0)

    def fill_panel_menu(self, pm: QMenu, d: QDockWidget):
        """The panel menu (≡ button and right-click): Maximize / Undock or Dock / Close."""
        pm.clear()
        if d is self.docks.get("timeline"):
            pm.addAction("Start Time…", self.timeline_panel.start_time)
            pm.addSeparator()
        if d.isFloating():
            pm.addAction("Restore Panel Size" if d.isMaximized() else "Maximize Panel",
                         d.showNormal if d.isMaximized() else d.showMaximized)
        elif self._maximized_state is None:
            pm.addAction("Maximize Panel", lambda: self._maximize_dock(d))
        else:
            pm.addAction("Restore Panel Size", self.toggle_maximize)
        if d.isFloating():
            pm.addAction("Dock Panel", lambda: self.redock_panel(d))
        else:
            pm.addAction("Undock Panel", lambda: d.setFloating(True))
        pm.addSeparator()
        pm.addAction("Close Panel", lambda: self.close_panel(d))
        others = [o for o in self.tabifiedDockWidgets(d) if o.isVisible()]
        if others:
            pm.addAction("Close Other Panels in Group", lambda: [o.close() for o in others])
        return pm

    def redock_panel(self, dock):
        dock.setFloating(False)
        self.activateWindow()
        self.show_panel(dock.objectName())

    def close_panel(self, dock):
        if self._maximized_state is not None:
            self.toggle_maximize()
        dock.close()

    def panel_menu(self, d: QDockWidget) -> QMenu:
        self._panel_menu = self.fill_panel_menu(QMenu(self), d)
        return self._panel_menu

    def dock_at(self, gpos):
        """The panel under a screen point: a panel tab (tabbed group) or any widget inside a panel."""
        from PyQt6.QtWidgets import QTabBar
        w = QApplication.widgetAt(gpos)
        if isinstance(w, QTabBar) and w.parent() is self:
            i = w.tabAt(w.mapFromGlobal(gpos))
            title = w.tabText(i) if i >= 0 else ""
            return next((d for d in self.docks.values() if d.windowTitle() == title and d.isVisible()), None)
        while w is not None:
            if isinstance(w, QDockWidget) and w in self.docks.values():
                return w
            w = w.parentWidget()
        # no widget found at the point (e.g. covered): look by geometry
        for b in self.findChildren(QTabBar):
            if b.parent() is self and b.isVisible() and b.rect().contains(b.mapFromGlobal(gpos)):
                i = b.tabAt(b.mapFromGlobal(gpos))
                title = b.tabText(i) if i >= 0 else ""
                return next((d for d in self.docks.values() if d.windowTitle() == title and d.isVisible()), None)
        for d in self.docks.values():
            if d.isVisible() and not d.visibleRegion().isEmpty() and d.rect().contains(d.mapFromGlobal(gpos)):
                return d
        return None

    def contextMenuEvent(self, e):
        d = self.dock_at(e.globalPos())
        if d is None:
            return super().contextMenuEvent(e)
        self.panel_menu(d).exec(e.globalPos())

    # ---------------------------------------------------------------- full screen
    def toggle_fullscreen(self):
        from .panels.monitors import FullScreenView
        fs = getattr(self, "fullscreen", None)
        if fs is not None and fs.isVisible():
            fs.close()
            return
        if fs is None:
            self.fullscreen = fs = FullScreenView(self)
            fs.closed.connect(lambda: (self.program.btn_fullscreen.setChecked(False), self.render_program()))
        scr = self.screen() or QApplication.primaryScreen()
        fs.setGeometry(scr.geometry())
        fs.showFullScreen()
        fs.activateWindow()
        fs.setFocus()
        self.program.btn_fullscreen.setChecked(True)
        self.render_program()

    def _maximize_dock(self, dock):
        if self._maximized_state is not None:
            self.toggle_maximize()
        self.toggle_maximize(dock)

    def toggle_maximize(self, target=None):
        """Phím ` : phóng to panel đang làm việc / trả lại bố cục."""
        if self._maximized_state is not None:
            previous = self._maximized_dock
            self.restoreState(self._maximized_state, 1)
            self._maximized_state = None
            previous.raise_()
            self.focus_panel(previous)
            QTimer.singleShot(0, self._update_titles)
            return
        if not target:
            target = self.dock_at(QCursor.pos()) or self.chrome.active
        if not target or not target.isVisible():
            target = next((d for d in self.docks.values() if not d.visibleRegion().isEmpty()), None)
        if target is None:
            return
        if target.isFloating():
            target.showNormal() if target.isMaximized() else target.showMaximized()
            return
        target.raise_()
        self._maximized_dock = target
        self._maximized_state = self.saveState(1)
        for d in self.docks.values():
            if d is not target:
                d.hide()
        self._update_titles()
        self.focus_panel(target)

    def focus_panel(self, dock):
        self.chrome.activate(dock)
        if not dock.isAncestorOf(QApplication.focusWidget()):
            widget = self.timeline if dock is self.docks["timeline"] else dock.widget()
            widget.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _clear_bin_panels(self):
        for panel in self.bin_panels:
            dock = panel.bin_dock
            self.docks.pop(dock.objectName(), None)
            self.removeDockWidget(dock)
            dock.deleteLater()
        self.bin_panels.clear()
        self.project_panel.cur_bin = self.project_panel.query_id = ""
        self.project_panel.last_query = None
        self.project_panel.search.clear()

    def active_project(self, fallback=True):
        focus = QApplication.focusWidget()
        for panel in [self.project_panel, *self.bin_panels]:
            if focus is panel or (focus and panel.isAncestorOf(focus)):
                return panel
        return self.project_panel if fallback else None

    def open_bin_panel(self, path, query_id="", floating=False):
        if path and path not in self.s.project.bins:
            return
        for panel in self.bin_panels:
            if panel.cur_bin == path and panel.query_id == query_id:
                dock = panel.bin_dock
                break
        else:
            panel = ProjectPanel(self.s, self.assets)
            panel.host = self
            self.bin_panels.append(panel)
            dock = self._dock(f"bin_{len(self.bin_panels)}", "Bin", panel)
            panel.bin_dock = dock
            panel.openInSource.connect(self.open_in_source)
            panel.duplicateRequested.connect(self.duplicate_sequences)
            panel.importRequested.connect(lambda: self.import_dialog(panel))
            panel.newItem.connect(self.new_item)
            panel.set_filter("all")
            panel.open_bin(path, query_id)
            panel.rebuild()
            dock.visibilityChanged.connect(lambda *_: self._titles_timer.start(0))
        anchor = self.docks["project"]
        if floating:
            dock.setFloating(True)
            dock.resize(600, 420)
        elif dock.isFloating() or self.dockWidgetArea(dock) == Qt.DockWidgetArea.NoDockWidgetArea:
            dock.setFloating(False)
            self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
            self.tabifyDockWidget(anchor, dock)
        self.show_panel(dock.objectName())
        panel.stack.currentWidget().setFocus()
        return panel

    def show_panel(self, key):
        d = self.docks[key]
        if self._maximized_state is not None and d.isHidden():
            self.toggle_maximize()
        if self.dockWidgetArea(d) == Qt.DockWidgetArea.NoDockWidgetArea and not d.isFloating():
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        d.show()
        d.raise_()
        self.focus_panel(d)
        QTimer.singleShot(0, self._update_titles)

    # ================================================================ menu
    def _build_menus(self):
        mb = self.menuBar()
        tb = QToolBar("Workspace")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.addWidget(self._ws_bar)
        tb.setObjectName("WorkspaceTools")
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        def act(menu, text, fn, sc=None, checkable=False, checked=False):
            a = QAction(text, self)
            if sc:
                a.setShortcuts([QKeySequence(x) for x in (sc if isinstance(sc, list) else [sc])])
            a.setCheckable(checkable)
            a.setChecked(checked)
            a.triggered.connect(fn)
            menu.addAction(a)
            return a

        s = self.s
        m = mb.addMenu("&File")
        act(m, "New Project", self.new_project, "Ctrl+Alt+N")
        nm = m.addMenu("New")
        act(nm, "Sequence…", self.new_sequence_dialog)
        nm.addSeparator()
        from . import synthetic as sy
        for t in sy.ORDER:
            act(nm, sy.type_name(t) + "…", lambda _=False, t=t: self.new_synthetic(t))
        act(m, "Open Project…", self.open_project, "Ctrl+O")
        self.recent_menu = m.addMenu("Open Recent")
        self.recent_menu._dynamic = True        # rebuilt on use: not in Keyboard Shortcuts
        self._fill_recent()
        act(m, "Save", self.save_project, "Ctrl+S")
        from . import recovery
        act(m, "Auto Save Settings…", lambda: recovery.preferences(self))
        act(m, "Recover Project…", lambda: recovery.recover(self))
        act(m, "Save As…", lambda: self.save_project(True), "Ctrl+Shift+S")
        act(m, "Back to Start Screen", self.back_to_start, "Ctrl+Shift+W")
        m.addSeparator()
        act(m, "Import Media…", self.import_dialog, "Ctrl+I")
        act(m, "Import Captions (.srt)…", self.import_srt)
        act(m, "Link Media…", self._link_media_menu)
        act(m, "Refresh Media", self.refresh_media)
        m.addSeparator()
        act(m, "Export Media…", self.export_video, "Ctrl+M")
        from .panels.edl_dialog import EdlDialog
        act(m, "Export EDL…", lambda: self.delivery_dialog(EdlDialog))
        from .panels.delivery import Batch, MediaCache
        act(m,"Batch Export…",lambda: self.delivery_dialog(Batch))
        act(m,"Media Cache and Proxies…",lambda: self.delivery_dialog(MediaCache))
        act(m, "Export Frame…", self.export_frame, "Ctrl+Shift+E")
        act(m, "Export Captions (.srt)…", self.export_srt)
        act(m, "Copy YouTube Chapters (from Markers)", self.youtube_chapters)
        m.addSeparator()
        act(m, "Project Manager…", self.project_manager)
        act(m, "Project Settings…", self.project_settings)  # = Sequence Settings of the open sequence
        m.addSeparator()
        act(m, "Exit", self.close, "Ctrl+Q")

        m = mb.addMenu("&Edit")
        act(m, "Undo", s.undo, "Ctrl+Z")
        act(m, "Redo", s.redo, ["Ctrl+Shift+Z", "Ctrl+Y"])
        m.addSeparator()
        act(m, "Copy", lambda: self._copy_paste(False), "Ctrl+C")
        act(m, "Cut", s.cut_selection, "Ctrl+X")
        act(m, "Paste", lambda: self._copy_paste(True), "Ctrl+V")
        act(m, "Paste Insert", lambda: self._copy_paste(True, insert=True), "Ctrl+Shift+V")
        act(m, "Paste Attributes", s.paste_attributes, "Ctrl+Alt+V")
        act(m, "Duplicate", lambda: self.duplicate_sequences(), "Ctrl+Shift+/")
        act(m, "Find…", lambda: self.active_project().find())
        act(m, "Remove Unused…", lambda: self.active_project().remove_unused())
        act(m, "Clear", lambda: self.active_project().remove_selected() if self.active_project(False)
            else self.timeline.transitions.remove() if self.timeline.transitions.current()
            else s.delete(), ["Delete", "Backspace"])
        act(m, "Ripple Delete", lambda: s.delete(ripple=True), ["Shift+Delete", "Alt+Backspace"])
        act(m, "Select All", lambda: self.active_project().stack.currentWidget().selectAll()
            if self.active_project(False) else s.select([c.id for c in s.project.clips], linked=False), "Ctrl+A")
        act(m, "Deselect All", lambda: s.select([]), "Ctrl+Shift+A")
        m.addSeparator()
        act(m, "Keyboard Shortcuts…", self.show_shortcuts, "Ctrl+Alt+K")

        m = mb.addMenu("C&lip")
        act(m, "Speed / Duration…", self.speed_dialog, "Ctrl+R")
        act(m, "Link / Unlink", self.toggle_link, "Ctrl+L")
        act(m, "Apply Video Transition (Cross Dissolve)", lambda: self.default_transition(False), "Ctrl+D")
        act(m, "Apply Audio Transition", lambda: self.default_transition(True), "Ctrl+Shift+D")
        act(m, "Mute / Unmute Clip", self.timeline._toggle_mute)
        act(m, "Enable / Disable Clip", lambda: s.toggle_enabled(), "Shift+E")
        m.addSeparator()
        act(m, "Make Subclip…", self.make_subclip, "Ctrl+U")
        self.replace_menu(m)
        act(m, "Replace Footage…", lambda: self.replace_footage(), "Ctrl+H")
        act(m, "Group", s.group_selected, "Ctrl+G")
        act(m, "Ungroup", s.ungroup_selected, "Ctrl+Shift+G")
        act(m, "Nest…", self.nest)
        act(m, "Un-nest", lambda: s.unnest())
        from . import flatten
        act(m, "Flatten Multi-Camera…", lambda: flatten.command(self))
        act(m, "Make Subsequence", lambda: s.make_subsequence(), "Shift+U")
        m.addSeparator()
        act(m, "Remove Attributes…", self.remove_attributes_dialog)
        act(m, "Audio Gain…", self.audio_gain_dialog, "G")
        from . import clip_tools
        act(m, "Synchronize…", lambda: clip_tools.sync_dialog(self))
        act(m, "Merge Clips…", lambda: clip_tools.sync_dialog(self, self.active_project()))
        act(m, "Create Multi-Camera Source Sequence…", lambda: clip_tools.sync_dialog(self,self.active_project(),True))
        for option in ("Audio Channels", "Interpret Footage", "Field Options", "Make Offline"):
            act(m, option + "…", lambda checked=False, opt=option: clip_tools.modify(self, opt))
        from .track_matte import configure as configure_matte
        act(m, "Track Matte Key…", lambda: configure_matte(self))
        from . import cfr
        act(m, "Create CFR Copy…", lambda: cfr.command(self))
        act(m, "Scene Edit Detection…", self.scene_detection_dialog)
        vo = m.addMenu("Video Options")
        act(vo, "Frame Hold Options…", self.frame_hold_dialog)
        act(vo, "Add Frame Hold", lambda: s.add_frame_hold())
        act(vo, "Insert Frame Hold Segment", lambda: s.insert_frame_hold())
        act(vo, "Scale to Frame Size", lambda: s.set_clip_flag(
            "fit", not all(c.fit for c in s.selected_clips()), kinds=("video", "image")))
        act(vo, "Set to Frame Size", lambda: s.set_to_frame_size())

        m = mb.addMenu("&Sequence")
        audio_menu = m.addMenu("Stereo Audition")
        for key, title in (("enabled","Play Audio While Shuttling"),("scrub","Play Audio While Scrubbing"),
                           ("pitch","Maintain Pitch While Shuttling")):
            def toggle(on, name=key):
                self.audition.stop()
                setattr(self.audition,name,on)
                self.settings.setValue("audition/"+name,on)
                if self.playing and self.shuttle != 1:
                    self.audition.start(self.shuttle)
                elif self.source.playing and self.source.rate != 1:
                    self.audition.start(self.source.rate, self.source)
            on = self.settings.value("audition/"+key, key in ("enabled", "pitch"), type=bool)
            setattr(self.audition,key,on)
            act(audio_menu,title,toggle,checkable=True,checked=on)
        act(m, "New Sequence", lambda: s.new_sequence(bin_name=self.active_project().cur_bin), "Ctrl+N")
        act(m, "Rename Sequence…", lambda: self.timeline_panel.rename_sequence(s.project.seq_id))
        act(m, "Delete Sequence", lambda: s.delete_sequence(s.project.seq_id))
        from .surround import routing
        act(m, "5.1 Routing…", lambda: routing(self))
        act(m, "Sequence Settings…", lambda: self.sequence_settings(s.project.seq_id))
        act(m, "Close Sequence Tab", lambda: s.close_tab(s.project.seq_id))
        act(m, "Automate To Sequence…", lambda: self.active_project().automate())
        m.addSeparator()
        from .panels.render_preview import render_range, delete_previews
        self.render_effects = act(m, "Render Effects In to Out", lambda: render_range(self, effects=True),
                                  ["Return", "Enter"])
        # Inline editors (Mix, timecode, rename) own Return while editing.
        self.render_effects.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        for widget in (self.timeline_panel, self.timeline, self.program, self.program.view):
            widget.addAction(self.render_effects)
        act(m, "Render In to Out", lambda: render_range(self))
        act(m, "Render Export Previews", lambda: render_range(self, full=True))
        act(m, "Render Selection", lambda: render_range(self, selection=True))
        act(m, "Delete Render Files", lambda: delete_previews(self))
        act(m, "Delete In to Out Render Files", lambda: delete_previews(self, marked=True))
        self.play_after_render = act(m, "Play After Rendering",
                                     lambda checked: self.settings.setValue("play_after_render", checked),
                                     checkable=True, checked=self.settings.value("play_after_render", True, type=bool))
        m.addSeparator()
        act(m, "Add Edit", lambda: s.razor(s.playhead), "Ctrl+K")
        act(m, "Add Edit to All Tracks", lambda: s.razor(s.playhead, all_tracks=True), "Ctrl+Shift+K")
        trim = act(m, "Trim Mode", self.trim.toggle, "Shift+T")
        trim.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.timeline_panel.addAction(trim)
        self.program.addAction(trim)
        act(m, "Ripple Trim Previous Edit to Playhead", lambda: s.ripple_trim("prev"), "Q")
        act(m, "Ripple Trim Next Edit to Playhead", lambda: s.ripple_trim("next"), "W")
        act(m, "Trim Previous Edit to Playhead", lambda: s.ripple_trim("prev", ripple=False), "Ctrl+Alt+Q")
        act(m, "Trim Next Edit to Playhead", lambda: s.ripple_trim("next", ripple=False), "Ctrl+Alt+W")
        m.addSeparator()
        act(m, "Match Frame", lambda: self.match_frame(), "F")
        act(m, "Insert", lambda: self.source.send("insert"), ",")
        act(m, "Overwrite", lambda: self.source.send("overwrite"), ".")
        act(m, "Lift", self.lift, ";")
        act(m, "Extract", self.extract, "'")
        m.addSeparator()
        act(m, "Mark In", lambda: self.mark("in"), "I")
        act(m, "Mark Out", lambda: self.mark("out"), "O")
        act(m, "Go to In", lambda: self.goto_mark("in"), "Shift+I")
        act(m, "Go to Out", lambda: self.goto_mark("out"), "Shift+O")
        act(m, "Clear In and Out", self.clear_marks, "Ctrl+Shift+X")
        m.addSeparator()
        self.snap_action = act(m, "Snap in Timeline", self._toggle_snap, "S", checkable=True, checked=True)
        self.link_action = act(m, "Linked Selection", lambda v: s.set_linked_selection(v), checkable=True,
                               checked=s.linked_selection)
        s.linkedSelectionChanged.connect(self.link_action.setChecked)
        act(m, "Add Video Track", lambda: self.add_track("video"))
        act(m, "Add Audio Track", lambda: self.add_track("audio"))
        act(m, "Add Caption Track", lambda: self.add_track("caption"))

        m = mb.addMenu("&Markers")
        act(m, "Add Marker", self.add_or_edit_marker, "M")
        act(m, "Edit Marker…", self.edit_marker_here)
        act(m, "Go to Next Marker", lambda: self.jump_marker(1), "Shift+M")
        act(m, "Go to Previous Marker", lambda: self.jump_marker(-1), "Ctrl+Shift+M")
        act(m, "Clear Selected Marker", self.remove_marker)
        act(m, "Clear All Markers", self.clear_markers)
        m.addSeparator()
        act(m, "Markers Panel", lambda: self.show_panel("markers"))

        m = mb.addMenu("&Graphics")
        act(m, "New Text Layer", lambda: self.new_item("text"), "Ctrl+T")
        act(m, "Rectangle", lambda: self.new_item("rect"))
        act(m, "Ellipse", lambda: self.new_item("ellipse"))

        m = mb.addMenu("&View")
        act(m, "Play / Stop", lambda: self._transport_target().toggle_play(), "Space")
        from .jkl import JKL
        self.jkl = JKL(self)
        for text, key in (("Shuttle Left (J)", "J"), ("Shuttle Stop (K)", "K"), ("Shuttle Right (L)", "L")):
            # one press = one command: holding L does not keep doubling the speed (K + L held = slow play)
            act(m, text, lambda _=False, k=key: self.jkl.press(k), key).setAutoRepeat(False)
        act(m, "Step Back 1 Frame", lambda: self._transport_target().step(-1), "Left")
        act(m, "Step Forward 1 Frame", lambda: self._transport_target().step(1), "Right")
        act(m, "Step Back 5 Frames", lambda: self._transport_target().step(-5), "Shift+Left")
        act(m, "Step Forward 5 Frames", lambda: self._transport_target().step(5), "Shift+Right")
        act(m, "Go to Previous Edit Point", lambda: self.jump_edit(-1), "Up")
        act(m, "Go to Next Edit Point", lambda: self.jump_edit(1), "Down")
        act(m, "Go to Start", lambda: self.source.cue(0) if self._source_has_focus() else self.seek(0), "Home")
        act(m, "Go to End", lambda: self.source.cue(self.source._dur()) if self._source_has_focus() else self.seek(s.project.duration()), "End")
        m.addSeparator()
        act(m, "Zoom In", lambda: self.timeline.set_zoom(self.timeline.pps * 1.4), ["=", "+"])
        act(m, "Zoom Out", lambda: self.timeline.set_zoom(self.timeline.pps / 1.4), "-")
        act(m, "Zoom to Sequence", self.timeline.zoom_fit, "\\")
        act(m, "Maximize / Restore Panel", self.toggle_maximize, "`")
        act(m, "Maximize / Restore Active Panel", lambda: self.toggle_maximize(self.chrome.active), "Shift+`")
        act(m, "Full Screen", self.toggle_fullscreen, "Ctrl+`")
        m.addSeparator()
        self.tool_actions = {}
        for key, tip, sc in TOOLS:          # window-wide tool keys (editable in Keyboard Shortcuts)
            a = QAction(tip.split("\n")[0].split(" (")[0], self)
            if sc:
                a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _, k=key: s.set_tool(k))
            self.addAction(a)
            self.tool_actions[key] = a

        m = mb.addMenu("&Window")
        wm = m.addMenu("Workspace")
        for i, name in enumerate(WORKSPACES):
            act(wm, name, lambda _, n=name: self.set_workspace(n), f"Alt+Shift+{i + 1}")
        wm.addSeparator()
        act(wm, "Reset to Saved Layout",
            lambda: self.set_workspace(self.settings.value("workspace", "Editing"), reset=True), "Alt+Shift+0")
        act(wm, "Save Changes to this Workspace", self.save_layout)
        act(wm, "Save as New Workspace…", lambda: self.save_as_workspace())
        custom = wm.addMenu("Custom Workspaces")
        def custom_menu():
            custom.clear()
            for name in self.custom_names():
                custom.addAction(name, lambda checked=False,n=name:self.set_workspace(n))
            custom.addSeparator()
            custom.addAction("Delete Current Workspace…",self.delete_workspace).setEnabled(
                self.settings.value("workspace") in self.custom_names())
        custom.aboutToShow.connect(custom_menu)
        act(wm, "Restore Default Layout", self.factory_layout)
        m.addSeparator()
        panel_keys = {"project": "Shift+1", "source": "Shift+2", "timeline": "Shift+3",
                      "program": "Shift+4", "effect_controls": "Shift+5", "mixer": "Shift+6",
                      "effects": "Shift+7"}
        for key, d in self.docks.items():
            act(m, d._base_title, lambda _, k=key: self.show_panel(k), panel_keys.get(key))

        m = mb.addMenu("&Help")
        act(m, "Keyboard Shortcuts", self.show_shortcuts, "F1")
        # every command above (and the tools) can be re-keyed; the user's keys are applied now
        self.shortcut_reg = shortcuts.Registry()
        for a in mb.actions():
            if a.menu() is not None:
                self.shortcut_reg.add_menu(a.menu(), a.text().replace("&", "") + "/")
        for key, a in self.tool_actions.items():
            self.shortcut_reg.add(f"Tools/{a.text()}", a, f"Tools › {a.text()}")
        self.shortcut_reg.load()
        self.panel_keys = shortcuts.PanelKeys(self)
        act(m, "About AstroCut", lambda: QMessageBox.about(
            self, "AstroCut", "AstroCut – non-linear video editor.\nPython + PyQt6 + FFmpeg."))

    def _toggle_snap(self, v=None):
        self.s.snapping = self.snap_action.isChecked()
        self.timeline_panel.btn_snap.setChecked(self.s.snapping)
        self.timeline._refresh_razor()

    def _fill_recent(self):
        self.recent_menu.clear()
        for e in recent.load()[:10]:
            p = e["path"]
            a = self.recent_menu.addAction(("📌 " if e.get("pinned") else "") + p,
                                           lambda p=p: self.open_project(p))
            a.setEnabled(os.path.exists(p))

    def _project_meta(self) -> dict:
        pr = self.s.project
        return {"duration": pr.duration(), "width": pr.width, "height": pr.height, "fps": pr.fps}

    def _add_recent(self, p, thumb=False):
        meta = self._project_meta()
        if thumb:
            meta["thumb"] = self._save_thumbnail(p)
        recent.touch(p, **meta)
        self._fill_recent()

    def _save_thumbnail(self, path) -> str:
        """Render a 320 px frame (at the playhead, or 1 s in) into the thumbnail cache."""
        pr = self.s.project
        out = recent.thumb_path(path)
        if not pr.clips:
            if os.path.exists(out):
                os.remove(out)
            return ""
        dur = pr.duration()
        t = self.s.playhead if 0 < self.s.playhead < dur else min(1.0, dur / 2)
        W = 320
        H = max(2, int(W * pr.height / max(1, pr.width)) // 2 * 2)
        if H > 320:
            H = 320
            W = max(2, int(H * pr.width / max(1, pr.height)) // 2 * 2)
        try:
            img, _ = self.renderer.render(pr, t, W, H)
            return out if img.save(out, "PNG") else ""
        except Exception:
            return ""

    def _request_seek_proxies(self):
        pr = self.s.project
        for c in pr.clips:
            m = pr.media.get(c.path) if c.kind == "video" else None
            if m is not None:
                self.assets.request_seek_proxy(m)

    # ================================================================ tín hiệu
    def _connect(self):
        s = self.s
        for sig in (s.changed, s.projectReset, s.sequencesChanged):
            sig.connect(self.previews.invalidate)
        s.changed.connect(self._on_changed)
        self._timeline_views = {}
        s.projectOpened.connect(self._timeline_views.clear)
        self._tab_switch = False
        s.sequenceLeaving.connect(self._leave_sequence)
        s.sequenceEntered.connect(self._restore_timeline)
        s.projectReset.connect(self._on_reset)
        for sig in (s.changed, s.structureChanged, s.projectReset):
            sig.connect(self._seek_timer.start)
        s.sequencesChanged.connect(self._update_title)
        s.playheadChanged.connect(self._on_playhead)
        s.selectionChanged.connect(self.request_render)
        s.selectionChanged.connect(lambda: self.show_effect_controls() if self.s.primary() is not None else None)
        self.timeline.pressed.connect(self.show_effect_controls)
        s.message.connect(lambda m, ms: self.statusBar().showMessage(m, ms))
        s.mediaAdded.connect(lambda m: self.timeline.update())
        self._timeline_assets_pending = False
        self.assets.updated.connect(self._timeline_asset_ready)
        self.assets.proxyDone.connect(self._on_proxy)
        self.project_panel.openInSource.connect(self.open_in_source)
        self.project_panel.duplicateRequested.connect(self.duplicate_sequences)
        self.timeline_panel.duplicateRequested.connect(self.duplicate_sequences)
        self.project_panel.importRequested.connect(self.import_dialog)
        self.project_panel.newItem.connect(self.new_item)
        self.source.insertRequested.connect(self._source_insert)
        self.source.openRequested.connect(self.open_in_source)
        self.timeline.clipDoubleClicked.connect(self._clip_dbl)
        self.timeline.requestSpeedDialog.connect(self.speed_dialog)
        self.timeline.viewChanged.connect(self.timeline_panel.sync_scroll)
        self.program.view.transformEdited.connect(lambda: self.s.live())
        self.program.view.transformDone.connect(self.s.commit)
        self.s.graphicSelected.connect(lambda *_: self.program.view.update())
        self.program.compareChanged.connect(self.request_render)
        self.voice = VoiceOver(self)
        def recording_changed(*_):
            self.program.view.recording = self.voice.recording
            self.program.view.update()
            self.timeline.update()
        self.voice.stateChanged.connect(recording_changed)
        self.ref_frame = None
        self.lumetri.reference_time = lambda: self.program.ref_t if self.program.view.compare else None
        self.lumetri.ref_provider = lambda: self.ref_frame if self.program.view.compare else None
        self.lumetri.btn_compare.clicked.connect(self.program.toggle_compare)
        self.program.view.typeClick.connect(self._type_click)
        self.program.view.shapeDrawn.connect(self._shape_drawn)
        self.program.view.maskDrawn.connect(self._mask_drawn)
        self.program.quality.currentIndexChanged.connect(lambda _: self.request_render())
        self.program.paused_quality.currentIndexChanged.connect(lambda _: self.request_render())
        self.program.zoom.currentIndexChanged.connect(lambda _: self.request_render())
        self.program.proxy.toggled.connect(self._toggle_proxy)
        self.source.loaded.connect(lambda _: self.update_panel_titles())
        self.effects.applyRequested.connect(self.apply_effect)
        self.effects.message.connect(lambda m, ms: self.statusBar().showMessage(m, ms))
        self.graphics_panel.newGraphic.connect(self.new_item)
        self.captions.importSrt.connect(self.import_srt)
        self.captions.exportSrt.connect(self.export_srt)
        self.captions.transcribe.connect(lambda: self.transcribe("captions"))
        self.text_panel.transcribe.connect(lambda: self.transcribe("text"))
        self.queue.status.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.queue.exported.connect(self._exported)
        for d in self.docks.values():
            for signal in (d.visibilityChanged, d.dockLocationChanged, d.topLevelChanged):
                signal.connect(lambda _: self._titles_timer.start(0))

    def _time_format(self, mode):
        pr = self.s.project
        if mode != pr.clock.mode:
            pr.settings["display_format"] = mode
            self.s.commit(label="Change Display Format")
            self.s.sequencesChanged.emit()

    def _sync_timecode(self):
        pr, t = self.s.project, self.s.playhead
        clock, duration = pr.clock, pr.duration()
        if not self._dragging() and not self._release_seek:
            self.program.tc.display(clock, t)
        self.timeline_panel.tc.display(clock, t)
        self.program.dur.setText(clock.show(range_duration(duration, pr.in_point, pr.out_point), duration=True))
        self.program.scrub.set_state(duration, t, pr.in_point, pr.out_point, pr.markers, clock.fps)

    def _on_reset(self):
        self.source.seeks.cancel()
        self._sync_timecode()
        self.stop()
        self._drop_idle_gpu()
        pr = self.s.project
        from .video_format import par
        self.program.view.aspect = pr.width * float(par(pr)) / pr.height
        self.timeline.update_height()
        self.timeline_panel.sync_scroll()
        if self.s.restoring:     # undo / redo: keep the open decoders and the timeline view as they are
            self._update_title()
            self.request_render()
            return
        self.timeline.close_waves()
        self.renderer.clear()
        self._resolve_gpu()
        switched, self._tab_switch = self._tab_switch, False
        if self.gpu_preview_enabled and pr.clips and not self.s.offline:
            if switched:
                # Wait until the destination playhead is restored and any
                # rapid intervening tab changes have cancelled their timers.
                self._gpu_prime_timer.start(80)
            else:
                self._prime_gpu(opening=True)
        token = self._pending_fit = object()
        if pr.clips and not self.sequence_panes.other:
            def fit():
                if self._pending_fit is token:
                    self.timeline.zoom_fit()
            QTimer.singleShot(0, fit)
        self._update_title()
        self.request_render()

    def _on_changed(self):
        if self.source.media:
            media = self.s.project.media.get(self.source.media.path)
            if media and media is not self.source.media:
                self.source.media = media
            self.source.scrub.markers = media.markers if media else []
            self.source.scrub.update()
        self._sync_timecode()
        if self.playing and self._live_on:
            # fader / pan / automation / mute / solo are heard at once; only a changed stem stops playback
            if self._live_checked != self.s.audio_version:
                self._live_checked = self.s.audio_version
                if not self.live.valid(self.s.project):
                    self.stop()
        elif self.playing and self._use_audio and self.mixed_version != self.s.audio_version:
            self.stop()             # the pre-mixed preview audio is out of date (silent playback goes on)
        self._update_title()
        self.request_render()

    def _timeline_asset_ready(self, path):
        # Decoding each thumbnail or waveform can invalidate hundreds of
        # unrelated clips. Coalesce those background refreshes until Stop.
        if (self.playing or self._prime_wait) and self.s.project.clock.fps >= 50 and len(self.s.project.clips) >= 100:
            self._timeline_assets_pending = True
        else:
            self.timeline.update()

    def _on_playhead(self, t):
        self._sync_timecode()
        if not self.playing:
            self.timeline.ensure_visible(t)
            # Mouse events can outpace decoding indefinitely. Finish the current
            # sample, then jump directly to the newest cursor position.
            if (self._dragging() and self._seeks.active and not self._release_seek
                    and getattr(self, "_drag_seek_serial", None) == self._seeks.serial):
                return
        if not getattr(self, "_rendering_tick", False):
            self._pending_direct = not self.playing and t != self._paused_t
            self.request_render()

    def _dragging(self):
        return (self.program.scrub.drag == "seek" or
                (self.timeline._drag or {}).get("mode") == "playhead")

    def _finish_seek(self):
        self._settle.stop()
        self._release_seek = True
        # The last drag may still be decoding the exact master we need.
        # Preserve it until the queued render can compare actual targets.
        if self._seeks.active and not self._dragging():
            if self._seeks.batch:
                # The playhead is in sequence time. Only cancel after comparing
                # the actual media targets, including offsets, speed and proxies.
                targets = self.renderer.seek_targets(self.s.project, self.s.playhead, False)
                if tuple(targets) != self._seeks.batch:
                    self._seeks.cancel()
            if not self._render_timer.isActive():
                self._render_timer.start()
        else:
            self.request_render()

    def request_render(self):
        self._seeks.cancel()
        if self._prime_wait and not self._mix_cancelled and not self.playing:
            return
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _update_title(self):
        name = os.path.basename(self.s.path) if self.s.path else "Untitled"
        self.setWindowTitle(f"{'*' if self.s.dirty else ''}{name} — AstroCut")
        self.update_panel_titles()

    # ================================================================ dự án
    def _confirm_discard(self) -> bool:
        if not self.s.dirty or not self.s.project.clips:
            return True
        r = QMessageBox.question(self, "AstroCut", "The project has unsaved changes. Save before closing?",
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                 QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save_project()
        return r == QMessageBox.StandardButton.Discard

    def _tab_key(self, path):
        import hashlib
        return "sequenceTabs/" + hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode()).hexdigest()

    def _leave_sequence(self):
        self._capture_timeline()
        self._tab_switch = True
        self._seeks.cancel()

    def _capture_timeline(self):
        c = self.timeline
        self._timeline_views[self.s.project.seq_id] = (c.pps, c.offset, self.s.playhead)
        panes = self.sequence_panes
        if panes.other:
            c = panes.shadow.canvas
            self._timeline_views[panes.other] = (c.pps, c.offset, panes.shadow.s.playhead)

    def _load_timeline_views(self, path):
        import json
        import math
        try:
            views = json.loads(self.settings.value("timeline/" + self._tab_key(path), "{}"))
        except (TypeError, ValueError):
            return
        if not isinstance(views, dict):
            return
        for sid in self.s.project.sequence_ids():
            try:
                zoom, left, head = map(float, views[sid])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if zoom > 0 and all(math.isfinite(v) and v >= 0 for v in (zoom, left, head)):
                self._timeline_views[sid] = (zoom, left, head)
                self.s._playheads[sid] = head
        self._restore_timeline()

    def _restore_timeline(self):
        pr = self.s.project
        view = self._timeline_views.get(pr.seq_id)
        if view is None or self.sequence_panes.other:
            return
        self._pending_fit = None
        zoom, left, head = view
        # Seeking scrolls the canvas. Apply the independent viewport last.
        self.s.set_playhead(min(head, pr.duration()))
        c = self.timeline
        c.pps = c.bounded_zoom(zoom)
        c.offset = max(0., min(left, c.zoom_extent() - c.visible_seconds()))
        c.viewChanged.emit()

    def _remember_tabs(self):
        if self.s.path:
            import json
            self._capture_timeline()
            views = {sid: self._timeline_views[sid] for sid in self.s.project.sequence_ids()
                     if sid in self._timeline_views}
            self.settings.setValue("timeline/" + self._tab_key(self.s.path), json.dumps(views))
            self.settings.setValue(self._tab_key(self.s.path), json.dumps(
                [self.s.project.seq_id, self.sequence_panes.open_ids(), list(self.s.closed_tabs)]))

    def new_project(self):
        if self._confirm_discard():
            self._remember_tabs()
            self.stop()
            self.s.reset(Project(), None)

    def open_project(self, path=None, load_from=None, confirm=True) -> bool:
        """Open a project. load_from: read the contents from another file (autosave recovery)."""
        if confirm and not self._confirm_discard():
            return False
        if not path and not load_from:
            path, _ = QFileDialog.getOpenFileName(self, "Open Project", self.settings.value("last_dir", ""),
                                                  PROJECT_FILTER)
        if not path and not load_from:
            return False
        try:
            pr = Project.load(load_from or path)
        except Exception as ex:
            QMessageBox.critical(self, "Error", f"Could not open project:\n{ex}")
            return False
        self.stop()
        # Overlap short stems with history, panels and thumbnail setup. The
        # worker gets a snapshot. It cannot start transport or touch UI state.
        if not load_from:
            self._prime_stems(pr)
            self._resolve_gpu()
            if self._priming and self.gpu_preview_enabled:
                self.live.prime_output()
            if self._priming and self.isVisible() and self.windowHandle() and not self.windowHandle().isExposed():
                # Finish initial dock geometry before resetting a large edit.
                # Otherwise pending viewport resizes can repaint all clips
                # again after the first transport tick.
                QApplication.sendPostedEvents(None, QEvent.Type.PolishRequest)
                QApplication.sendPostedEvents(self, QEvent.Type.LayoutRequest)
                if self._settle_layout.isActive():
                    self._settle_layout.stop()
                    self._finish_workspace()
        self._remember_tabs()
        order, closed = [], []
        if path and not load_from:
            import json
            try:
                current, order, closed = json.loads(self.settings.value(self._tab_key(path), "null"))
                if current in pr.sequence_ids() and current != pr.seq_id:
                    pr.switch(current)
            except (ValueError, TypeError):
                order, closed = [], []
        self.s.reset(pr, path)
        self.sequence_panes.order = [sid for sid in order if sid in pr.sequence_ids()]
        self.s.closed_tabs = (set(closed) & set(pr.sequence_ids())) - {pr.seq_id}
        self.s.sequencesChanged.emit()
        if path and not load_from:
            self._load_timeline_views(path)
        self._opening_edit = True
        if path:
            self.settings.setValue("last_dir", os.path.dirname(path))
            self._add_recent(path)
        if load_from:
            self.s.dirty = True
            self._update_title()
            self.statusBar().showMessage("Recovered from autosave — save to keep these changes.", 8000)
        if not load_from:
            from .panels.delivery import preflight
            fonts=[msg for msg in preflight(pr) if msg.startswith("Missing font")]
            if fonts:
                self.statusBar().showMessage("   •   ".join(fonts),12000)
        if self.s.offline:      # Media Offline: list what is missing and how to fix it
            QTimer.singleShot(0, lambda: self.link_media(None, on_open=True))
        return True

    # ================================================================ media offline
    def refresh_media(self):
        """Force a new LUT read even if an external editor preserved file timestamps."""
        from .lut_refs import refresh
        self._drop_idle_gpu()
        refresh()
        self.renderer.clear()
        self.program.cameras.invalidate()
        self.previews.refresh(True)
        self.timeline.update()
        self.request_render()
        self.poll_offline()

    def poll_offline(self):
        """Files deleted / moved / renamed while the project is open go offline (and come back if returned)."""
        if not self.isVisible():
            return
        if not self.playing:
            self.renderer.close_idle()        # don't keep files locked that are not being shown
        replaced = self.assets.changed_sources(self.s.project.media)
        if replaced:
            self.s.audio_version += 1
            self.program.cameras.invalidate()
            self.project_panel.rebuild()
        if replaced or self.previews.changed_files():
            from .lut_refs import refresh
            refresh()
            self.previews.invalidate()
            self.renderer.clear()
            self.timeline.update()
            self.request_render()
        gone = self.s.check_offline()
        if gone:
            more = f" (and {len(gone) - 1} more)" if len(gone) > 1 else ""
            self.statusBar().showMessage(self.s.offline_text(gone[0]) + more, 10000)
            self.renderer.clear()
            self.request_render()

    def link_media(self, paths=None, on_open=False):
        """The Link Media dialog for the given offline files (None = all of them)."""
        from .panels.link_media import LinkMediaDialog
        self.s.check_offline()
        if not self.s.offline:
            return None
        d = LinkMediaDialog(self, paths, on_open)
        hook = getattr(self, "_link_hook", None)      # tests drive the dialog instead of exec()
        if hook is not None:
            hook(d)
        else:
            d.exec()
        self.request_render()
        return d

    def _link_media_menu(self):
        if self.link_media() is None:
            self.statusBar().showMessage("All media is online — nothing to link.", 4000)

    def remove_missing(self, paths):
        from .panels.link_media import confirm_remove
        paths = [p for p in paths if self.s.is_offline(p)]
        if paths and confirm_remove(self, self.s, paths):
            self.s.remove_media(paths)

    def match_frame(self, clip=None):
        c = clip if clip is not None else self.s.match_target()
        t = self.s.playhead
        if c is None or not c.start <= t < c.end:
            self.statusBar().showMessage("Match Frame: move the playhead over media on a targeted track.", 4000)
            return False
        m = self.s.project.media.get(c.path)
        if m is None or self.s.is_offline(c.path):
            self.statusBar().showMessage("Match Frame: source media is offline.", 4000)
            return False
        self.stop()
        if c.kind == "image":
            a, b, at = -1., -1., 0.
        else:
            at = self.renderer.source_time(self.s.project, c, t)
            if c.kind == "video":
                # Same frame index as the decoder, including reverse and fractional speeds.
                fps = m.fps or 30.
                at = int(at * fps + 1e-4) / fps
            a = c.hold if c.hold >= 0 else c.in_point
            span = (1 / (m.fps or 30.) if c.hold >= 0 else
                    c.source_duration if c.reverse else c.remap_offset(c.duration) * c.speed)
            b = min(m.duration, a + span)
        if self.source.media is m:
            self.source.stop()
            self.source.in_pt, self.source.out_pt = a, b
            self.source.seek(at)
        else:
            self.open_in_source(c.path, a, b, at)
        if c.kind == "audio":
            self.source.stream.setCurrentIndex(c.stream)
        self.show_panel("source")
        return True

    def replace_menu(self, menu, clip=None):
        sub = menu.addMenu("Replace With Clip")
        from .replacement import command
        menu.addAction("Render and Replace…", lambda: command(self, clip, False))
        menu.addAction("Restore Unrendered", lambda: command(self, clip, True))
        for mode, title in (("source", "From Source Monitor"),
                            ("match", "From Source Monitor, Match Frame"),
                            ("bin", "From Bin")):
            sub.addAction(title, lambda checked=False, mode=mode: self.replace_edit(mode, clip))

    def replace_edit(self, mode, clip=None, dropped=None):
        if dropped is not None:
            path, start, end, part = dropped
            clips = self.s.project.linked(clip) if self.s.linked_selection else [clip]
            if part:
                clips = [c for c in clips if (c.kind == "audio") == (part == "a")]
            limit = end if end > 0 and mode == "bin" else None
        else:
            clips = self.s.selected_clips()
            if clip and clip not in clips:
                clips = self.s.project.linked(clip) if self.s.linked_selection else [clip]
            limit = None
            if mode == "bin":
                paths = self.project_panel.selected_paths()
                if len(paths) != 1:
                    self.statusBar().showMessage("Select one media item or subclip in the Project panel.", 4000)
                    return False
                path, start = paths[0], 0.
                sc = self.s.project.subclip(path) if path.startswith("sub:") else None
                if sc:
                    path, start, limit = sc["path"], sc["in"], sc["out"]
            else:
                path = self.source.media.path if self.source.media else ""
                start = max(0., self.source.in_pt)
        if mode == "match" and (not self.source.media or path != self.source.media.path):
            self.statusBar().showMessage("Drag from the Source Monitor to match playheads.", 4000)
            return False
        if any(self.tracking(c.id) or any(self.stabilizing(c.id, fx["id"]) for fx in c.effects) for c in clips):
            self.statusBar().showMessage("Wait for clip analysis to finish before replacing.", 4000)
            return False
        self.stop()
        self.source.stop()
        ok = self.s.replace_edit(clips, path, start, self.source.t if mode == "match" else None, limit)
        if ok and dropped is not None:
            self.s.select([c.id for c in clips], linked=False, grouped=False)
        return ok

    def replace_footage(self, key: str | None = None) -> bool:
        """Replace Footage (Project panel right-click, Clip menu): choose another file for a Project item;
        every clip and subclip using it follows. `key` = media path or "sub:<id>" (None = the selected
        clip's media). Tests set `_replace_hook(old_path) -> new path` instead of the file dialog."""
        if key is None:
            c = next((self.s.project.clip(i) for i in self.s.selected), None)
            key = c.path if c is not None and c.kind in ("video", "audio", "image") else ""
        if key and key.startswith("sub:"):
            sc = self.s.project.subclip(key)
            key = sc["path"] if sc else ""
        m = self.s.project.media.get(key) if key else None
        if m is None:
            self.statusBar().showMessage("Replace Footage: select a clip or a Project item of a media file.", 4000)
            return False
        hook = getattr(self, "_replace_hook", None)
        if hook is not None:
            new = hook(key)
        else:
            start = os.path.dirname(key) if os.path.isdir(os.path.dirname(key)) else self.project_panel.last_folder()
            new, _ = QFileDialog.getOpenFileName(self, f"Replace Footage: {m.display}", start, MEDIA_FILTER)
        if not new:
            return False
        ok = self.s.replace_footage(key, new)
        if ok:
            self.renderer.clear()
            self.request_render()
            self.statusBar().showMessage(f"Replaced {os.path.basename(key)} with {os.path.basename(new)}.", 5000)
        return ok

    def offline_in_sequence(self) -> list:
        def visit(pr, seen):
            for c in pr.clips:
                if not c.enabled:
                    continue
                if c.path and c.kind in ("video", "audio", "image") and self.s.is_offline(c.path):
                    yield c
                if c.seq_ref and c.seq_ref not in seen:
                    seen.add(c.seq_ref)
                    sub = pr.nest_project(c)
                    if sub:
                        yield from visit(sub, seen)
        return list(visit(self.s.project, set()))

    def start_with_media(self, paths, place=True):
        """Import media into the current project, optionally laying it out on the timeline in order."""
        paths = [p for p in paths if os.path.isfile(p)]
        if not paths:
            return 0
        n = self.s.import_files(paths)
        if place:
            t = 0.0
            for p in paths:
                made = self.s.place_media(p, t)
                if made:
                    t = max(c.end for c in made)
            self.s.structure()
            self.s.commit()
        return n

    def back_to_start(self):
        self.voice.stop()
        if self.queue.busy():
            QMessageBox.information(self, "AstroCut", "Wait for the export queue to finish first.")
            return
        if not self._confirm_discard():
            return
        self.stop()
        self.player.setSource(QUrl())
        self.source.player.setSource(QUrl())
        self._remember_tabs()
        self.s.reset(Project(), None)
        self.hide()
        self.backToStart.emit()

    def project_manager(self):
        from .panels.project_manager import ProjectManager
        dialog = ProjectManager(self.s.project, self.s.path, self)
        dialog.exec()
        dialog.deleteLater()

    def _save_conflict(self,path):
        box = QMessageBox(self)
        box.setWindowTitle("Project Changed on Disk")
        box.setText("The project was modified or removed outside AstroCut.")
        box.setInformativeText(path)
        copy = box.addButton("Save As…", QMessageBox.ButtonRole.ActionRole)
        overwrite = box.addButton("Overwrite", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(copy)
        box.exec()
        return "overwrite" if box.clickedButton() is overwrite else "copy" if box.clickedButton() is copy else "cancel"

    def save_project(self, save_as=False) -> bool:
        path = self.s.path
        if save_as or not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save Project", self.settings.value("last_dir", ""),
                                                  PROJECT_FILTER)
            if not path:
                return False
            if not path.lower().endswith(".hcproj"):
                path += ".hcproj"
                if os.path.exists(path) and QMessageBox.question(
                        self,"Save Project",f"Replace {path}?",defaultButton=QMessageBox.StandardButton.No
                ) != QMessageBox.StandardButton.Yes:
                    return False
        try:
            from .recovery import revision
            current = revision(path)
            same = self.s.path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.s.path))
            if same and current != self.s.saved_revision:
                choice = self._save_conflict(path)
                if choice == "copy":
                    return self.save_project(True)
                if choice != "overwrite":
                    return False
            self.s.saved_revision = self.s.project.save(path, expected=current)
        except Exception as ex:
            QMessageBox.critical(self, "Error", f"Could not save:\n{ex}")
            return False
        self.previews.saved_as(path)
        self._remember_tabs()
        self.s.dirty = False
        self.settings.setValue("last_dir", os.path.dirname(path))
        self._add_recent(path, thumb=True)
        try:
            from .recovery import clear_latest
            self._wait_autosave()
            clear_latest(path)
        except OSError:
            pass
        self._update_title()
        self.statusBar().showMessage(f"Saved {path}", 4000)
        return True

    def _wait_autosave(self):
        if self._writer:
            self._writer.wait()

    def _autosave(self, background=False):
        from .recovery import Writer
        if not self.s.dirty or (self._writer and self._writer.isRunning()):
            return
        try:
            job = Writer(self.s, self.settings.value("auto_versions", 20, type=int))
            self._writer = job
            def report():
                if job.error:
                    self.statusBar().showMessage("Auto Save failed: " + job.error, 15000)
            if background:
                job.finished.connect(report)
                job.start()
            else:
                job.run()
                report()
        except Exception as exc:
            self.statusBar().showMessage("Auto Save failed: " + str(exc), 15000)

    def project_settings(self):
        self.sequence_settings(self.s.project.seq_id)

    def _run_dialog(self, dlg) -> bool:
        """exec() a dialog; tests set `_seq_dialog_hook(dlg)` to fill and accept / reject it instead."""
        hook = getattr(self, "_seq_dialog_hook", None)
        if hook is not None:
            hook(dlg)
            return dlg.result() == QDialog.DialogCode.Accepted
        return bool(dlg.exec())

    def duplicate_sequences(self, ids=None):
        """Project Duplicate keeps the current edit open and reveals the new items."""
        panel = self.active_project()
        if ids is None:
            focus = QApplication.focusWidget()
            if focus is panel or (focus and panel.isAncestorOf(focus)):
                keys = panel.selected_keys()
                if not keys or any(not k.startswith("seq:") for k in keys):
                    self.statusBar().showMessage("Select one or more sequences in the Project panel.", 4000)
                    return []
                ids = [k[4:] for k in keys]
            elif focus and self.docks["timeline"].isAncestorOf(focus):
                ids = [self.s.project.seq_id]
            else:
                self.statusBar().showMessage("Select a sequence in Project or activate the Timeline.", 4000)
                return []
        copies = self.s.duplicate_sequences(ids)
        if not copies:
            self.statusBar().showMessage("No sequence to duplicate.", 3000)
            return []
        self.show_panel(panel.bin_dock.objectName() if panel in self.bin_panels else "project")
        panel.select_sequences(copies)
        name = self.s.project.seq_meta(copies[0])["name"]
        self.statusBar().showMessage(f"Created {name}" if len(copies) == 1 else
                                     f"Duplicated {len(copies)} sequences", 3500)
        return copies

    def new_sequence_dialog(self, checked=False, *, panel=None):
        """File > New > Sequence…: the New Sequence dialog (Sequence Presets / Settings / Tracks), starting
        from the open sequence's settings."""
        from .panels.new_sequence import NewSequenceDialog
        panel = panel or self.active_project()
        pr = self.s.project
        dlg = NewSequenceDialog(self, self.s._unique_seq_name("Sequence"), pr.width, pr.height, pr.rate,
                                dict(pr.settings))
        if self._run_dialog(dlg):
            v = dlg.values()
            return self.s.new_sequence(v["name"], v["width"], v["height"], v["fps"], v["settings"], v["tracks"], panel.cur_bin)
        return None

    def sequence_settings(self, sid: str | None = None):
        """Sequence > Sequence Settings…: the Settings tab of the New Sequence dialog for one sequence."""
        from .panels.new_sequence import NewSequenceDialog
        pr = self.s.project
        sid = sid or pr.seq_id
        m, d = pr.seq_meta(sid), pr.seq_data(sid)
        if m is None or d is None:
            return
        st = dict(d.get("settings") or {})
        r = st.get("rate")
        rate = float(r) if r and abs(float(r) - d["fps"]) < 1 else float(d["fps"])
        dlg = NewSequenceDialog(self, m["name"], d["width"], d["height"], rate, st, settings_only=True)
        if self._run_dialog(dlg):
            v = dlg.values()
            self.s.sequence_settings(sid, v["name"], v["width"], v["height"], v["fps"], v["settings"])

    def ask_clip_mismatch(self, m) -> bool:
        """Clip Mismatch Warning: the first clip in an empty sequence has another frame size / rate.
        True = change the sequence to match. "Always ask" off remembers the answer (setting clip_mismatch).
        Tests: `_mismatch_hook(media) -> bool`; with no screen (offscreen) only an untouched sequence changes."""
        from .panels.new_sequence import ClipMismatchDialog, rate_text
        hook = getattr(self, "_mismatch_hook", None)
        if hook is not None:
            return bool(hook(m))
        saved = str(self.settings.value("clip_mismatch", "ask"))
        if saved in ("change", "keep"):
            return saved == "change"
        pr = self.s.project
        if QApplication.platformName() == "offscreen":
            return bool(re.fullmatch(r"Sequence \d+", pr.seq_name))
        dlg = ClipMismatchDialog(self, f"{m.width} x {m.height}, {rate_text(m.fps)} fps",
                                 f"{pr.width} x {pr.height}, {rate_text(pr.rate)} fps")
        dlg.exec()
        change = bool(dlg.change)
        if dlg.change is not None and not dlg.always.isChecked():
            self.settings.setValue("clip_mismatch", "change" if change else "keep")
        return change

    def closeEvent(self, e):
        self.audition.stop()
        if self.preview_job is not None:
            self.preview_job.requestInterruption()
            e.ignore()
            return
        self.trim.leave()
        self.trim.four.restore()
        self.voice.stop()
        if self.queue.busy():
            r = QMessageBox.question(self, "AstroCut", "The export queue is busy. Cancel pending exports and quality checks and quit?")
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.queue.cancel_all()
        if self._confirm_discard():
            self._remember_tabs()
            if hasattr(self, "meter_dialog"):
                self.meter_dialog.shutdown()
            self.stop()
            self._drop_idle_gpu()
            self.timeline.close_waves()
            self._gpu_check_timer.stop()
            self._gpu_check = None
            self._seeks.close()
            self.source.seeks.close()
            self._render_timer.stop()
            self._settle.stop()
            self.autosave.stop()
            self._wait_autosave()
            self.player.setSource(QUrl())
            self._priming = False
            self.live.release()
            self.source.player.setSource(QUrl())
            self.renderer.clear()
            self.program.cameras.shutdown()
            self.assets.shutdown()
            self.previews.close()
            tempfiles.remove(self.tmp, wait=1.0, idle=QApplication.processEvents)   # the player lets go late
            self.save_session_layout()
            e.accept()
        else:
            e.ignore()

    # ================================================================ media
    def _warn_ffmpeg(self):
        QMessageBox.warning(self, "FFmpeg Not Found",
                            "Could not find ffmpeg and ffprobe.\n\nQuick install on Windows (PowerShell):\n"
                            "    winget install Gyan.FFmpeg\nthen restart AstroCut.\n\n"
                            "Or copy ffmpeg.exe and ffprobe.exe into an ffmpeg\\bin folder next to main.py.")

    def import_dialog(self, panel=None):
        panel = panel or self.active_project()
        paths, _ = QFileDialog.getOpenFileNames(self, "Import Media", self.project_panel.last_folder(), MEDIA_FILTER)
        if paths:
            self.settings.setValue("media_dir", os.path.dirname(paths[0]))
            self.s.import_files(paths, bin_name=panel.cur_bin)     # into the open bin

    def _fit_if_first(self, was_empty):
        if was_empty:
            QTimer.singleShot(0, self.timeline.zoom_fit)

    def insert_paths(self, paths, mode, points=None, video=True, audio=True):
        first = next((p for p in paths if not p.startswith(("seq:", "sub:", "syn:"))), None)
        if first is not None:
            self.s.conform_to_media(first, ask=self.ask_clip_mismatch)
        was_empty = not self.s.project.clips
        t = self.s.playhead
        ids = []
        for index, p in enumerate(paths):
            if points is not None:
                if index >= len(points):
                    break
                t = points[index]
            if not video and p.startswith(("seq:", "syn:")):
                continue
            sc = self.s.project.subclip(p) if p.startswith("sub:") else None
            if p.startswith("seq:"):
                c = self.s.place_sequence(p[4:], t, None, mode)
                made = [c] if c else []
            elif p.startswith("syn:"):
                made = self.s.place_synthetic(p[4:], t, None, mode)
            elif sc is not None:
                made = self.s.place_media(sc["path"], t, None, sc["in"], sc["out"], mode=mode, video=video, audio=audio)
            else:
                made = self.s.place_media(p, t, None, mode=mode, video=video, audio=audio)
            if made:
                for clip in made:
                    clip.color_label = self.s.project.item_labels.get(p, clip.color_label)
                t = max(c.end for c in made)
                ids += [c.id for c in made]
        if ids:
            self.s.select(ids, linked=False)
            self.s.structure()
            self._fit_if_first(was_empty)

    def show_effect_controls(self):
        """Working in the timeline brings Effect Controls to the front (it shares a tab group with Source)."""
        d = self.docks.get("effect_controls")
        if d is not None and not d.isHidden():
            d.raise_()
            if self.timeline.hasFocus():
                self.chrome.activate(self.docks["timeline"])

    def subclip_range(self) -> tuple | None:
        """What Make Subclip uses: the Source Monitor's In/Out (unless the timeline has focus),
        else the selected timeline clip's source range, else the whole clip in the Source Monitor."""
        fw = QApplication.focusWidget()
        in_tl = fw is not None and (fw is self.timeline or self.timeline.isAncestorOf(fw))
        src = self.source
        m = src.media
        if m is not None and m.kind != "image" and not in_tl and (src.in_pt >= 0 or src.out_pt >= 0):
            a = max(0.0, src.in_pt)
            b = src.out_pt if src.out_pt > a else m.duration
            return m.path, a, b
        c = self.s.primary()
        if c is not None and c.kind in ("video", "audio"):
            return c.path, c.in_point, c.in_point + c.source_duration
        if m is not None and m.kind != "image":
            return m.path, 0.0, m.duration
        return None

    def make_subclip(self, name: str | None = None):
        rng = self.subclip_range()
        if rng is None:
            self.s.message.emit("Open a clip in the Source Monitor (with In / Out) or select a clip first.", 5000)
            return None
        path, a, b = rng
        if name is None:
            m = self.s.project.media.get(path)
            base = os.path.splitext(m.name)[0] if m else "Subclip"
            n = sum(1 for x in self.s.project.subclips if x["path"] == path) + 1
            name, ok = QInputDialog.getText(self, "Make Subclip", "Subclip name:", text=f"{base}.Subclip {n:03d}")
            if not ok:
                return None
        sc = self.s.make_subclip(path, a, b, name)
        if sc:
            self.project_panel.rebuild()
            self.s.message.emit(f"Subclip \"{sc['name']}\" ({fmt_tc(sc['out'] - sc['in'], self.s.project.fps)})"
                                " added to the Project panel.", 4000)
        return sc

    def nest(self, name: str | None = None):
        if not self.s.selected:
            self.s.message.emit("Select the clips to nest first.", 3000)
            return None
        if name is None:
            n = sum(1 for c in self.s.project.clips if c.kind == "nest") + 1
            name, ok = QInputDialog.getText(self, "Nested Sequence Name", "Name:", text=f"Nested Sequence {n:02d}")
            if not ok:
                return None
        return self.s.nest_selected(name)

    def open_in_source(self, path, in_pt=-1.0, out_pt=-1.0, at=None):
        if path.startswith("seq:"):         # a sequence opens in the Timeline, not the Source Monitor
            self.s.switch_sequence(path[4:])
            return
        if path.startswith("syn:"):         # synthetic item: edit it (color / leader setup) or Properties
            self.edit_synthetic(path[4:])
            return
        sc = self.s.project.subclip(path) if path.startswith("sub:") else None
        if sc is not None:
            path, in_pt, out_pt, at = sc["path"], sc["in"], sc["out"], sc["in"]
        if self.s.is_offline(self.s.canon(path)):
            self.statusBar().showMessage(self.s.offline_text(self.s.canon(path)), 8000)
            return
        m = self.s.ensure_media(path)
        if m is None:
            return
        self.source.load(m, in_pt, out_pt, at)
        self.docks["source"].show()
        self.docks["source"].raise_()

    def _edit_graphic_text(self, c):
        if self.s.primary() is not c:
            self.s.select([c.id], linked=False)
        self.show_panel("effect_controls")
        self.effect_controls.focus_text()

    def _clip_dbl(self, cid):
        c = self.s.project.clip(cid)
        if c is None:
            return
        if c.kind == "text":
            self._edit_graphic_text(c)
        elif c.syn_ref and self.s.project.synthetic(c.syn_ref) is not None:
            it = self.s.project.synthetic(c.syn_ref)
            if it["type"] in ("color", "leader"):        # Color Matte: color picker; leader: its setup
                self.edit_synthetic(c.syn_ref)
            else:
                self.show_effect_controls()
        elif c.kind in ("video", "audio", "image"):
            self.open_in_source(c.path, c.in_point, c.in_point + c.source_duration, c.in_point)
        elif c.kind in ("text", "shape"):
            self.show_panel("graphics")
        elif c.kind == "nest":
            if not (c.seq_ref and self.s.switch_sequence(c.seq_ref)):
                self.s.message.emit("This nested clip's sequence no longer exists.", 4000)

    def _source_insert(self, path, a, b, mode):
        pr = self.s.project
        vt, at = pr.patched("video"), pr.patched("audio")
        m = pr.media.get(path)
        want_v = m is None or m.kind in ("video", "image")
        want_a = m is None or m.has_audio
        if (not want_v or vt is None) and (not want_a or at is None):
            self.statusBar().showMessage("No source track is patched — click the source column (left of V1/A1) "
                                         "in the timeline header.", 6000)
            return
        if (vt is not None and vt.locked and want_v) or (at is not None and at.locked and want_a):
            self.statusBar().showMessage("The patched track is locked.", 4000)
            return
        self._fit_if_first(not pr.clips)
        made = self.s.place_media(path, self.s.playhead, None, a, b if b > a else None, mode=mode,
                                  video=vt is not None, audio=at is not None,
                                  vtrack=vt.id if vt else None, atrack=at.id if at else None)
        if made:
            self.s.select([c.id for c in made], linked=False)
            self.s.set_playhead(max(c.end for c in made))
            self.s.structure()

    def _on_proxy(self, path, out, ok):
        m = self.s.project.media.get(path)
        if ok and m:
            m.proxy = out
            self.program.cameras.invalidate()
            self.s.structure()
            self.project_panel.rebuild()
            self.statusBar().showMessage(f"Proxy created for {m.name}. Turn on “Proxy” in the Program monitor to use it.", 6000)
        elif not ok:
            self.statusBar().showMessage(f"Proxy creation failed: {os.path.basename(path)}", 6000)

    def _toggle_proxy(self, on):
        self.renderer.clear()
        self.renderer.use_proxy = on
        self.request_render()

    # ================================================================ đồ họa / mục mới
    def _text_track(self, t, dur):
        pr = self.s.project
        tracks = list(reversed(pr.tracks_of("video")))
        # Start directly above the highest picture at the playhead.
        top = max((i for i, tr in enumerate(tracks)
                   if any(c.enabled and c.start <= t < c.end for c in pr.clips_on(tr.id))), default=-1)
        for tr in tracks[top+1:]:
            if not tr.locked and pr.is_free(tr.id, t, dur):
                return tr
        tr = Track("video", f"V{len(tracks)+1}")
        pr.tracks.insert(pr.tracks.index(tracks[-1]) if tracks else 0, tr)
        return tr

    def _free_video_track(self, t, dur) -> Track:
        pr = self.s.project
        for tr in pr.tracks_of("video"):     # từ trên xuống: V cao nhất trước
            if not tr.locked and pr.is_free(tr.id, t, dur):
                return tr
        tr = Track("video", f"V{len(pr.tracks_of('video')) + 1}")
        idx = next((i for i, x in enumerate(pr.tracks) if x.kind == "video"), 0)
        pr.tracks.insert(idx, tr)
        return tr

    def new_item(self, key, pos=None, size=None):
        t = self.s.playhead
        dur = DEFAULT_STILL
        if key == "color":
            vids = list(reversed(self.s.project.tracks_of("video")))
            tr = next((x for x in vids if self.s.project.is_free(x.id, t, dur)), None) or self._free_video_track(t, dur)
            c = Clip("color", tr.id, t, dur, fill="#1f3a5f")
        else:
            tr = self._text_track(t, dur) if key == "text" else self._free_video_track(t, dur)
            if key == "text":
                from PyQt6.QtGui import QFontDatabase
                family = "Lucida Console" if "Lucida Console" in QFontDatabase.families() else "Arial"
                c = Clip("text", tr.id, t, dur, text="New Text Layer", font_family=family, font_size=100,
                         bold=False, outline_color="#ffffff", text_options={"align": "left"})
            elif key in ("rect", "ellipse"):
                c = Clip("shape", tr.id, t, dur, shape=key, shape_w=0.3 if key == "rect" else 0.18,
                         shape_h=0.12 if key == "rect" else 0.32)
            else:
                c = Clip("adjust", tr.id, t, dur)     # empty: it changes nothing until effects go on it
        if pos is not None:
            c.pos_x, c.pos_y = pos
        if size is not None and c.kind == "shape":
            c.shape_w, c.shape_h = size
        if key == "text":
            from . import synthetic as sy
            pr = self.s.project
            item = sy.make_item("text", c.name, pr.width, pr.height, pr.fps, dur)
            item.update(style=sy.text_style(c), bin=self.active_project().cur_bin, original=c.id)
            c.syn_ref = item["id"]
            pr.synthetics.append(item)
        self.s.project.clips.append(c)
        self.s.select([c.id])
        self.s.structure()
        if key == "text":
            self.s.itemsChanged.emit()
            self._edit_graphic_text(c)
        return c

    # ---------------------------------------------------------------- synthetic Project items
    def new_synthetic(self, t: str, values: dict | None = None, color: str | None = None,
                      leader: dict | None = None, panel=None) -> dict | None:
        """File > New / Project panel > New Item: Adjustment Layer, Color Matte, Bars and Tone… The item goes
        into the Project panel (drag it into a sequence). `values` / `color` / `leader` skip the dialogs."""
        from . import synthetic as sy
        panel = panel or self.active_project()
        from .panels.new_item import LeaderSetupDialog, SyntheticDialog, pick_color
        pr = self.s.project
        names = {x["name"] for x in pr.synthetics}
        base = sy.type_name(t)
        name = base if base not in names else next(f"{base} {i}" for i in range(2, 999) if f"{base} {i}" not in names)
        if values is None:
            dlg = SyntheticDialog(self, t, name, pr.width, pr.height, pr.fps)
            if not dlg.exec():
                return None
            values = dlg.values()
        values = {"name": name, "width": pr.width, "height": pr.height, "fps": pr.fps,
                  "duration": sy.default_duration(t), **values}
        if t == "color" and color is None:
            color = pick_color(self, "#1f3a5f", f"{values['name']}: Color")
            if color is None:
                return None
        if t == "leader" and leader is None:
            dlg = LeaderSetupDialog(self, None, values["fps"])
            if not dlg.exec():
                return None
            leader = dlg.values()
        if t == "leader":
            values["duration"] = sy.LEADER_LEN
        item = sy.make_item(t, values["name"], values["width"], values["height"], values["fps"],
                            values["duration"], color, leader)
        item["bin"] = panel.cur_bin
        self.s.add_synthetic(item)
        self.show_panel(panel.bin_dock.objectName() if panel in self.bin_panels else "project")
        panel.select_key("syn:" + item["id"])
        return item

    def edit_synthetic(self, sid: str, color: str | None = None, leader: dict | None = None) -> bool:
        """Double-click / Edit…: a Color Matte's color, a Counting Leader's setup (every instance follows)."""
        from .panels.new_item import LeaderSetupDialog, pick_color
        it = self.s.project.synthetic(sid)
        if it is None:
            return False
        if it["type"] == "text":
            clip = next((c for c in self.s.project.clips if c.syn_ref == sid and c.kind == "text"), None)
            if clip:
                self._edit_graphic_text(clip)
                return True
        if it["type"] == "color":
            if color is None:
                color = pick_color(self, it["color"], f"{it['name']}: Color")
            return color is not None and self.s.update_synthetic(sid, color=color)
        if it["type"] == "leader":
            if leader is None:
                dlg = LeaderSetupDialog(self, it["leader"], it["fps"])
                if not dlg.exec():
                    return False
                leader = dlg.values()
            return self.s.update_synthetic(sid, leader=leader)
        self.show_properties("syn:" + sid)
        return False

    def properties_rows(self, key: str | None = None, clip_id: str | None = None) -> tuple[str, list]:
        from .panels import new_item as ni
        pr = self.s.project
        if clip_id is not None:
            c = pr.clip(clip_id)
            return (c.name, ni.clip_rows(self.s, c, fmt_tc)) if c else ("", [])
        if key.startswith("syn:"):
            it = pr.synthetic(key)
            return (it["name"], ni.item_rows(self.s, it)) if it else ("", [])
        if key.startswith("seq:"):
            m, d = pr.seq_meta(key[4:]), pr.seq_data(key[4:]) or {}
            if m is None:
                return "", []
            clock = pr.seq_clock(key[4:])
            return m["name"], [("Name", m["name"]), ("Type", "Sequence"),
                               ("Frame Size", f"{d.get('width')} × {d.get('height')}"),
                               ("Timebase", f"{clock.rate:g} frames/second"),
                               ("Start Time", clock.label(clock.start)),
                               ("Duration", clock.show(pr.seq_duration(key[4:]), duration=True)),
                               ("Clips", str(len(d.get("clips", []))))]
        sc = pr.subclip(key) if key.startswith("sub:") else None
        m = pr.media.get(sc["path"] if sc else key)
        if m is None:
            return "", []
        rows = ni.media_rows(self.s, m)
        if sc:
            rows = [("Subclip", sc["name"]), ("Range", f"{fmt_tc(sc['in'], pr.fps)} – {fmt_tc(sc['out'], pr.fps)}")] + rows
        return (sc["name"] if sc else m.display), rows

    def reveal_in_project(self, key: str):
        """Clip menu > Reveal in Project: show and select the clip's Project item."""
        self.show_panel("project")
        pp = self.project_panel
        if pp.search.text():
            pp.search.clear()
        pp.select_key(key)

    def show_properties(self, key: str | None = None, clip_id: str | None = None):
        """Properties of a Project item or a timeline clip (read-only facts about it)."""
        from .panels.new_item import PropertiesDialog
        title, rows = self.properties_rows(key, clip_id)
        if not rows:
            return None
        d = PropertiesDialog(self, title, rows)
        pr=self.s.project
        clip=pr.clip(clip_id) if clip_id else None
        sub=pr.subclip(key) if key and key.startswith("sub:") else None
        media=pr.media.get(clip.path if clip else sub["path"] if sub else key)
        if media and media.kind=="video":
            from .cadence import attach
            attach(d,media.path)
        hook = getattr(self, "_dialog_hook", None)
        if hook is not None:
            hook(d)
        else:
            d.exec()
        return d

    def _shape_drawn(self, key, x, y, w, h):
        """Rectangle / Ellipse tool: drag in the Program Monitor draws a new shape layer."""
        self.new_item(key, (x, y), (w, h) if w > 0 and h > 0 else None)

    def _mask_drawn(self, clip_id, pts):
        """Pen tool: a closed path becomes the clip's opacity mask (feather etc. are kept)."""
        c = self.s.project.clip(clip_id)
        if c is None:
            return
        if getattr(self.s,"pen_graphic",None) == c.id:
            self.s.pen_graphic = None
            self.s.set_tool("select")
            from .panels.graphic_layers import append_layer
            append_layer(c,"path",pts)
            self.s.commit()
            self.graphics_panel.rebuild()
            return
        focus = getattr(self.s, "pen_effect", None)
        self.s.pen_effect = None
        if focus and (focus[0] != clip_id or not c.effect(focus[1])):
            self.s.set_tool("select")
            return
        if focus:
            c.effect(focus[1])["mask"] = dict(MASK_DEFAULT, shape="path", pts=pts, feather=.01)
            for a in list(c.keyframes):
                if a.startswith(f"fx:{focus[1]}:mask:"):
                    del c.keyframes[a]
            self.s.mask_focus = focus
            self.s.set_tool("select")
            self.s.commit()
            self.show_effect_controls()
            return
        base = {**MASK_DEFAULT, "feather": 0.01, **(c.mask or {})}
        for a in [a for a in c.keyframes if a.startswith("mask:")]:
            del c.keyframes[a]                 # a newly drawn path replaces the animated one
        c.mask = {**base, "shape": "path", "pts": [[float(x) for x in q] for q in pts]}
        self.s.commit()
        self.show_effect_controls()

    def _type_click(self, x, y):
        self.new_item("text", (round(x, 4), round(y, 4)))
        self.s.set_tool("select")

    # ================================================================ hiệu ứng
    def analyze_stabilizer(self, clip_id: str, fid: str) -> bool:
        """Warp Stabilizer: analyse the clip's source range in the background (stabilize.analyze)."""
        c = self.s.project.clip(clip_id)
        e = c.effect(fid) if c is not None else None
        if e is None or c.kind != "video" or not c.path:
            return False
        if not hasattr(self, "_stab_jobs"):
            self._stab_jobs = set()
            self.stabilized.connect(self._on_stabilized)
        if (clip_id, fid) in self._stab_jobs:
            return False
        self._stab_jobs.add((clip_id, fid))
        path, t_in, t_out = c.path, c.in_point, c.in_point + c.duration * c.speed
        self.statusBar().showMessage("Warp Stabilizer: analyzing…")

        def job():
            from .stabilize import analyze
            try:
                data = analyze(path, t_in, t_out)
            except Exception:
                data = None
            self.stabilized.emit(clip_id, fid, data)
        threading.Thread(target=job, daemon=True).start()
        self.effect_controls.rebuild()
        return True

    def protect_mask(self, c, effect_id=None):
        effect = c.effect(effect_id) if effect_id else None
        mask = (effect or {}).get("mask") if effect_id else c.mask
        prefix = f"fx:{effect_id}:mask:" if effect_id else "mask:"
        import copy
        if not mask or self.s.track_locked(c.track_id) or self.tracking(c.id):
            return
        t = round(self.s.playhead-c.start,4)
        if not 0<=t<c.duration:
            return
        pins = mask.setdefault("protected",[])
        at = round(c.in_point+t*c.speed,4)
        existing = next((u for u in pins if abs(u-at)<.001),None)
        if existing is None:
            pins.append(at)
            m = c.fx_mask_at(effect, self.s.playhead) if effect else c.mask_at(self.s.playhead)
            for field in (("pts",) if m["shape"]=="path" else ("x","y","w","h","rotation")):
                attr = prefix+field
                if c.key_at(attr,t) is None:
                    keys = c.keyframes.setdefault(attr,[])
                    keys.append([t,copy.deepcopy(m[field])])
                    keys.sort(key=lambda k:k[0])
        else:
            pins.remove(existing)
        self.s.commit()
        self.effect_controls.rebuild()

    def track_mask(self, clip_id: str | None = None, backward: bool = False, *, single=False, both=False, effect_id=None) -> bool:
        """Effect Controls > Mask > Track Forward / Backward: follow the mask from the playhead to the clip's
        end (or back to its start)."""
        c = self.s.project.clip(clip_id) if clip_id else self.s.primary()
        effect = c.effect(effect_id) if c and effect_id else None
        mask = (effect or {}).get("mask") if effect_id else c and c.mask
        if c is None or c.kind != "video" or not mask or not c.path:
            self.statusBar().showMessage("Mask tracking needs a video clip with a mask.", 4000)
            return False
        if not hasattr(self, "_track_jobs"):
            self._track_jobs = {}
            self.maskProgress.connect(self._mask_progress)
            self.maskTracked.connect(self._on_mask_tracked)
        if c.id in self._track_jobs or self.s.track_locked(c.track_id):
            return False
        t_rel = max(0.0, min(c.duration, self.s.playhead - c.start))
        if c.reverse or c.hold >= 0 or c.remap != 1 or c.keyframes.get("remap") or c.speed <= 0:
            self.statusBar().showMessage("Track before reversing or time remapping this clip.", 5000)
            return False
        from .tracking import mask_box, track
        at = c.start + t_rel
        box = mask_box(c.fx_mask_at(effect, at) if effect else c.mask_at(at))
        src_from = c.in_point + c.remap_offset(t_rel) * c.speed
        media = self.s.project.media.get(c.path)
        step = 1./((media and media.fps) or self.s.project.clock.fps)
        if t_rel >= c.duration:
            self.statusBar().showMessage("Place the playhead inside the clip.",4000)
            return False
        pins = mask.get("protected",[])
        def bound(sign):
            end = c.in_point if sign<0 else c.in_point+c.duration*c.speed
            # The clip Out point is exclusive. Never decode a frame from the following shot.
            import math
            frames = (math.floor((src_from-end)/step+1e-6) if sign<0 else
                      max(0,math.ceil((end-src_from)/step-1e-6)-1))
            end = src_from+sign*step*(min(frames,1) if single else frames)
            for pin in pins:
                if .001 < sign*(pin-src_from) <= sign*(end-src_from)+.001:
                    end = src_from+sign*max(0.,abs(pin-src_from)-step)
            return end
        ends = [bound(sign) for sign in ((-1,1) if both else (-1,) if backward else (1,))]
        if not any(abs(end-src_from)>=step*.5 for end in ends):
            self.statusBar().showMessage("Protected frame or clip boundary.",4000)
            return False
        import copy
        from PyQt6.QtWidgets import QProgressDialog
        path, cid = c.path, c.id
        progress = QProgressDialog("Tracking mask…", "Cancel", 0, 100, self)
        progress.setWindowTitle("Mask Tracking")
        progress.single,progress.both = single,both
        progress.effect_id = effect_id
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        stop = threading.Event()
        progress.canceled.connect(stop.set)
        loss = []
        self._track_jobs[cid] = progress, stop, loss, copy.deepcopy(c), self.s.project
        progress.show()

        def report(value):
            pct = int(100 * value)
            if pct != report.last:
                self.maskProgress.emit(cid, pct)
                report.last = pct
        report.last = -1

        def job():
            try:
                res = []
                for index,end in enumerate(ends):
                    if stop.is_set():
                        break
                    reasons = []
                    rows = track(path, src_from, end, box,
                                 lambda v: report((index+v)/len(ends)), stop.is_set,
                                 lambda t,score: loss.append((t,score,reasons[-1] if reasons else "Low confidence")),
                                 reasons.append)
                    res.extend(rows[1:] if res else rows)
            except Exception:
                res = []
            self.maskTracked.emit(cid, t_rel, res, backward)
        threading.Thread(target=job, daemon=True).start()
        self.effect_controls.rebuild()
        return True

    def _mask_progress(self, cid, pct):
        if cid in self._track_jobs:
            self._track_jobs[cid][0].setValue(pct)

    def tracking(self, clip_id: str) -> bool:
        return clip_id in getattr(self, "_track_jobs", set())

    def _on_mask_tracked(self, clip_id, t_rel0, res, backward=False):
        progress, stop, loss, original, project = self._track_jobs.pop(clip_id)
        progress.hide()
        progress.deleteLater()
        c = self.s.project.clip(clip_id)
        if stop.is_set() or progress.wasCanceled() or project is not self.s.project or c != original or self.s.track_locked(c.track_id):
            self.statusBar().showMessage("Tracking cancelled or clip changed. No keys applied.", 4000)
            self.effect_controls.rebuild()
            return
        if loss:
            t = loss[0][0]
            self.s.set_playhead(c.start + (t-c.in_point)/c.speed)
            stops = [f"{why} ({value:.2f}) at frame {round((c.start+(at-c.in_point)/c.speed)*project.clock.fps)}"
                     for at,value,why in loss]
            self.statusBar().showMessage(" • ".join(stops)+". Correct and protect this frame.", 9000)
        if len(res) < 2 and loss:
            self.effect_controls.rebuild()
            return
        effect_id = progress.effect_id
        effect = c.effect(effect_id) if effect_id else None
        prefix = f"fx:{effect_id}:mask:" if effect_id else "mask:"
        mask = (effect or {}).get("mask") if effect_id else c.mask
        if not mask or len(res) < 2:
            self.statusBar().showMessage("Mask tracking found nothing to follow.", 4000)
            self.effect_controls.rebuild()
            return
        from .tracking import mask_box
        speed = max(1e-6, c.speed)
        poses = {round((row[0]-c.in_point)/speed,4): row[3:] or (1.,0.) for row in res}
        pts = [(round((t - c.in_point) / speed, 4), x, y) for t, x, y, *_ in res]
        if progress.both:
            pts = sorted(q for q in pts if -.001<=q[0]<=c.duration+.001)
        elif backward:
            pts = sorted(q for q in pts if -1e-3 <= q[0] <= t_rel0 + 1e-3)
        else:
            pts = [q for q in pts if t_rel0 - 1e-3 <= q[0] <= c.duration + 1e-3]
        if len(pts) < 2:
            self.effect_controls.rebuild()
            return
        lo, hi = pts[0][0] - .001, pts[-1][0] + .001

        def keep(attr):
            return [k for k in c.keyframes.get(attr, []) if not lo <= k[0] <= hi or pinned(k[0])]

        def pinned(t):
            return any(abs(c.in_point+t*speed-u)<.001 for u in mask.get("protected",[]))

        def merge(old, new):
            return sorted(old + [k for k in new if not pinned(k[0])], key=lambda k: k[0])

        at = c.start + t_rel0
        initial = c.fx_mask_at(effect, at) if effect else c.mask_at(at)
        if mask.get("shape") == "path":
            base = initial["pts"]
            bx, by, _, _ = mask_box({"shape": "path", "pts": base})
            import math
            media = self.s.project.media.get(c.path)
            aspect = media.width/max(1,media.height) if media else 1.
            def moved(q,t,x,y):
                scale,angle = poses[t]
                a = math.radians(angle)
                out = []
                for i in range(0,len(q),2):
                    u = (q[i] - (0 if i else bx))*aspect
                    v = q[i+1] - (0 if i else by)
                    out.extend([(0 if i else x)+scale*(u*math.cos(a)-v*math.sin(a))/aspect,
                                (0 if i else y)+scale*(u*math.sin(a)+v*math.cos(a))])
                return out
            new = [[t,[moved(q,t,x,y) for q in base]] for t,x,y in pts]
            c.keyframes[prefix+"pts"] = merge(keep(prefix+"pts"), new)
        else:
            for attr in ("w","h","rotation"):
                key = prefix+attr
                values = [[t, initial[attr]+poses[t][1] if attr=="rotation" else initial[attr]*poses[t][0]]
                          for t,_,_ in pts]
                c.keyframes[key] = merge(keep(key),values)
            c.keyframes[prefix+"x"] = merge(keep(prefix+"x"), [[t, x] for t, x, _ in pts])
            c.keyframes[prefix+"y"] = merge(keep(prefix+"y"), [[t, y] for t, _, y in pts])
        self.s.commit()
        if not loss:
            if progress.single:
                self.s.set_playhead(c.start+pts[0 if backward else -1][0])
            self.statusBar().showMessage(f"Mask tracked over {len(pts)} frames. Range {pts[0][0]:.3f}–{pts[-1][0]:.3f} s.", 4000)
        self.effect_controls.rebuild()

    def stabilizing(self, clip_id: str, fid: str) -> bool:
        return (clip_id, fid) in getattr(self, "_stab_jobs", set())

    def _on_stabilized(self, clip_id, fid, data):
        self._stab_jobs.discard((clip_id, fid))
        c = self.s.project.clip(clip_id)
        e = c.effect(fid) if c is not None else None
        if e is None:
            return
        if data is None:
            self.statusBar().showMessage("Warp Stabilizer: analysis failed.", 5000)
            return
        e["analysis"] = data
        self.s.commit()
        self.statusBar().showMessage(f"Warp Stabilizer: analyzed {len(data['traj'])} frames.", 4000)
        self.effect_controls.rebuild()

    def apply_effect_to(self, c: Clip, key: str, at_start: bool = True, commit: bool = True) -> bool:
        """Put the Effects panel item `key` (an fx_registry id) on clip c. commit=False: part of a batch
        (apply_effect) that selects, commits and reports once. Returns whether anything was applied."""
        from . import fx_registry
        key = fx_registry.canonical_id(key)
        targets_audio = [x for x in self.s.project.linked(c) if x.kind == "audio"]
        tgt = c

        note = ""

        def refuse(msg):
            if commit:
                self.statusBar().showMessage(msg, 4000)
            return False
        def locked(item):
            track = self.s.project.track(item.track_id)
            return bool(track and track.locked)

        if key.startswith(("audio:", "atrans:")) or key == "afade":
            if any(locked(a) for a in targets_audio):
                return refuse("Unlock the audio track before applying an effect.")
        elif key.startswith(("vfx:", "preset:", "lumetri:")):
            visual = c if c.kind != "audio" else next(
                (x for x in self.s.project.linked(c) if x.kind != "audio"), None)
            if visual and locked(visual):
                return refuse("Unlock the video track before applying an effect.")

        if key.startswith("trans:"):
            k = key.split(":", 1)[1]
            from .transitions import video_target
            from .through import continuous
            target = video_target(self.s.project, c, at_start)
            if not target or k not in TRANSITIONS:
                return refuse("Choose a supported video transition and an unlocked visual clip.")
            tgt, at_start, label, _, duration = target
            if label == "Between clips":
                prev, _ = self.s.project.neighbors(tgt)
                prev.trans_out = None
                if continuous(prev, tgt) and k in ("cross", "film_dissolve", "wipe", "clock_wipe",
                                                  "radial_wipe", "band_wipe", "iris_round", "iris_box",
                                                  "iris_cross", "iris_diamond", "barn_doors", "pinwheel",
                                                  "venetian", "checker_wipe", "random_blocks", "checkerboard",
                                                  "inset", "paint_splatter", "random_wipe", "spiral_boxes",
                                                  "wedge_wipe", "zigzag_blocks"):
                    note = "Both sides use the same source frames. Trim one side or use a motion transition."
            if self.s.project.track(tgt.track_id).hidden or not tgt.enabled:
                note = "The transition is on a hidden track or disabled clip. Enable it to see the preview."
            setattr(tgt, "trans_in" if at_start else "trans_out", {"type": k, "dur": duration})
        elif key == "afade" or key.startswith("atrans:"):
            if not (targets_audio if c.kind != "audio" else [c]):
                return refuse("Audio transitions go on audio clips (or video clips with linked audio).")
            curve = "power" if key == "afade" else key.split(":", 1)[1]
            for a in (targets_audio if c.kind != "audio" else [c]):
                self.set_audio_transition(a, at_start, curve)
        elif key.startswith("vfx:"):
            k = key.split(":", 1)[1]
            tgt = c if c.kind != "audio" else next((x for x in self.s.project.linked(c) if x.kind != "audio"), None)
            if k not in EFFECT_DEFS or tgt is None or tgt.kind not in VFX_KINDS:
                return refuse("Video effects go on video, image, text, shape or adjustment layers.")
            tgt.effects.append(new_effect(k, new_id()))
            if k == "warp_stabilizer":
                if tgt.kind == "video":
                    QTimer.singleShot(0, lambda cid=tgt.id, fid=tgt.effects[-1]["id"]: self.analyze_stabilizer(cid, fid))
                else:
                    self.statusBar().showMessage("Warp Stabilizer works on video clips.", 4000)
        elif key.startswith("preset:"):
            from . import fx_presets
            tgt = c if c.kind != "audio" else next((x for x in self.s.project.linked(c) if x.kind != "audio"), None)
            if fx_presets.get(key[7:]) is None:
                return refuse(f"The preset \"{key[7:]}\" no longer exists.")
            if tgt is None or tgt.kind not in VFX_KINDS:
                return refuse("Effect presets go on video, image, text, shape or adjustment layers.")
            if not fx_presets.apply(tgt, key[7:]):
                return refuse(f"The preset \"{key[7:]}\" has no effect this version can apply.")
            lost = fx_presets.missing_types(key[7:])
            if lost:
                note = (f"Preset applied without {len(lost)} effect{'s' if len(lost) != 1 else ''} this version "
                        f"doesn't have: {', '.join(lost)}.")
        elif key.startswith("lumetri:"):
            if c.kind not in fx_registry.COLOR_KINDS or key[8:] not in PRESETS:
                return refuse("Color presets go on video, image or adjustment layers.")
            c.lumetri = dict(PRESETS[key.split(":", 1)[1]])
        elif key.startswith("audio:"):
            k = key.split(":", 1)[1]
            if not (targets_audio if c.kind != "audio" else [c]):
                return refuse("Audio effects go on audio clips (or video clips with linked audio).")
            for a in (targets_audio if c.kind != "audio" else [c]):
                if k == "dialogue":
                    a.role, a.denoise, a.enhance = "dialogue", max(a.denoise, 0.3), True
                elif k == "denoise":
                    a.role, a.denoise = "dialogue", max(a.denoise, 0.5)
                elif k == "music_duck":
                    a.role, a.duck = "music", True
        else:
            return refuse("Unknown effect.")
        self._effect_used(key)
        if not commit:
            return True
        # the clip that got the effect is selected, so Effect Controls shows the effect to adjust it
        if tgt.id not in self.s.selected:
            self.s.select([tgt.id])
        self.s.commit()
        if not key.startswith("trans:"):
            self.effect_controls.rebuild()
        if note:
            self.statusBar().showMessage(note, 8000)
        elif key.startswith("trans:") and self.s.project.transition_short(tgt):
            self.statusBar().showMessage("Insufficient media: the file ends before the transition does, so its "
                                         "last / first frames repeat (red stripes). Trim the clips to leave room.", 8000)
        else:
            self.statusBar().showMessage("Effect applied", 2000)
        return True

    def set_audio_transition(self, a: Clip, at_start: bool, curve: str = "power", dur: float = 1.0):
        """An audio transition at the start / end of audio clip a. When a clip touches it there on the same
        track, both get it: one crossfade centred on the cut (see ffmpeg_utils.audio_fade_plan)."""
        from .model import AUDIO_TRANSITIONS
        curve = curve if curve in AUDIO_TRANSITIONS else "power"
        side, other = ("in", "out") if at_start else ("out", "in")
        setattr(a, f"audio_fade_{side}", dur)
        setattr(a, f"audio_fade_{side}_type", curve)
        edge = a.start if at_start else a.end
        for b in self.s.project.clips:
            if b is a or b.kind != "audio" or b.track_id != a.track_id:
                continue
            if abs((b.end if at_start else b.start) - edge) < 1e-3:
                setattr(b, f"audio_fade_{other}", dur)
                setattr(b, f"audio_fade_{other}_type", curve)

    def _effect_used(self, key):
        """Recently Used in the Effects panel (rebuilt when the panel is next idle, not per clip)."""
        from . import fx_registry
        fx_registry.note_used(key)
        if not getattr(self, "_fx_recent_pending", False):
            self._fx_recent_pending = True

            def done():
                self._fx_recent_pending = False
                self.effects.build()
            QTimer.singleShot(0, done)

    def apply_effect(self, key):
        """Apply an Effects panel item to every selected clip it fits: one undo step for all of them."""
        from . import fx_registry
        clips = self.s.selected_clips()
        if not clips:
            self.statusBar().showMessage("Select a clip in the timeline first, or drag the effect onto a clip.", 4000)
            return
        if key.startswith("trans:"):
            selected_video = [c for c in clips if c.kind != "audio"]
            if selected_video:
                clips = selected_video
        entry = fx_registry.get(key)
        name = entry.name if entry is not None else key
        seen, done, skipped = set(), 0, 0
        for c in clips:
            partners = {x.id for x in self.s.project.linked(c) if x.kind != "audio"}
            if key.startswith(("vfx:", "preset:")) and c.kind == "audio" and any(x.id in partners for x in clips):
                continue                       # the linked video clip (also selected) gets it
            if key.startswith(("audio:", "afade", "atrans:")) and c.link_id:
                if c.link_id in seen:
                    continue
                seen.add(c.link_id)
            near_start = abs(self.s.playhead - c.start) <= abs(self.s.playhead - c.end)
            if len(clips) == 1:
                self.apply_effect_to(c, key, near_start)
                return
            if self.apply_effect_to(c, key, near_start, commit=False):
                done += 1
            else:
                skipped += 1
        if not done:
            kind = entry.kind_label.lower() + "s" if entry is not None else "effects"
            self.statusBar().showMessage(f"{name}: none of the selected clips takes {kind}.", 5000)
            return
        self.s.commit()
        if not key.startswith("trans:"):
            self.effect_controls.rebuild()
        msg = f"Applied {name} to {done} clip{'s' if done != 1 else ''}"
        if skipped:
            msg += f"; skipped {skipped} that can't take it"
        self.statusBar().showMessage(msg + ".", 5000)

    def apply_transition(self, kind, where):
        changed = False
        for c in self.s.selected_clips():
            track = self.s.project.track(c.track_id)
            if c.kind == "audio" or not track or track.locked:
                continue
            if kind:
                for side in ("in", "out"):
                    if where in (side, "both"):
                        changed |= self.apply_effect_to(c, "trans:"+kind, side == "in", commit=False)
            else:
                for side in ("in", "out"):
                    if where in (side, "both"):
                        setattr(c, "trans_"+side, None)
                        changed = True
                _, nxt = self.s.project.neighbors(c)
                if nxt and where in ("out", "both") and nxt.kind != "audio":
                    nxt.trans_in = None
        if changed:
            self.s.commit()

    def default_transition(self, audio=False):
        if self.trim.active and not audio:
            self.trim.transition()
            return
        pr = self.s.project
        clips = self.s.selected_clips()
        if not clips:
            t = self.s.playhead
            pts = [c for c in pr.clips if abs(c.start - t) < 0.5 or abs(c.end - t) < 0.5]
            clips = pts
        if not clips:
            return
        for c in clips:
            track = pr.track(c.track_id)
            if not track or track.locked:
                continue
            near_start = abs(self.s.playhead - c.start) <= abs(self.s.playhead - c.end)
            if audio and c.kind == "audio":
                self.set_audio_transition(c, near_start, "power")
            elif not audio and c.kind != "audio":
                self.apply_effect_to(c, "trans:cross", near_start, commit=False)
        self.s.commit()

    def toggle_link(self):
        clips = self.s.selected_clips()
        if any(c.link_id for c in clips):
            self.s.unlink_selected()
        else:
            self.s.link_selected()

    def speed_dialog(self):
        """Clip > Speed / Duration… (Ctrl+R): speed, duration, Reverse Speed, Maintain Audio Pitch, Ripple Edit,
        Time Interpolation for the selected clips."""
        from .panels.clip_dialogs import SpeedDialog
        clips = [c for c in self.s.selected_clips() if c.kind in ("video", "audio", "image", "text", "shape",
                                                                   "color", "adjust")]
        if not clips:
            return
        c0 = clips[-1]
        dlg = SpeedDialog(self, c0.speed, c0.duration, c0.kind in TIMED_KINDS, c0.reverse, c0.keep_pitch, c0.interp)
        if self._run_dialog(dlg):
            self.s.speed_duration([c.id for c in clips], **dlg.values())

    def audio_gain_dialog(self):
        """Clip > Audio Gain… (G): the four gain modes; Peak Amplitude of the selected clips."""
        from .panels.clip_dialogs import AudioGainDialog
        clips = [c for c in self.s.selected_clips() if c.kind in ("audio", "video")]
        aud = [c for c in clips if c.kind == "audio"] or clips
        if not aud:
            return
        peaks = {c.id: fu.peak_db(c.path, c.in_point, c.source_duration, c.stream) for c in aud}
        known = [v + c.gain for c in aud if (v := peaks[c.id]) is not None]
        dlg = AudioGainDialog(self, aud[-1].gain, max(known) if known else None)
        if self._run_dialog(dlg):
            mode, db = dlg.values()
            self.s.audio_gain(mode, db, [c.id for c in aud], peaks)

    def remove_attributes_dialog(self):
        from .panels.clip_dialogs import RemoveAttributesDialog
        if not self.s.selected_clips():
            return
        dlg = RemoveAttributesDialog(self)
        if self._run_dialog(dlg):
            self.s.remove_attributes(dlg.values())

    def frame_hold_dialog(self):
        """Clip > Video Options > Frame Hold Options…"""
        from .panels.clip_dialogs import FrameHoldDialog
        c = next((c for c in reversed(self.s.selected_clips()) if c.kind == "video"), None)
        if c is None:
            return
        t = min(max(self.s.playhead, c.start), c.end - 1e-3)
        dlg = FrameHoldDialog(self, c.hold >= 0, c.hold if c.hold >= 0 else c.src_time(t), t - c.start)
        if not self._run_dialog(dlg):
            return
        on, mode, v = dlg.values()
        if not on:
            self.s.frame_hold(c, None)
            return
        saved, c.hold = c.hold, -1.0
        at = {"Source Timecode": v, "Sequence Timecode": c.src_time(c.start + v), "In Point": c.src_time(c.start),
              "Out Point": c.src_time(c.end - 1e-3), "Playhead": c.src_time(t)}[mode]
        c.hold = saved
        self.s.frame_hold(c, at)

    def scene_detection_dialog(self):
        from .panels.clip_dialogs import SceneDetectDialog
        if not any(c.kind == "video" for c in self.s.selected_clips()):
            return
        dlg = SceneDetectDialog(self)
        if self._run_dialog(dlg):
            cuts, markers, th = dlg.values()
            from .panels.scene_review import review
            review(self,cuts,markers,th)

    def edit_original(self, path: str):
        """Clip > Edit Original: the file in the program Windows opens it with."""
        if path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ================================================================ In/Out, marker, điều hướng
    def _copy_paste(self, paste, insert=False):
        panel = self.active_project(False)
        if panel:
            if insert:
                return None
            return panel.paste_items() if paste else panel.copy_items()
        # Edit menu and remappable shortcuts follow the focused panel.
        ec = self.effect_controls
        widget = QApplication.focusWidget()
        if widget is ec or (widget and ec.isAncestorOf(widget)):
            if paste:
                ec.lanes.paste_keys()
            else:
                ec.lanes.copy_keys()
        elif paste:
            self.s.paste(insert=insert)
        else:
            self.s.copy_selection()

    def _source_has_focus(self) -> bool:
        fw = QApplication.focusWidget()
        return fw is not None and (fw is self.source or self.source.isAncestorOf(fw))

    def _transport_target(self):
        return self.source if self._source_has_focus() else self

    def mark(self, which):
        if self._source_has_focus():
            self.source.mark_in() if which == "in" else self.source.mark_out()
        else:
            self.program_mark(which)

    def program_mark(self, which):
        pr = self.s.project
        if which == "in":
            pr.in_point = self.s.playhead
            if pr.out_point >= 0 and pr.out_point <= pr.in_point:
                pr.out_point = -1
        else:
            pr.out_point = self.s.playhead
            if pr.in_point >= pr.out_point:
                pr.in_point = -1
        self.s.commit()

    def goto_mark(self, which):
        if self._source_has_focus():
            self.source.cue(max(0, self.source.in_pt) if which == "in" else
                             (self.source.out_pt if self.source.out_pt >= 0 else self.source._dur()))
            return
        pr = self.s.project
        t = pr.in_point if which == "in" else pr.out_point
        if t >= 0:
            self.seek(t)

    def clear_marks(self):
        if self._source_has_focus():
            self.source.set_marks(-1., -1.)
            return
        self.s.project.in_point = self.s.project.out_point = -1.0
        self.s.commit()

    def lift(self):
        self.stop()
        self.s.lift()

    def extract(self):
        self.stop()
        self.s.extract()

    def jump_edit(self, direction):
        pts = self.s.project.edit_points(self.s.project.targeted_ids())
        t = self.s.playhead
        if direction > 0:
            nxt = [p for p in pts if p > t + 1e-3]
            if nxt:
                self.seek(nxt[0])
        else:
            prv = [p for p in pts if p < t - 1e-3]
            if prv:
                self.seek(prv[-1])

    def marker_context(self):
        from .timecode import source_clock
        pr = self.s.project
        t = self.s.playhead
        if self._source_has_focus() and self.source.media:
            m = pr.media.get(self.source.media.path)
            if m:
                return m.markers, self.source.t, source_clock(m), None
        focus = QApplication.focusWidget()
        if focus is not None and (self.program is focus or self.program.isAncestorOf(focus)):
            return pr.markers, t, pr.clock, None
        for c in reversed(self.s.selected_clips()):
            m = pr.media.get(c.path)
            if m and c.start <= t < c.end:
                return m.markers, c.src_time(t), source_clock(m), c
        return pr.markers, t, pr.clock, None

    def jump_marker(self, direction):
        markers, t, clock, clip = self.marker_context()
        times = [m["t"] for m in markers]
        if clip:
            times = [clip.marker_time(x) for x in times]
            t = self.s.playhead
        cand = [x for x in times if x is not None and (x - t) * direction > 1e-3]
        if cand:
            cue = self.source.cue if self._source_has_focus() and markers is not self.s.project.markers else self.seek
            cue(min(cand) if direction > 0 else max(cand))

    def marker_here(self):
        markers, t, clock, clip = self.marker_context()
        return next((m for m in markers if abs(m["t"] - t) < .5 / clock.fps), None)

    def add_or_edit_marker(self):
        if self.marker_here() is not None:
            self.edit_marker_here()
            return
        markers, t, clock, clip = self.marker_context()
        if markers is self.s.project.markers:
            self.s.add_marker()
            return
        markers.append(dict(t=t, name=f"Marker {len(markers)+1}", color="#5ec75e", dur=0., comment=""))
        markers.sort(key=lambda m: m["t"])
        self.s.commit()

    def edit_marker_here(self):
        mk = self.marker_here()
        if mk is not None:
            self.timeline.edit_marker(mk, self.marker_context()[2])

    def remove_marker(self):
        mk = self.marker_here()
        if mk is not None:
            self.marker_context()[0].remove(mk)
            self.s.commit()

    def clear_markers(self):
        self.marker_context()[0].clear()
        self.s.commit()

    def add_track(self, kind):
        self.s.add_track(kind)
        self.s.structure()

    # ================================================================ xem / phát
    def _render_size(self, playing: bool) -> tuple[int, int]:
        pr = self.s.project
        limit = 960 if playing else 1280
        if playing and self.gpu_native and self.gpu_preview_enabled:
            from .gpu_preview import preview_size
            return preview_size(pr.width, pr.height, self.gpu_cap, self.program.scale(True))
        sc = min(1.0, limit / max(pr.width, pr.height)) * self.program.scale(playing)
        return max(2, int(pr.width * sc) // 2 * 2), max(2, int(pr.height * sc) // 2 * 2)

    def render_program(self):
        if not self._release_seek or self.playing:
            self._seeks.cancel()
        if not self._seeks.closed:
            self._render_program()

    def _render_program(self, prepared=None, *, sample_time=None):
        pr = self.s.project
        sc = min(1.0, 960 / max(pr.width, pr.height)) * self.program.scale(True) if self.playing else \
            min(1.0, 1280 / max(pr.width, pr.height)) * self.program.scale(False)
        if self.program.view.zoom and not self.playing:
            # zoomed in: render close to 1:1 so 100%+ shows real detail
            sc = min(1.0, self.program.view.zoom) * self.program.scale(False)
        fs = getattr(self, "fullscreen", None)
        if fs is not None and fs.isVisible() and not self.playing:   # full screen: as sharp as the screen
            sc = max(sc, min(1.0, fs.width() / max(1, pr.width), fs.height() / max(1, pr.height)))
        W = max(2, int(pr.width * sc) // 2 * 2)
        H = max(2, int(pr.height * sc) // 2 * 2)
        t = self.s.playhead if sample_time is None else sample_time
        # playing forward: GPU decode-ahead streams (playback.py); paused / scrubbing / J-K-L back: seeking readers
        if ((self.renderer.streaming and self.shuttle <= 0)
                or (self.renderer.backward and self.shuttle >= 0)):
            self.renderer.stop_streams()
        self.renderer.shuttle_stride = max(1, int(abs(self.shuttle))) if self.playing else 1
        self.renderer.backward = self.playing and self.shuttle < 0
        self.renderer.streaming = self.playing and self.shuttle > 0
        dragging, released = self._dragging(), self._release_seek
        # At 100% Full, inspect masks and grades on original HD pixels.
        # Keep Fit, proxies, drags and playback on the existing budget.
        self.renderer.inspect_hd = bool(not self.playing and not dragging
                                        and not self.renderer.use_proxy and self.program.view.zoom >= 1.
                                        and W == pr.width and H == pr.height)
        self._release_seek = False
        # Deferred playhead changes can decode asynchronously. Explicit
        # render_program() callers (frame grabs, trim, tests) need pixels now.
        direct = (self._pending_direct and not (dragging or released)
                  and self.sender() is self._render_timer)
        # A repaint, first project draw or post-proxy settle is not a seek.
        self._pending_direct = False
        if (prepared is None and not self.playing and (dragging or released or direct)
                and not self.program.view.compare):
            targets = self.renderer.seek_targets(pr, t, dragging)
            if targets and (not direct or self.renderer.direct_seek(targets)):
                self._settle.stop()
                def signature():
                    return (self.s.project.seq_id, t if dragging else self.s.playhead, self.s.history.index,
                            len(self.s.history.states), self.renderer.use_proxy,
                            self._render_size(False), self.program.view.zoom, self._dragging())

                key = signature()

                def ready(frames):
                    if self.playing or self.s.project is not pr or key != signature():
                        return
                    if targets != self.renderer.seek_targets(pr, t, dragging):
                        self._finish_seek()
                        return
                    if direct and frames:
                        target = targets[0]
                        sig = (target.path, target.width, *target.stamp)
                        self.renderer.accept_reader(target, self._seeks.take_avc(sig, target.seconds))
                    behind = dragging and t != self.s.playhead
                    if not behind or frames:
                        self._render_program(frames or {}, sample_time=t)
                    if behind and self._dragging() and not self.playing:
                        self.request_render()

                if released and self._seeks.finish_drag(targets, ready):
                    return
                if direct:
                    self._seeks.submit(targets, ready, detach=self.renderer.detach_reader)
                else:
                    curve = None
                    if dragging and self.gpu_preview_enabled:
                        from .gpu_preview import scrub_curve
                        curve = scrub_curve(self.renderer, pr, t, targets)
                    self._seeks.submit(targets, ready, curve=curve)
                    if dragging:
                        self._drag_seek_serial = self._seeks.serial
                return
        if released:
            self._seeks.cancel()
        now = time.monotonic()
        scrub = (not self.playing and now - self._paused_at < SETTLE_MS / 1000 + 0.05
                 and abs(t - self._paused_t) * pr.fps > 1.5)
        self._paused_at, self._paused_t = (now, t) if not self.playing else (0.0, -1.0)
        if prepared is not None or released or dragging:
            scrub = dragging
        self.renderer.scrubbing = scrub
        if scrub and not dragging:
            self._settle.start()
        leaving_gpu = self.gpu_preview is not None
        if leaving_gpu:
            if self.playing and self.gpu_preview.display(self, self._render_size(True) if self.gpu_native else (W, H)):
                return
            if self.playing and self._gpu_recovery:
                self._gpu_recovery.fallback(self.gpu_preview.reason, t, self.gpu_preview.fault)
            self._end_gpu_preview()
        elif self.playing and self._gpu_recovery:
            gpu = self._gpu_recovery.poll(self, self._render_size(True) if self.gpu_native else (W, H))
            if gpu is not None:
                # The matching frame is on screen. Leave audio, clock and
                # sequence position alone when retiring the CPU readers.
                self.gpu_preview = gpu
                self.renderer.stop_streams()
                self.renderer.streaming = True
                self.gpu_preview_status = ""
                return
        if self.renderer.streaming:
            self.renderer.stream_w = max(320, min(960, W))
        if not self.playing and not self.program.view.compare:
            self.renderer.repeat_preview = self.program.view.image, self.last_frame
        self.renderer.seek_frames = prepared or {}
        # There is no retained CPU image under the DXGI surface. On handoff
        # render the current picture directly, even if the stream queue is cold.
        streaming = self.renderer.streaming
        if leaving_gpu:
            self.renderer.streaming = False
        try:
            cached = self.previews.read(t, W, H) if self.playing and not self.trim.active else None
            img, arr = cached if cached is not None else self.renderer.render(pr, t, W, H)
        except Exception as ex:
            self.statusBar().showMessage(f"Preview error: {ex}", 4000)
            return
        finally:
            self.renderer.repeat_preview = None
            self.renderer.seek_frames = {}
            if leaving_gpu:
                self.renderer.streaming = streaming
        if self.renderer.streaming and not leaving_gpu and cached is None:
            # Keep the previous presentation intact when a running decoder
            # missed the deadline. Never publish a mixed-time composite.
            check_late = self.shuttle >= 1. and 50 <= pr.clock.fps <= 60.1
            if any(event.get("pending") or (check_late and event.get("late"))
                   for event in self.renderer.stream_events):
                self.program.dropped.missed()
                return
            for event in self.renderer.stream_events:
                if event["failure"]:
                    failed = pr.clip(event["clip"])
                    name = os.path.basename(failed.path) if failed else "Video"
                    self.statusBar().showMessage(f"{name}: {event['failure']}", 4000)
                    break
        view = self.program.view
        view.aspect = pr.width / max(1, pr.height)
        view.image = img
        view.render_size = (W, H)
        view.native = (pr.width, pr.height)
        c = self.s.primary()
        view.box = self.renderer.boxes.get(c.id) if c is not None and not self.playing else None
        view.pivot = None
        if view.box is not None and c is not None:
            tk = min(max(t, c.start), c.end - 1e-4)
            view.pivot = QPointF(c.value("pos_x", tk) * W, c.value("pos_y", tk) * H)
        if view.compare:
            key = (round(self.program.ref_t, 4), W, H, self.s.history.index, len(self.s.history.states))
            if getattr(self, "_ref_key", None) != key or view.ref_image is None:
                try:
                    ref_img, ref_arr = self.renderer.render(pr, self.program.ref_t, W, H)
                    self.ref_frame = ref_arr.copy()     # ref_arr views ref_img's memory: copy before it is freed
                    view.ref_image = ref_img.copy()
                    self._ref_key = key
                    self.renderer.render(pr, t, W, H)    # restore hit boxes for the current frame
                except Exception:
                    view.ref_image = None
        if self.playing and (self.shuttle == 1. or self._paced_shuttle()) and 50 <= pr.clock.fps <= 60.1 and view.isVisible():
            # During startup the sink must be primed before presenting frame zero.
            if not self._defer_program_paint:
                view.repaint()
        else:
            view.update()
        if fs is not None and fs.isVisible():
            fs.update()
        if arr is not self.last_frame:
            self.last_frame = scope_pixels(img, arr) if arr.flags.writeable else arr
        self.scopes.set_frame(self.last_frame)
        if self.gpu_preview_enabled and not self.playing and not dragging:
            self._queue_gpu_prime()
        # playheadChanged already synchronized the controls during _tick.
        if not self.playing and (released or not self.renderer.stats.get("repeat")):
            self._sync_timecode()
        if dragging:
            self.program.tc.display(pr.clock, self.s.playhead)

    def seek(self, t):
        rate = 1 if t>=self.s.playhead else -1
        if self.playing:
            self.stop()
        self.s.set_playhead(max(0.0, t))
        self.audition.start(rate,scrub=True)
        self.timeline.ensure_visible(self.s.playhead)

    def step(self, frames):
        if self.trim.active:
            if self.trim.review:
                self.stop()
            self.trim.nudge(frames)
            return
        self.seek(self.s.playhead + frames / self.s.project.clock.fps)

    def _has_audio(self) -> bool:
        return bool(fu.audible_clips(self.s.project))

    def toggle_play(self):
        if self.trim.active:
            if self.trim.motion.isActive():
                self.trim.stop_dynamic()
            else:
                self.trim.toggle_review()
            return
        if self.playing or self._mixing:
            self.stop()
        else:
            self.shuttle = 1.0
            self.play()

    def shuttle_key(self, direction):
        if self.trim.active:
            self.trim.start_dynamic(direction)
            return
        from .shuttle import next_rate
        pending = self._mixing and (self._resume_mix or not getattr(self, "_mix_cancelled", False))
        rate = next_rate(self.shuttle if self.playing or pending else 0, direction)
        if not self.playing:
            if pending and rate != 1:
                self.stop()
            self.shuttle = float(rate)
            self.play()
            return
        self.shuttle = float(rate)
        self.play_t0 = self.s.playhead
        self.clock.restart()
        self._sync_audio_mode()

    def slow_play(self, rate):
        """Play at a fraction of the speed (K + L / K + J held), with optional stereo audition."""
        if self.trim.active:
            return
        self.shuttle = float(rate)
        if self.playing:
            self.play_t0 = self.s.playhead
            self.clock.restart()
            self._sync_audio_mode()
        else:
            self.play()

    def play(self):
        self._resolve_gpu()
        if not self.trim.review:
            self.trim.leave()
        self.source.stop()
        dur = self.s.project.duration()
        if dur <= 0:
            return
        if self.preview_end is None and self.shuttle > 0 and self.s.playhead >= dur - 0.05:
            self.s.set_playhead(0.0)
        pr = self.s.project
        if self.shuttle == 1.0 and self._mixing and getattr(self, "_mix_cancelled", False):
            # Back to normal speed while the initial J/K/L mix is still in flight.
            self._resume_mix = True
            return
        if self.shuttle == 1.0 and fu.ffmpeg_ok() and livemix.supported(pr) and livemix.has_audio(pr):
            want = livemix.keys(pr)
            todo = {k: h for k, h in want.items() if h not in self.live.files}
            if want == self.live.current or (not todo and self.live.install(pr, {})):
                self._begin_live()
            else:
                if self.gpu_preview_enabled:
                    self._prime_gpu()
                self._start_stems(todo)
            return
        if self.shuttle == 1.0 and self._has_audio() and fu.ffmpeg_ok():
            if self.mixed_version != self.s.audio_version:
                if self.gpu_preview_enabled:
                    self._prime_gpu()
                self._start_mix()
                return
            self._begin(True)
        else:
            self._begin(False)

    def _mixing_ui_done(self):
        self.statusBar().clearMessage()
        self.program.set_playing(False)

    def _start_mix(self):
        if self._mixing:
            return
        self._mixing = True
        self._mix_cancelled = False
        ver = self.s.audio_version
        out = os.path.join(self.tmp, f"mix_{ver}.wav")
        self._mix_solo = tuple(self.live.channel_solo)
        try:
            args = fu.build_audio_mix_command(self.s.project, out, self.tmp, monitor_solo=self._mix_solo)
        except Exception:
            args = None
        self.statusBar().showMessage("Preparing preview audio…")

        def job():
            # mixReady must always be sent: _mixing stays True until it arrives
            try:
                r = fu.run(args) if args else None
            except Exception:
                r = None
            if r is None or r.returncode != 0:
                self.mixReady.emit("", ver, None)
                return
            levels = None
            try:
                with wave.open(out, "rb") as w:
                    data = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, 2)
                per = 48000 // METER_RATE
                n = len(data) // per
                blk = data[: n * per].reshape(n, per, 2).astype(np.float32) / 32768
                rms = np.sqrt((blk ** 2).mean(axis=1))
                levels = 20 * np.log10(np.maximum(rms * 1.41, 1e-5))
            except Exception:
                levels = None
            self.mixReady.emit(out, ver, levels)
        threading.Thread(target=job, daemon=True).start()

    def _prime_stems(self, pr):
        """Prepare bounded pre-fader audio alongside project setup and GPU preload."""
        from .gpu_preview import shared_preview
        if (self._priming or self._mixing or self.playing or not (
                50 <= pr.clock.fps <= 60.1 or shared_preview(pr) and 23 <= pr.clock.fps <= 60.1)
                or len(pr.clips) > 2000 or not livemix.supported(pr)
                or not fu.ffmpeg_ok()):
            return
        if pr.duration() < 30 and not livemix.short_prime(pr):
            return
        tracks = pr.tracks_of("audio")
        if len(tracks) > 4 or not any(c.kind == "audio" for c in pr.clips):
            return
        todo = self.live.missing(pr)
        if not todo or livemix.REST in todo:
            return
        snapshot = Project.from_dict(pr.to_dict(), copy=False)
        self._priming = True

        def job():
            try:
                ready = self.live.render(snapshot, todo, prime=True)
            except Exception:
                ready = {}
            if self._priming:
                self.primeReady.emit(ready)
        threading.Thread(target=job, daemon=True).start()
        if any(m.vcodec == "h264" for m in pr.media.values()):
            def prepare_codec():
                try:
                    import av
                except ImportError:
                    pass
            threading.Thread(target=prepare_codec, daemon=True).start()

    def _on_prime_ready(self, made):
        if not self._priming:
            return
        # The initial native Expose paints the complete timeline. Let Qt
        # deliver it before starting the audio clock on an immediate Play.
        self._finish_prime(made, time.monotonic()+.35)

    def _finish_prime(self, made, deadline):
        if not self._priming:
            return
        window = self.windowHandle()
        if (self._prime_wait and self.isVisible() and window and not window.isExposed()
                and not self.isMinimized() and time.monotonic() < deadline):
            QTimer.singleShot(5, lambda: self._finish_prime(made, deadline))
            return
        self._priming = False
        # Recheck the current content, including edits and sequence switches.
        # Never replace the active mix or start transport on a speculative job.
        if made and not self.playing:
            self.live.install(self.s.project, made)
        if self._prime_wait:
            self._prime_wait = False
            self._mixing = False
            if self._prime_position is not None:
                if self._prime_position != (id(self.s.project), self.s.playhead, self.s.audio_version, self.s.history.index):
                    self.renderer.stop_streams()
                self._prime_position = None
            resume = self._resume_mix or not self._mix_cancelled
            self._resume_mix = self._mix_cancelled = False
            if resume:
                self.play()
            elif not self.playing:
                self.request_render()

    def _start_stems(self, todo=None):
        """Render the stems that changed (in the background), then play with the live mix."""
        if self._mixing:
            return
        self._mixing = True
        self._mix_cancelled = False
        pr = self.s.project
        if self._priming:
            self._prime_wait = True
            # Do not decode the same high-rate picture twice on an immediate
            # Play. A Stop while waiting still needs its paused picture.
            self._render_timer.stop()
            if (self.renderer.cut_scheduler and self._idle_gpu is None
                    and 50 <= pr.clock.fps <= 60.1 and not self.trim.review):
                self._prime_position = (id(pr), self.s.playhead, self.s.audio_version, self.s.history.index)
                self.renderer.stream_w = max(320, min(960, self._render_size(True)[0]))
                self.renderer._resume_layers(pr, self.s.playhead, self._seeks.take_avc)
            return
        from .gpu_preview import shared_preview
        if self.gpu_preview_enabled and shared_preview(pr):
            self.live.prime_output()
        snap = Project.from_dict(pr.to_dict(), copy=False)
        if todo is None:
            todo = self.live.missing(pr)
        self.statusBar().showMessage("Preparing preview audio…")

        def job():
            try:
                made = self.live.render(snap, todo)
            except Exception:
                made = {"__error__": ""}         # stemsReady must always be sent (see _on_stems_ready)
            self.stemsReady.emit(made)
        threading.Thread(target=job, daemon=True).start()

    def _on_stems_ready(self, made):
        self._mixing = False
        self.statusBar().clearMessage()
        cancelled = getattr(self, "_mix_cancelled", False)
        self._mix_cancelled = False
        if self._resume_mix:
            self._resume_mix = False
            self.live.install(self.s.project, made)
            self.play()
            return
        if any(not f for f in made.values()):
            if not cancelled:
                self.statusBar().showMessage("Could not render preview audio — playing silently.", 5000)
                self._begin(False)
            return
        if not self.live.install(self.s.project, made):
            if not cancelled:           # edited while rendering: render what is still missing
                self.play()
            return
        if not cancelled:
            self._begin_live()

    def _meter_solo(self, left: bool, right: bool):
        """Audio meter S buttons: hear only the soloed channel (the live mix applies it at once; a pre-mixed
        preview is mixed again)."""
        self.live.channel_solo = (left, right)
        self.mixed_version = -1
        if self.playing and not self._live_on and self._use_audio:
            self.stop()
            self.play()

    def _begin_live(self):
        self._begin(False)
        self._live_on = True
        self._live_checked = self.s.audio_version
        pr = self.s.project
        native = getattr(self.gpu_preview, "native", None) is not None
        high_rate = (self.shuttle == 1. and not self.trim.review
                     and (50 <= pr.clock.fps <= 60.1 or native))
        if high_rate:
            # Prepare the first composite before the sink starts consuming
            # samples. Do not let a slow first render advance the media clock.
            self.play_timer.stop()
            if len(pr.clips) >= 100:
                from .model import PlaybackIndex
                self._play_index = PlaybackIndex.for_frame(pr, None)
            # _start_gpu_preview has already presented this exact frame.
            if self.gpu_preview is None:
                self._defer_program_paint = True
                try:
                    self.render_program()
                finally:
                    self._defer_program_paint = False
            if not self.playing:
                return
        self.live.gpu_monitor = self.gpu_preview is not None and high_rate
        self.live.start(pr, self.s.playhead)
        if high_rate:
            self.clock.restart()
            if self.program.view.isVisible():
                self.program.view.repaint()
            self._next_frame_time = (playback_frame(pr, self.s.playhead)+1)/pr.clock.fps
            self._schedule_frame(self._next_frame_time - self._now())

    def _on_mix_ready(self, path, ver, levels):
        self._mixing = False
        self.statusBar().clearMessage()
        cancelled = getattr(self, "_mix_cancelled", False)
        self._mix_cancelled = False
        if self._resume_mix:
            self._resume_mix = False
            if ver != self.s.audio_version:
                self.play()
                return
            cancelled = False
        if not path:
            if not cancelled:
                self.statusBar().showMessage("Could not render preview audio — playing silently.", 5000)
                self._begin(False)
            return
        old = self.mix_file
        self.mix_file = path
        # the meter's S buttons changed while this was mixing: it is out of date already
        self.mixed_version = ver if getattr(self, "_mix_solo", None) == tuple(self.live.channel_solo) else -1
        self.meter_levels = levels
        self.player.setSource(QUrl.fromLocalFile(path))
        if old and old != path:
            try:
                os.remove(old)
            except OSError:
                pass
        if cancelled:
            return                          # stopped while rendering: keep the mix, stay stopped
        self._audio_pending = True
        self._begin(True, pending=True)

    def _on_media_status(self, status):
        if self._audio_pending and self.playing and status in (QMediaPlayer.MediaStatus.LoadedMedia,
                                                               QMediaPlayer.MediaStatus.BufferedMedia):
            self._audio_pending = False
            self.player.setPosition(int(self._now() * 1000))
            self.player.play()

    def _sync_audio_mode(self):
        self._next_frame_time = None
        if self._frame_alarm is not None and self.shuttle != 1.:
            self._frame_alarm.end_playback()
        self.audio_sync.reset()
        self._audio_pending = False
        self.audition.stop()
        if self.shuttle != 1.:
            self.audition.start(self.shuttle)
        elif not self._live_on and self.audition.enabled and self.mixed_version != self.s.audio_version:
            self.stop()
            self.play()
            return
        if self._live_on:
            if self.shuttle == 1.0:
                self.live.start(self.s.project, self.s.playhead)
            else:
                self.live.stop()
            return
        want = self.shuttle == 1.0 and self.mixed_version == self.s.audio_version and self.mix_file is not None
        self._use_audio = want
        if want:
            self.player.setPosition(int(self.s.playhead * 1000))
            self.player.play()
        else:
            self.player.pause()

    def _configure_gpu(self):
        from .gpu_preview import Preload, preview_mode, probe_preview, requested
        self._gpu_check_timer.stop()
        self._gpu_check = None
        self.gpu_mode = preview_mode()
        self.gpu_device = self.gpu_preview_status = ""
        self.gpu_preview_enabled = False
        self.renderer.gpu_formats = None
        if self.gpu_mode == "off" or not requested():
            return
        if self.gpu_mode == "auto":
            self._gpu_check = Preload.pool.submit(probe_preview)
            self._gpu_check_timer.start()
        else:
            self.gpu_preview_enabled = True
        Preload.pool.submit(Preload.warm_runtime)

    def _resolve_gpu(self):
        from .gpu_preview import preview_policy, requested
        result = self._gpu_check
        if result is None or not result.done():
            return
        self._gpu_check_timer.stop()
        self._gpu_check = None
        adapter, formats = result.result()
        enabled, allowed = preview_policy(self.gpu_mode, requested(), formats)
        self.gpu_device = (f"{adapter} · {', '.join(sorted(formats)).upper()}"
                           if enabled else "No supported D3D11 video decoder")
        self.gpu_preview_enabled = enabled
        self.renderer.gpu_formats = allowed
        if enabled and self.s.project.clips and hasattr(self, "program") and not self.playing:
            # Auto detection may finish after the project was opened. Start
            # immediately rather than waiting out the interactive seek debounce.
            self._prime_gpu(opening=True)

    def set_gpu_native(self, enabled):
        self.set_gpu_cap("native" if enabled else "fit")

    def set_gpu_cap(self, cap):
        if cap not in ("fit", "qhd", "dci", "native"):
            return
        enabled = cap != "fit"
        self.stop()
        self.gpu_cap = cap if enabled else "native"
        self.settings.setValue("gpu_preview_cap", self.gpu_cap)
        self._drop_idle_gpu()
        self.gpu_native = bool(enabled)
        self.settings.setValue("gpu_native_preview", self.gpu_native)
        self._queue_gpu_prime()

    def set_gpu_mode(self, mode):
        if mode not in ("auto", "on", "off") or os.getenv("ASTROCUT_GPU_PREVIEW") in ("0", "1"):
            return
        recent.settings().setValue("gpu_preview_mode", mode)
        self.stop()
        self._drop_idle_gpu()
        self.timeline.close_waves()
        self._configure_gpu()
        if self.gpu_preview_enabled:
            self._queue_gpu_prime()
        self.request_render()

    def _queue_gpu_prime(self):
        if (self.gpu_preview_enabled and not self.playing
                and not self._dragging() and not self._seeks.closed):
            # Do not postpone binding a decoder already warming during load.
            delay = 16 if self._idle_gpu and self._idle_gpu.ahead else 120
            self._gpu_prime_timer.start(delay)

    def _prime_gpu(self, opening=False):
        from .gpu_preview import ProgramGPU, requested
        if (self.playing or not self.gpu_preview_enabled or not requested()
                or self._dragging() or self._seeks.closed):
            return
        gpu = self._idle_gpu
        try:
            size = self._render_size(True)
            if gpu is not None and not gpu.current(self, size):
                self._drop_idle_gpu()
                gpu = None
            if gpu is not None and gpu.widget is not None:
                gpu.paused(self, size)
                return
            if gpu is None:
                gpu = ProgramGPU()
                if not gpu.prime(self, size, opening=opening):
                    return
                self._idle_gpu = gpu
                self._gpu_expiry.start(6000)
            if opening or not gpu.ahead.ready():
                self._gpu_prime_timer.start(16)
            elif not gpu.finish_prime(self, size):
                self._drop_idle_gpu()
            else:
                gpu.paused(self, size)
        except Exception:
            self._drop_idle_gpu()

    def _drop_idle_gpu(self):
        self._gpu_prime_timer.stop()
        self._gpu_expiry.stop()
        if self._idle_gpu is not None:
            idle, self._idle_gpu = self._idle_gpu, None
            idle.stop()

    def _end_gpu_preview(self, keep=False):
        if self.gpu_preview is not None:
            gpu, self.gpu_preview = self.gpu_preview, None
            self.renderer.stats.pop("gpu", None)
            self.renderer.stats.pop("adapter", None)
            self._drop_idle_gpu()
            if keep and not gpu.reason and self.gpu_preview_enabled:
                gpu.cancel_preload()
                gpu.release_cover()
                gpu._close_scopes()
                gpu.widget.hide()
                self._idle_gpu = gpu
                self._gpu_expiry.start(6000)
            else:
                gpu.stop()
            self.gpu_preview_status = gpu.reason or f"D3D11 · {gpu.display_mode} · {gpu.frames} frames"

    def _start_gpu_preview(self):
        from .gpu_preview import ProgramGPU, Recovery, requested
        self._gpu_prime_timer.stop()
        idle, self._idle_gpu = self._idle_gpu, None
        self._gpu_expiry.stop()
        size = self._render_size(True)
        allowed = self.shuttle == 1 and self.gpu_preview_enabled and requested()
        if getattr(self, "_gpu_recovery", None):
            self._gpu_recovery.cancel()
        self._gpu_recovery = Recovery() if allowed else None
        self.gpu_preview_status = ""
        if idle is not None:
            if allowed and idle.widget is None and idle.ahead is not None:
                if not idle.ahead.ready() and idle.current(self, size):
                    # Do not discard the first warmup and open a second cold
                    # decoder synchronously on Play. Recovery owns the job.
                    self._gpu_recovery.pending = idle
                    return
                try:
                    idle.finish_prime(self, size)
                except Exception:
                    idle.stop()
            if allowed and idle.can_resume(self, size):
                idle.reused = idle.frames > 0
                idle.frames = 0
                if idle.display(self, size):
                    self.gpu_preview = idle
                    return
            idle.stop()
        if allowed:
            gpu = ProgramGPU()
            if gpu.display(self, size):
                self.gpu_preview = gpu
            else:
                self.gpu_preview_status = gpu.reason
                self._gpu_recovery.fallback(gpu.reason, self.s.playhead, gpu.fault)
                gpu.stop()

    def _begin(self, with_audio, pending=False):
        self._end_gpu_preview()
        if self.shuttle != 1:
            self._drop_idle_gpu()
        self.program.adaptive.reset(self.program.quality.currentIndex())
        self.audio_sync.reset()
        if self.shuttle < 0 or self.shuttle > 1.:
            # Launch the first audio block while the video decoder warms.
            self.audition.start(self.shuttle)
        pr = self.s.project
        if self.shuttle > 0:
            # GPU decode-ahead streams: start them now and let the clock start when their first frames are in
            self.renderer.streaming = True
            self.renderer.shuttle_stride = max(1, int(self.shuttle))
            self.renderer.stream_w = max(320, min(960, self._render_size(True)[0]))
            self.previews.refresh()
            if self.gpu_preview_enabled or self._idle_gpu is not None:
                self._start_gpu_preview()
                if self.gpu_preview is not None:
                    self.renderer.stop_streams()
                    self.renderer.streaming = True
            if self.gpu_preview is None and playback_frame(pr, self.s.playhead) not in self.previews.valid:
                self.renderer.warm(pr, self.s.playhead, timeout=.35 if self.renderer.cut_scheduler else 0.,
                                   bridge=self.shuttle == 1. and not self.trim.review,
                                   take_seek=self._seeks.take_avc)
                if self.renderer.cut_scheduler and self.shuttle == 1. and not self.trim.review:
                    self.renderer.preroll(pr, self.s.playhead, speed=self.shuttle)
        if self.shuttle == 1. and not self.trim.review and 50 <= pr.clock.fps <= 60.1:
            # A queued paused render or full timeline repaint after opening
            # may take several frame periods. Finish that UI work before
            # starting either clock. Do not dispatch input or nested timers.
            self._render_timer.stop()
            self._settle.stop()
            if self._opening_edit:
                self._opening_edit = False
                QApplication.sendPostedEvents(self, QEvent.Type.LayoutRequest)
                QApplication.sendPostedEvents(self, QEvent.Type.UpdateRequest)
        self.playing = True
        self.clip_mixer.playing = True
        self.play_t0 = self.s.playhead
        if self.shuttle < 0:
            # Fill the first reverse window before either monitor clock runs.
            self._render_program()
        self.clock.start()
        self.frame_gaps = FrameGaps()
        self.program.dropped.reset()       # the dropped frame indicator starts again with each playback
        self.program.set_playing(True)
        self._use_audio = with_audio
        if 0 < self.shuttle < 1.:
            self.audition.start(self.shuttle)
        if with_audio and not pending:
            self.player.setPosition(int(self.play_t0 * 1000))
            self.player.play()
        self._next_frame_time = None
        if self.shuttle < 0 and self._paced_shuttle():
            self._next_frame_time = self.play_t0 + self.shuttle / pr.clock.fps
            self._schedule_frame(1. / pr.clock.fps)
        else:
            self.play_timer.start(1)

    def _schedule_frame(self, remaining):
        delay = max(1, min(50, math.ceil(remaining * 1000)))
        if (self._frame_alarm is not None and (50 <= self.s.project.clock.fps <= 60.1
                or getattr(self.gpu_preview, "native", None) and 23 <= self.s.project.clock.fps <= 60.1)
                and self._frame_alarm.start(min(.05, max(.0001, remaining)))):
            # The Windows wait callback can sit in the worker queue past
            # the deadline. Keep an independent Qt wake-up one ms behind.
            if self.playing:
                self._frame_alarm.begin_playback()
            delay += 1
        self.play_timer.start(delay)

    def _play_timeout(self):
        # Whichever woke us first owns this deadline. A stale notification
        # still has to pass the media-clock check before it can draw.
        self.play_timer.stop()
        if self._frame_alarm is not None and self._frame_alarm.armed:
            self._frame_alarm.disarm()
        if not self.playing:
            return
        try:
            self._dispatch_frame()
        except Exception:
            if self._frame_alarm is not None:
                self._frame_alarm.stop()
            raise

    def _paced_shuttle(self):
        return (not self.trim.review and self.shuttle in (-8., -4., -3., -2., -1., 2., 3., 4., 8.)
                and 50 <= self.s.project.clock.fps <= 60.1)

    def _dispatch_frame(self):
        deadline = self._next_frame_time
        if deadline is not None and (self.shuttle == 1. or self._paced_shuttle()) and not self.trim.review:
            remaining = (deadline - self._now()) / self.shuttle
            if 0 < remaining < .05:
                self._schedule_frame(remaining)
                return
        self._next_frame_time = None
        if ((self.shuttle == 1. or self._paced_shuttle()) and not self.trim.review
                and (50 <= self.s.project.clock.fps <= 60.1 or getattr(self.gpu_preview, "native", None))):
            with presentation_priority():
                pr = self.s.project
                if len(pr.clips) >= 100:
                    from .model import PlaybackIndex
                    self._play_index = PlaybackIndex.for_frame(pr, getattr(self, "_play_index", None))
                    pr._frame_index = self._play_index
                    try:
                        self._tick()
                    finally:
                        pr._frame_index = None
                else:
                    self._tick()
        else:
            self._tick()
        if not self.playing:
            return
        if self._paced_shuttle():
            fps = self.s.project.clock.fps
            step = self.shuttle / fps
            index = math.floor((self.s.playhead-self.play_t0)/step + 1e-6)
            self._next_frame_time = self.play_t0 + (index+1)*step
            self._schedule_frame((self._next_frame_time-self._now())/self.shuttle)
            return
        delay = 15
        if self.shuttle and self.shuttle != 1. and not self.trim.review:
            spent = (self._now()-self.s.playhead)/self.shuttle
            delay = max(1, min(16, 16-round(spent*1000)))
        if self.shuttle == 1. and not self.trim.review:
            # Anchor every deadline to the playback clock. A fixed 15 ms
            # period draws duplicate frames and produces 30 ms gaps at 60 Hz.
            fps = self.s.project.clock.fps
            boundary = (playback_frame(self.s.project, self.s.playhead) + 1) / fps
            self._next_frame_time = boundary
            self._schedule_frame(boundary - self._now())
            return
        self.play_timer.start(delay)

    def _now(self):
        return max(0.0, self.play_t0 + self.clock.nsecsElapsed() / 1e9 * self.shuttle)

    def _align_audio(self, t):
        heard, mode = None, "silent"
        if self.shuttle != 1.:
            mode = "shuttle"
        elif self._live_on and self.live.running:
            mode = "live" if self.live.has_output() else "no output"
            if mode == "live":
                heard = self.live.position()
        elif self._use_audio:
            mode = "pending"
            if not self._audio_pending and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                heard, mode = self.player.position()/1000, "player"
        seek = self.audio_sync.observe(time.monotonic(), t, heard, self.s.project.clock.fps, mode)
        if seek is not None:
            if mode == "live":
                self.live.seek(seek)
            else:
                self.player.setPosition(round(seek*1000))

    def _tick(self):
        started = time.perf_counter_ns()
        t = self._now()
        if self._paced_shuttle() and t > 0.:
            # One exact source stride per display interval. Use the elapsed
            # clock, never accumulate callback or render time in the rate.
            step = self.shuttle / self.s.project.clock.fps
            t = self.play_t0 + math.floor((t-self.play_t0)/step + 1e-6)*step
        if self.trim.review and t >= self.trim.review[1]:
            self.audio_sync.reset()
            t = self.play_t0 = self.trim.review[0]
            self.clock.restart()
            if self._live_on:
                self.live.seek(t)
            if self._use_audio:
                self.player.setPosition(round(t * 1000))
                if not self._audio_pending:
                    self.player.play()
        pr = self.s.project
        dur = pr.duration()
        if self.preview_end is not None and t >= self.preview_end:
            end = self.preview_end
            self.stop()
            self.s.set_playhead(min(dur, end))
            return
        if self.gpu_preview is None and self.renderer.streaming and playback_frame(pr, t) not in self.previews.valid:
            self.renderer.preroll(pr, t, speed=self.shuttle)
        if t >= dur or (self.shuttle < 0 and t <= 0):
            self.stop()
            self.s.set_playhead(min(max(t, 0.0), dur))
            return
        self._align_audio(t)
        if self._live_on and self.live.running:
            l, r = self.live.levels(pr, t, METER_RATE)
            self.meter.set_levels(l, r)
            self.mixer.master.set_levels(l, r)
        if self.meter_levels is not None and self._use_audio:
            i = int(t * METER_RATE)
            if 0 <= i < len(self.meter_levels):
                l, r = self.meter_levels[i]
                self.meter.set_levels(float(l), float(r))
                self.mixer.master.set_levels(float(l), float(r))
        tl = self.timeline
        if tl.x_of(t) > tl.width() - 40:
            tl.offset = t - 0.05 * tl.visible_seconds()
            self.timeline_panel.sync_scroll()
        adaptive = self.program.adaptive
        if adaptive.enabled:
            previous = adaptive.level, adaptive.reason
            if self.shuttle == 1. and not self.trim.review:
                adaptive.sample(self.clock.elapsed()/1000., int(t * pr.clock.fps + 1e-6),
                                gpu=getattr(self.gpu_preview, "native", None), fps=pr.clock.fps,
                                submission_ms=getattr(self.gpu_preview, "last_ms", 0.))
            else:
                adaptive.reset(self.program.quality.currentIndex(), "Shuttle or loop")
            if previous != (adaptive.level, adaptive.reason):
                self.program.update_quality_tip()
        if abs(self.shuttle) == 1.0:           # real time: frames skipped between two ticks were dropped
            self.program.dropped.frame(int(t * pr.clock.fps + 1e-6), 1 if self.shuttle > 0 else -1)
        else:
            self.program.dropped.last = None
        # Qt flushes dirty siblings on synchronous Program repaint. Queue
        # only the timeline strips until the image has reached Program.
        defer = (self.shuttle == 1. or self._paced_shuttle()) and 50 <= pr.clock.fps <= 60.1
        if defer:
            tl.pending_strips = []
        try:
            self._rendering_tick = True
            try:
                self.s.set_playhead(t)
            finally:
                self._rendering_tick = False
            self._render_timer.stop()
            self.render_program()
            if defer and self.shuttle == 1. and not self.trim.review and self.playing:
                self.frame_gaps.record(t, started, time.perf_counter_ns(), tl.paint_ns)
            else:
                self.frame_gaps.last = None
        finally:
            if defer:
                strips, tl.pending_strips = tl.pending_strips, None
                for rect in strips:
                    if pr._frame_index is not None:
                        tl.update_strip(rect)
                    else:
                        tl.update(rect)

    def stop(self):
        if self._gpu_recovery:
            self._gpu_recovery.cancel()
            self._gpu_recovery = None
        self._end_gpu_preview(keep=self.playing)
        self._play_index = None
        self.timeline.clear_strip()
        if self._frame_alarm is not None:
            self._frame_alarm.stop()
        self.audio_sync.reset()
        self._seeks.cancel()
        self._release_seek = False
        self.audition.stop()
        self.preview_end = None
        if self.trim.motion.isActive():
            self.trim.stop_dynamic()
            return
        if self.trim.review:
            self.trim.end_review()
        self._resume_mix = False
        if self._mixing:
            if self._prime_position is not None:
                self.renderer.stop_streams()
                self._prime_position = None
            self._mix_cancelled = True     # stopped while preview audio was still rendering: don't start later
            self._mixing_ui_done()
        if self._timeline_assets_pending:
            self._timeline_assets_pending = False
            self.timeline.update()
        if not self.playing:
            return
        self.playing = False
        self._live_on = False
        self.live.stop()
        self._audio_pending = False
        self.play_timer.stop()
        self.player.pause()
        self.renderer.streaming = False
        self.renderer.stop_streams()
        self.program.set_playing(False)
        self.program.adaptive.reset(self.program.quality.currentIndex())
        self.program.update_quality_tip()
        self.meter.reset()
        self.mixer.master.reset()
        self.mixer.playback_stopped()
        self.clip_mixer.playback_stopped()
        if any(c.follow_track for c in self.s.project.clips):
            # Audio-follow cuts keep the active mix running until stop.
            self.mixed_version = -1
        self.request_render()

    # ================================================================ phụ đề
    def import_srt(self, p: str = ""):
        if not p:
            p, _ = QFileDialog.getOpenFileName(self, "Choose Caption File", self.settings.value("media_dir", ""),
                                               "Captions (*.srt)")
        if not p:
            return
        with open(p, "rb") as f:
            subs = parse_srt(decode_srt(f.read()))
        if not subs:
            QMessageBox.warning(self, "Captions", "Could not read the caption file.")
            return
        self._add_captions(subs)

    def _add_captions(self, subs):
        pr = self.s.project
        tr = self.captions.caption_track()
        if any(c.track_id == tr.id for c in pr.clips):
            tr = Track("caption", f"Captions {len(pr.tracks_of('caption')) + 1}")
            pr.tracks.insert(0, tr)
        n = 0
        for a, b, body, *_ in subs:
            if b - a >= MIN_CLIP and body.strip():
                c = self.captions.new_caption(a, b - a, body.strip(), tr)
                c.track_id = tr.id
                pr.clips.append(c)
                n += 1
        self.s.structure()
        self.captions.reload()
        self.statusBar().showMessage(f"Added {n} captions to track {tr.name}", 5000)

    def export_srt(self, p: str = "", track_id=None):
        from . import export_settings as es
        pr = self.s.project
        tracks = es.caption_tracks(pr)
        visible = [key for key, _ in tracks if not pr.track(key).hidden]
        if p and track_id is None and len(visible) == 1:
            track_id = visible[0]
        if track_id is None and (len(tracks) > 1 or (tracks and not visible)):
            choice, ok = QInputDialog.getItem(self, "Export Captions", "Caption Track",
                                               [name for _, name in tracks], 0, False)
            if not ok:
                return
            track_id = next(key for key, name in tracks if name == choice)
        cues = es.caption_cues(pr, 0, pr.duration(), track_id)
        if not cues:
            QMessageBox.information(self, "Captions", "There are no captions on the selected track.")
            return
        if not p:
            base = os.path.splitext(self.s.path)[0] if self.s.path else os.path.expanduser("~/phude")
            p, _ = QFileDialog.getSaveFileName(self, "Export Captions", base + ".srt", "Captions (*.srt)")
        if p:
            temp = es.temp_output(p)
            try:
                if os.path.abspath(p).casefold() in es.source_paths(pr):
                    raise ValueError("Cannot replace source media.")
                with open(temp, "x", encoding="utf-8") as f:
                    f.write(make_srt(cues))
                es.finalize([(temp, p)], True)
                self.statusBar().showMessage(f"Saved {p}", 4000)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Export Captions", str(exc))
            finally:
                es.discard(temp)

    def transcribe(self, target="captions"):
        """Speech to Text. Always stores the word-timed transcript (Text panel); target "captions" also
        adds caption clips."""
        if not self._has_audio():
            QMessageBox.information(self, "Speech to Text", "The timeline has no audio to transcribe.")
            return
        engine = None
        try:
            import faster_whisper  # noqa: F401
            engine = "faster"
        except ImportError:
            try:
                import whisper  # noqa: F401
                engine = "openai"
            except ImportError:
                pass
        if engine is None:
            QMessageBox.information(
                self, "Speech to Text",
                "Speech to Text uses a Whisper model that runs locally on your computer (free, works offline "
                "once the model is downloaded).\n\nInstall it once with:\n    pip install faster-whisper\n\n"
                "then restart AstroCut.")
            return
        lang, ok = QInputDialog.getItem(self, "Speech to Text", "Spoken language:",
                                        ["Vietnamese", "English", "Auto-detect"], 0, False)
        if not ok:
            return
        size, ok = QInputDialog.getItem(self, "Speech to Text", "Model (larger = more accurate, slower):",
                                        ["small", "base", "medium", "large-v3"], 0, False)
        if not ok:
            return
        code = {"Vietnamese": "vi", "English": "en"}.get(lang)
        self._stt_target = target
        wav = os.path.join(self.tmp, "stt.wav")
        args = fu.build_audio_mix_command(self.s.project, wav, self.tmp)
        self.statusBar().showMessage("Transcribing… (the first run downloads the model and may take a few minutes)")

        def job():
            try:
                r = fu.run(args)
                if r.returncode != 0:
                    raise RuntimeError("Could not mix audio")
                wav16 = os.path.join(self.tmp, "stt16.wav")
                fu.run([fu.FFMPEG, "-y", "-v", "error", "-i", wav, "-ac", "1", "-ar", "16000", wav16])
                subs = []
                if engine == "faster":
                    from faster_whisper import WhisperModel
                    model = WhisperModel(size, device="auto", compute_type="int8")
                    segs, _ = model.transcribe(wav16, language=code, vad_filter=True, word_timestamps=True)
                    subs = [(s.start, s.end, s.text.strip(), [(w.start, w.end, w.word) for w in (s.words or [])])
                            for s in segs]
                else:
                    import whisper
                    model = whisper.load_model(size)
                    res = model.transcribe(wav16, language=code, word_timestamps=True)
                    subs = [(s["start"], s["end"], s["text"].strip(),
                             [(w["start"], w["end"], w["word"]) for w in s.get("words", [])])
                            for s in res["segments"]]
                self.transcribeDone.emit(subs, "")
            except Exception as ex:
                self.transcribeDone.emit([], str(ex))
        threading.Thread(target=job, daemon=True).start()

    def _on_transcribed(self, subs, err):
        if err:
            QMessageBox.warning(self, "Speech to Text", f"Transcription error:\n{err}")
            return
        if not subs:
            self.statusBar().showMessage("No speech was detected.", 5000)
            return
        self.s.project.transcript = tx.from_segments(subs)
        self.s.project.mark_transcribed()
        if getattr(self, "_stt_target", "captions") == "text":
            self.s.commit()
            self.text_panel.reload(force=True)
            self.show_panel("text")
            self.statusBar().showMessage("Transcript ready — select words to set In / Out, Delete to cut them.",
                                         6000)
            return
        self._add_captions(subs)
        self.set_workspace("Captions")

    # ================================================================ xuất
    def delivery_dialog(self, dialog):
        self.stop()
        d=dialog(self)
        d.exec()
        d.deleteLater()

    def export_video(self, *, quick=False):
        if not fu.ffmpeg_ok():
            self._warn_ffmpeg()
            return
        if self.s.project.duration() <= 0:
            QMessageBox.information(self, "Export Media", "The timeline is empty.")
            return
        self.stop()
        self.s.check_offline()
        off = self.offline_in_sequence()
        if off:
            names = sorted({c.path for c in off})
            if any(getattr(self.s.project.media.get(c.path), "proxy", "") for c in off):
                names.insert(0, "Full resolution missing. Attached proxies cannot replace missing originals. Relink before proxy review.")
            r = QMessageBox.question(self, "Export Media",
                                     f"{len(off)} clip{'s' if len(off) != 1 else ''} in this sequence "
                                     f"{'are' if len(off) != 1 else 'is'} Media Offline (file moved or deleted):\n\n"
                                     + "\n".join(names[:10]) + ("\n…" if len(names) > 10 else "") +
                                     "\n\nThey export as red \"Media Offline\" frames and silence. Export anyway?\n"
                                     "(Choose No, then right-click them in the Project panel > Link Media….)")
            if r != QMessageBox.StandardButton.Yes:
                return
        base = os.path.splitext(os.path.basename(self.s.path))[0] if self.s.path else "video"
        folder = self.settings.value("export_dir", os.path.join(os.path.expanduser("~"), "Videos"))
        pm = QPixmap.fromImage(self.program.view.image) if self.program.view.image is not None else None
        d = ExportDialog(self.s.project, folder, base, pm, self, playhead=self.s.playhead, settings=self.settings,
                         reserved=self.queue.reserved())
        if quick:
            d.quick_mode()
        d.queued.connect(self._queue_export)
        d.export_now.connect(self._export_now)
        d.exec()
        d.deleteLater()

    def _export_now(self, settings):
        """The Export button: encode now in a modal "Encoding" window (Premiere), then list the file in the
        Export Queue panel (Quality Check, Open Folder)."""
        self.settings.setValue("export_dir", os.path.dirname(settings["out"]))
        project = self.s.project
        job = ExportJob(project.to_dict(), settings)
        ok, msg = EncodingDialog(job, project.seq_name, self).run()
        if ok:
            self.queue.add(project, settings, finished_out=msg, completed=job)
            self.statusBar().showMessage(f"Export complete: {os.path.basename(msg)}", 6000)
        elif msg == "Cancelled":
            self.statusBar().showMessage("Export cancelled", 5000)
        else:
            QMessageBox.warning(self, "Export Media", msg[:1500])

    def _exported(self, settings):
        """Import into project (Export Settings option) once the file exists."""
        if settings.get("import") and os.path.isfile(settings["out"]):
            self.s.import_files([settings["out"]])

    def _queue_export(self, settings):
        self.settings.setValue("export_dir", os.path.dirname(settings["out"]))
        self.queue.add(self.s.project, settings)
        self.show_panel("queue")
        self.statusBar().showMessage("Added to the export queue — you can keep editing.", 5000)

    def export_frame(self):
        pr = self.s.project
        base = os.path.splitext(self.s.path)[0] if self.s.path else os.path.expanduser("~/khunghinh")
        p, _ = QFileDialog.getSaveFileName(self, "Export Frame", f"{base}_{pr.clock.show(self.s.playhead).replace(':', '-')}.png",
                                           "PNG (*.png);;JPEG (*.jpg)")
        if not p:
            return
        r = Renderer(export=True)
        try:
            img, _ = r.render(pr, self.s.playhead, pr.width, pr.height)
            img.save(p)
            self.statusBar().showMessage(f"Saved {p}", 4000)
        finally:
            r.clear()

    def youtube_chapters(self):
        ms = sorted(self.s.project.markers, key=lambda m: m["t"])
        if not ms:
            QMessageBox.information(self, "YouTube Chapters", "Add a marker (M) at the start of each chapter, name it, then run "
                                                            "this command again.")
            return
        lines = []
        if ms[0]["t"] > 0.5:
            lines.append("00:00 Intro")
        for m in ms:
            t = int(m["t"])
            stamp = f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"
            lines.append(f"{stamp} {m['name']}")
        txt = "\n".join(lines)
        QApplication.clipboard().setText(txt)
        QMessageBox.information(self, "YouTube Chapters", "Copied. Paste this into your video description:\n\n" + txt)

    def measure_loudness(self):
        from .panels.loudness import LoudnessDialog
        if not hasattr(self, "meter_dialog"):
            self.meter_dialog = LoudnessDialog(self.s, self.essential_sound.lufs, self)
        self.meter_dialog.show()
        self.meter_dialog.raise_()
        self.meter_dialog.measure()

    def show_shortcuts(self):
        dlg = shortcuts.ShortcutsDialog(self.shortcut_reg, self)
        dlg.exec()
