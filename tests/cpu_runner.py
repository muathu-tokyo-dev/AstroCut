"""Launch a single manual test with software codecs and in-memory Qt media endpoints.

No application imports before installing the guard. Child UI tests must use this
same entry point. The hardware-only checks remain available outside run_all.
"""
import os
import re
import runpy
import sys
from pathlib import Path

script, repo, scratch = sys.argv[1:4]
if Path(script).stem == "mic_test" or not os.environ.get("ASTROCUT_SETTINGS", "").endswith(".ini"):
    sys.exit("Need isolated INI and a device-free test")
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_OPENGL="software",
                  OPENCV_OPENCL_RUNTIME="disabled", ASTROCUT_HW_DECODE="0",
                  ASTROCUT_CPU_RUNNER="1")
sys.path[:0] = [repo, str(Path(script).resolve().parent)]
sys.argv.pop(0)

from PyQt6 import QtMultimedia as media
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QDesktopServices


class Output(QObject):
    level = 1.

    def setVolume(self, value):
        self.level = value

    def volume(self):
        return self.level


class Player(QObject):
    mediaStatusChanged = pyqtSignal(object)
    MediaStatus = media.QMediaPlayer.MediaStatus
    PlaybackState = media.QMediaPlayer.PlaybackState
    rate, pos, track = 1., 0, 0
    state = PlaybackState.StoppedState
    tracks = ()

    def setAudioOutput(self, output):
        self.output = output

    def setSource(self, url):
        self.state = self.PlaybackState.StoppedState
        self.pos = self.track = 0
        self.tracks = ()
        if url.isLocalFile() and Path(url.toLocalFile()).is_file():
            import json
            info = fu.run([fu.FFPROBE, "-v", "error", "-select_streams", "a",
                           "-show_entries", "stream=index", "-of", "json", url.toLocalFile()])
            self.tracks = json.loads(info.stdout or b"{}").get("streams", [])
            self.mediaStatusChanged.emit(self.MediaStatus.LoadedMedia)

    def audioTracks(self):
        return self.tracks

    def activeAudioTrack(self):
        return self.track

    def setActiveAudioTrack(self, index):
        self.track = index

    def setPlaybackRate(self, rate):
        self.rate = rate

    def playbackRate(self):
        return self.rate

    def setPosition(self, pos):
        self.pos = pos

    def position(self):
        return self.pos

    def playbackState(self):
        return self.state

    def play(self):
        self.state = self.PlaybackState.PlayingState

    def pause(self):
        self.state = self.PlaybackState.PausedState


class Devices:
    @staticmethod
    def audioInputs():
        return []

    @staticmethod
    def defaultAudioOutput():
        return Devices()

    def isNull(self):
        return True


def blocked(*args, **kwargs):
    print("DEVICE_BLOCKED", file=sys.stderr, flush=True)
    raise RuntimeError("Device access blocked in CPU runner")


def audit(event, args):
    if event == "subprocess.Popen" and re.search(
            r"(?i)(?:^|\s)-(?:hwaccel|init_hw_device|encoders)\b|_(?:qsv|nvenc|amf|cuvid)\b| -f (?:dshow|wasapi)\b",
            str(args[1])):
        blocked()


media.QMediaPlayer, media.QAudioOutput, media.QMediaDevices = Player, Output, Devices
media.QAudioInput = media.QAudioSource = media.QAudioSink = media.QMediaCaptureSession = blocked
QDesktopServices.openUrl = blocked
sys.addaudithook(audit)

from editor import recent


# Individual tests may select their own INI. Fail before constructing native settings.
_original_settings = recent.settings
_scratch = Path(scratch).resolve()


def isolated_settings():
    path = Path(os.environ.get("ASTROCUT_SETTINGS", "")).resolve()
    if path.suffix.lower() != ".ini" or not path.is_relative_to(_scratch):
        raise RuntimeError("Expected an INI inside the test scratch directory")
    store = _original_settings()
    if store.format() != recent.QSettings.Format.IniFormat or Path(store.fileName()).resolve() != path:
        raise RuntimeError("Unexpected settings backend")
    return store


recent.settings = isolated_settings
from editor import playback, ffmpeg_utils as fu
import cv2

capture = cv2.VideoCapture


def software_capture(path, *args, **kwargs):
    # Allow only an explicit bounded CPU thread count, never a device or HW option.
    cpu_threads = (len(args) == 2 and args[0] == cv2.CAP_FFMPEG and type(args[1]) is list
                   and len(args[1]) == 2 and args[1][0] == cv2.CAP_PROP_N_THREADS
                   and type(args[1][1]) is int and 1 <= args[1][1] <= 16)
    if isinstance(path, int) or (len(args) > 1 and not cpu_threads) or "params" in kwargs:
        blocked()
    return capture(path, *args, **kwargs)


cv2.VideoCapture = software_capture
# o5 and t6 deliberately change the preference. Keep the actual backend isolated.
playback.hw_args = lambda: []
playback.hw_capture = lambda path: (software_capture(path), False)
fu.available_encoders = lambda: []
print("CPU_RUNNER Qt=fake output=null capture=off codecs=software", flush=True)
runpy.run_path(script, run_name="__main__")
