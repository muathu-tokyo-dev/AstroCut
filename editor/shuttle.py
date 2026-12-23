"""Bounded stereo audition. Decoder latency never drives either monitor clock."""
from pathlib import Path
from PyQt6.QtCore import QObject, QProcess, QTimer
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from . import ffmpeg_utils as fu

SR = 48000


def next_rate(rate, direction):
    return direction * next((n for n in (1, 2, 3, 4) if n > rate * direction), 8)


def command(win, source, lo, hi, rate, pitch, hz=SR, channels=2, encoding="s16le"):
    chain = ["aresample=48000"]
    if rate < 0:
        chain.append("areverse")
    if pitch:
        chain.extend(fu.atempo_chain(abs(rate)))
    else:
        chain.extend([f"asetrate={round(SR*abs(rate))}", "aresample=48000"])
    if source:
        factor = source.media.fps/source.media.native_fps if source.media.native_fps else 1.
        args = [fu.FFMPEG,"-v","error","-ss",str(lo*factor),"-t",str((hi-lo)*factor),
                "-i",source.media.path,"-map",f"0:a:{source.audio_stream}","-af",
                ",".join(["aresample=48000",f"asetrate={round(SR*factor)}"]+chain)]
    else:
        args = fu.build_audio_mix_command(win.s.project,"-",win.tmp,lo,hi,monitor_solo=win.live.channel_solo, audition=True)
        i = args.index("-map")
        script = Path(args[i-1])
        with script.open("a",encoding="utf8") as f:
            f.write(";\n"+args[i+1]+",".join(chain)+"[audition]")
        args = args[:i]+["-map","[audition]"]
    return args+["-ar", str(hz), "-ac", str(channels), "-f", encoding, "pipe:1"]


def output(parent):
    fmt = QAudioFormat()
    fmt.setSampleRate(SR)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    device = QMediaDevices.defaultAudioOutput()
    if device.isNull():
        return None
    if not device.isFormatSupported(fmt):
        fmt = device.preferredFormat()
        if not fmt.isValid():
            return None
    sink = QAudioSink(device, fmt, parent)
    sink.setBufferSize(fmt.bytesForDuration(100000))
    return sink


class Shuttle(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.proc = self.sink = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pump)
        self.blocks = []
        self.scrub = self.enabled = self.pitch = False
        self.generation = 0
        self.hz, self.frame_bytes = SR, 4
        self.encoding = "s16le"
        self.channels = 2

    def stop(self):
        self.generation += 1
        self.timer.stop()
        self.blocks.clear()
        if self.proc:
            self.proc.kill()
            self.proc = None
        if self.sink:
            self.sink.reset()
            self.sink.deleteLater()
            self.sink = None

    def start(self, rate, source=None, scrub=False):
        self.stop()
        if not (self.scrub if scrub else self.enabled) or not rate:
            return
        if source:
            if not source.media or not source.media.has_audio:
                return
            self.duration = source._dur()
            self.clock = lambda: source.t0 + rate*source.clock.elapsed()/1000
            start = source.t
        else:
            if not self.win._has_audio():
                return
            self.duration = self.win.s.project.duration()
            self.clock = self.win._now
            start = self.win.s.playhead
        self.sink = output(self)
        if not self.sink:
            return
        self.hz, self.frame_bytes, self.channels, self.encoding = SR, 4, 2, "s16le"
        if hasattr(self.sink, "format"):
            fmt = self.sink.format()
            self.hz, self.frame_bytes = fmt.sampleRate(), fmt.bytesPerFrame()
            self.channels = fmt.channelCount()
            self.encoding = {"Int16": "s16le", "Float": "f32le", "Int32": "s32le",
                             "UInt8": "u8"}[fmt.sampleFormat().name]
        self.sink.setVolume(self.win.audio_out.volume())
        self.dev = self.sink.start()
        if self.dev is None:
            self.stop()
            return
        self.source,self.rate,self.once = source,rate,scrub
        self.next = start
        self.cursor = 0
        self.timer.start(10)
        self.request()

    def request(self):
        a = self.next
        b = max(0.,min(self.duration,a+self.rate*(.11 if self.once else 1.25)))
        if abs(a-b)<.001:
            return
        self.next = b
        try:
            args = command(self.win, self.source, min(a, b), max(a, b), self.rate, self.pitch,
                           self.hz, self.channels, self.encoding)
        except (OSError,ValueError,RuntimeError):
            self.stop()
            return
        proc = self.proc = QProcess(self)
        generation = self.generation
        def ready(code,*_):
            proc.deleteLater()
            if generation!=self.generation:
                return
            self.proc = None
            if code:
                self.stop()
                return
            pcm = bytes(proc.readAllStandardOutput())
            length = round((b-a)/self.rate*self.hz)*self.frame_bytes
            silence = bytes([128 if self.encoding == "u8" else 0])
            self.blocks.append((a, pcm[:length].ljust(length, silence)))
            self.pump()
        proc.finished.connect(ready)
        proc.errorOccurred.connect(lambda *_: self.stop() if generation==self.generation else None)
        proc.start(args[0],args[1:])

    def pump(self):
        if not self.sink:
            return
        free = self.sink.bytesFree()
        step = self.frame_bytes
        queued = max(0,self.sink.bufferSize()-free)//step
        if not self.proc and not self.once and len(self.blocks)<2:
            self.request()
            if not self.sink:
                return
        if not self.blocks:
            if not self.proc and not queued:
                self.stop()
            return
        a,data = self.blocks[0]
        if not self.once:
            due = round((self.clock()-a)/self.rate*self.hz)+queued
            if due < -self.hz//40:
                return
            if due-self.cursor > self.hz//50:
                self.cursor = due
        buf = data[self.cursor*step:self.cursor*step+free//step*step]
        if buf:
            self.cursor += max(0,self.dev.write(buf))//step
        if self.cursor*step>=len(data):
            self.blocks.pop(0)
            self.cursor = 0
