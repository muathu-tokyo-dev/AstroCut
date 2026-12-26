"""Delivery checks, batch queue and media cache management."""
import os
from pathlib import Path
import re
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QComboBox, QCheckBox)
from ..model import Project
from ..export_qc import QualityCheck, loudness_rows
from .. import ffmpeg_utils as fu, stem_cache
from .project_manager import amount


def preflight(pr):
    fonts={name.casefold() for name in QFontDatabase.families()}
    bad=set()
    seen=set()
    def scan(p):
        if p.seq_id in seen:
            return
        seen.add(p.seq_id)
        for c in p.clips:
            if not c.enabled:
                continue
            if c.track_matte:
                from ..track_matte import valid
                if not valid(p,c,c.track_matte.get("track")):
                    bad.add("Missing or invalid track matte · "+c.name)
            if c.seq_ref and c.seq_ref not in seen:
                sub=p.nest_project(c)
                if sub is None:
                    bad.add("Missing nested sequence · "+c.name)
                else:
                    scan(sub)
            if c.path and not c.path.startswith("syn:"):
                if not os.path.isfile(c.path) or getattr(p.media.get(c.path),"offline",False):
                    bad.add(("Media Offline" if p is pr else "Nested media offline")+" · "+c.name)
            from ..video_format import enabled
            if enabled(p) and c.path in p.media:
                tags = p.media[c.path].video_format
                if tags.get("color_transfer") in ("smpte2084","arib-std-b67") or tags.get("color_primaries") == "bt2020":
                    bad.add("HDR / wide gamut not converted to Rec. 709 · "+c.name)
            from ..lut_refs import references
            from ..color import load_cube
            for ref in references(c, p.seq_id):
                if ref.active and load_cube(ref.path) is None:
                    issue = "Missing LUT" if not os.path.isfile(ref.path) else "Invalid LUT"
                    name = (p.seq_meta(ref.sequence) or {}).get("name", ref.sequence)
                    bad.add(f"{issue} · {ref.path} · {name} / {c.name} ({ref.clip}) / {ref.slot}")
            names=[c.font_family] if c.kind=="text" else []
            names.extend(item.get("style",{}).get("font_family","Arial") for item in c.graphic_layers
                         if item.get("kind")=="text" and not item.get("base") and not item.get("hidden"))
            for name in names:
                if name.casefold() not in fonts:
                    bad.add("Missing font · "+name)
    scan(pr)
    if pr.duration()<=0:
        bad.add("Empty sequence")
    return sorted(bad)


def unique_output(path, used):
    path=Path(path)
    candidate=path
    i=1
    while candidate.exists() or str(candidate.absolute()).casefold() in used:
        i+=1
        candidate=path.with_name(f"{path.stem}_{i}{path.suffix}")
    used.add(str(candidate.absolute()).casefold())
    return str(candidate)


def batch_jobs(pr, ids, folder, fmt, qc, used):
    jobs=[]
    snapshot=pr.to_dict()
    for sid in ids:
        sub=Project.from_dict(snapshot)
        if sid!=sub.seq_id:
            sub.switch(sid)
        if sub.duration()<=0:
            continue
        name=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",sub.seq_name).strip(" .") or "Sequence"
        if re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])",name):
            name="_"+name
        out=unique_output(Path(folder)/(name+fu.FORMATS[fmt][1]),used)
        settings=dict(out=out,format=fmt,size=(sub.width//2*2,sub.height//2*2),crf=18,
                      preset="medium",hw="",range=(0.,sub.duration()),fps=sub.rate,
                      audio=True,srt=False,loudnorm=False,qc=qc,abitrate=320,arate=48000)
        jobs.append((sub,settings))
    return jobs


class Batch(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.w=w
        self.setWindowTitle("Batch Export")
        self.resize(660,430)
        v=QVBoxLayout(self)
        v.addWidget(QLabel("Select sequences · Match Source · Entire Sequence"))
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(["Sequence","Duration","Preflight"])
        v.addWidget(self.tree)
        p=w.s.project
        self.issues=[]
        snapshot=p.to_dict()
        for meta in p.visible_seqs():
            sid=meta["id"]
            sub=Project.from_dict(snapshot)
            if sub.seq_id!=sid:
                sub.switch(sid)
            issues=preflight(sub)
            item=QTreeWidgetItem(self.tree,[sub.seq_name,sub.clock.show(sub.duration(),duration=True),
                                             " · ".join(issues) or "Ready"])
            item.setToolTip(2,"\n".join(issues))
            item.setData(0,Qt.ItemDataRole.UserRole,sid)
            item.setCheckState(0,Qt.CheckState.Checked if sid==p.seq_id else Qt.CheckState.Unchecked)
            item.setDisabled(sub.duration()<=0)
            self.issues.append((item,issues))
        self.tree.resizeColumnToContents(0)
        self.fmt=QComboBox()
        for key in ("mp4_h264","mp4_hevc","mov_prores","wav"):
            self.fmt.addItem(fu.FORMATS[key][0],key)
        v.addWidget(self.fmt)
        self.qc=QCheckBox("Run Quality Check after each export")
        self.qc.setChecked(True)
        v.addWidget(self.qc)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        buttons.addButton("Choose Folder and Queue…",QDialogButtonBox.ButtonRole.ActionRole).clicked.connect(self.start)
        v.addWidget(buttons)

    def start(self):
        rows=[(item,issues) for item,issues in self.issues if not item.isDisabled()
              and item.checkState(0)==Qt.CheckState.Checked]
        if not rows:
            QMessageBox.information(self,"Batch Export","Select at least one non-empty sequence.")
            return
        if any(issues for _,issues in rows):
            if QMessageBox.question(self,"Preflight","Selected sequences have warnings. Queue anyway?")!=QMessageBox.StandardButton.Yes:
                return
        folder=QFileDialog.getExistingDirectory(self,"Destination",self.w.settings.value("export_dir",""))
        if not folder:
            return
        ids=[item.data(0,Qt.ItemDataRole.UserRole) for item,_ in rows]
        for sub,settings in batch_jobs(self.w.s.project,ids,folder,self.fmt.currentData(),
                                      self.qc.isChecked(),self.w.queue.reserved()):
            self.w.queue.add(sub,settings)
        self.w.settings.setValue("export_dir",folder)
        self.w.show_panel("queue")
        self.accept()


class MediaCache(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.w=w
        self.setWindowTitle("Media Cache and Proxies")
        self.resize(690,410)
        v=QVBoxLayout(self)
        self.info=QLabel()
        v.addWidget(self.info)
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(["Source","Proxy","Size","Path"])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        v.addWidget(self.tree)
        row=QHBoxLayout()
        v.addLayout(row)
        for title,fn in (("Create Proxies",self.create),("Attach Proxy…",self.attach),
                         ("Detach",self.detach),("Delete Render Files…",self.clear),
                         ("Clear Audio Cache…",self.clear_audio),("Close",self.accept)):
            button=QPushButton(title)
            button.clicked.connect(fn)
            row.addWidget(button)
        self.refresh()
        w.assets.proxyDone.connect(self.refresh)

    def refresh(self,*args):
        self.tree.clear()
        path=self.w.previews.location()
        total=0
        for m in self.w.s.project.media.values():
            if m.kind!="video":
                continue
            proxy=Path(m.proxy) if m.proxy else None
            status="Not attached"
            size=0
            if proxy:
                try:
                    size=proxy.stat().st_size
                    status="Attached"
                except OSError:
                    status="Missing"
            total+=size
            item=QTreeWidgetItem(self.tree,[m.name,status,amount(size) if proxy else "—",m.proxy])
            item.setData(0,Qt.ItemDataRole.UserRole,m.path)
            item.setToolTip(0,m.path)
            item.setToolTip(3,m.proxy)
        for i in range(3):
            self.tree.resizeColumnToContents(i)
        self.info.setText(f"Current sequence previews   {amount(path.stat().st_size if path.exists() else 0)}"
                          f"     •     Audio cache   {amount(stem_cache.size())}     •     Project proxies   {amount(total)}\nDetach keeps proxy files on disk.")
        self.info.setToolTip(str(path))

    def paths(self):
        return [x.data(0,Qt.ItemDataRole.UserRole) for x in self.tree.selectedItems()]

    def create(self):
        if self.paths():
            self.w.project_panel._proxy(self.paths())

    def attach(self):
        from .media_links import choose
        if self.paths():
            choose(self.w.project_panel, self.paths(), True)
            self.refresh()

    def detach(self):
        for path in self.paths():
            self.w.s.project.media[path].proxy=""
        self.changed()

    def changed(self):
        self.w.renderer.clear()
        self.w.program.cameras.invalidate()
        self.w.s.structure()
        self.refresh()

    def clear_audio(self):
        if QMessageBox.question(self, "Audio Cache",
                "Delete cached preview audio for all projects? Active playback and source files are unaffected."
                ) == QMessageBox.StandardButton.Yes:
            stem_cache.prune(0)
            self.refresh()

    def clear(self):
        from .render_preview import delete_previews
        delete_previews(self.w)
        self.refresh()

class PreflightScan(QualityCheck):
    """Optional full-range analysis on a private project snapshot."""
    def __init__(self, project, st):
        super().__init__(st)
        self.snapshot=project.to_dict()

    def run(self):
        from ..render import Renderer
        import math
        import tempfile
        rows=[]
        renderer=None
        try:
            pr=Project.from_dict(self.snapshot)
            a,b=self.st["range"]
            video=self.st["format"] not in ("wav","mp3")
            if b<=a:
                raise ValueError("Empty export range.")
            if video:
                from .. import cadence, queue_store
                for path in queue_store.dependencies(pr,self.st):
                    if path in pr.media and pr.media[path].kind=="video":
                        self.progress.emit("Scanning frame timing…")
                        rows.append(f"Frame Rate Mode · {Path(path).name} · {cadence.scan(path,self)}")
                renderer=Renderer(export=True)
                fps=self.st["fps"]
                frames=math.ceil((b-a)*fps-1e-6)
                if min(self.st["size"])<2:
                    raise ValueError("Invalid output dimensions.")
                end=a
                spans=[]
                for track in pr.tracks:
                    if track.hidden or track.kind!="video":
                        continue
                    last=a
                    for c in pr.clips_on(track.id):
                        if c.end<=a or c.start>=b:
                            continue
                        if not c.enabled:
                            rows.append("Disabled clip · "+c.name)
                            continue
                        start=max(a,c.start)
                        if start<last-1e-4:
                            rows.append("Overlap on "+track.name+" · "+pr.clock.show(start))
                        last=max(last,c.end)
                        spans.append((start,min(b,c.end)))
                for start,stop in sorted(spans)+[(b,b)]:
                    if start-end>=.99/fps:
                        rows.append(f"Video gap · {pr.clock.show(end)} – {pr.clock.show(start)}")
                    end=max(end,stop)
                black=None
                w,h=self.st["size"]
                scale=min(1.,320/max(w,h))
                width,height=max(2,round(w*scale)),max(2,round(h*scale))
                for i in range(frames):
                    if self.cancelled:
                        raise InterruptedError()
                    if i%20==0:
                        self.progress.emit(f"Scanning video · {i+1} / {frames} frames")
                    t=a+i/fps
                    image,pixels=renderer.render(pr,t,width,height)
                    dark=pixels[:,:,:3].max()<=12
                    if dark and black is None:
                        black=i
                    if not dark and black is not None:
                        rows.append(f"Black video · {pr.clock.show(a+black/fps)} · {i-black} frames")
                        black=None
                if black is not None:
                    rows.append(f"Black video · {pr.clock.show(a+black/fps)} · {frames-black} frames")
            if self.st.get("audio"):
                self.progress.emit("Checking mix, loudness, peaks and silence…")
                with tempfile.TemporaryDirectory() as folder:
                    wav=str(Path(folder)/"mix.wav")
                    from .export import loud_target
                    cmd=fu.build_audio_mix_command(pr,wav,folder,start=a,end=b,
                            loudnorm=loud_target(self.st), channels=self.st.get("channels", 2))
                    if "pcm_s16le" in cmd:
                        cmd[cmd.index("pcm_s16le")]="pcm_f32le"
                    self._read(cmd)
                    _,log=self._read([fu.FFMPEG,"-nostdin","-hide_banner","-nostats","-i",wav,
                        "-af","silencedetect=n=-60dB:d=1,ebur128=peak=true:framelog=verbose","-f","null","-"])
                    for t in re.findall(r"silence_start: ([0-9.]+)",log):
                        rows.append("Silence ≥ 1 s · "+pr.clock.show(a+float(t)))
                    for name,expected,measured,state in loudness_rows(log,self.st.get("loudnorm")):
                        rows.append(f"{state} · {name} · {measured} ({expected})")
        except InterruptedError:
            rows=["Scan cancelled."]
        except Exception as ex:
            rows.append("Scan failed · "+str(ex))
        finally:
            if renderer:
                renderer.clear()
        self.completed.emit(rows)


class PreflightDialog(QDialog):
    def __init__(self,dialog):
        from PyQt6.QtWidgets import QPlainTextEdit
        super().__init__(dialog)
        self.setWindowTitle("Preflight")
        self.resize(570,370)
        self.worker=None
        self.export=dialog
        self.base=list(dialog.warnings)
        self.v=QVBoxLayout(self)
        self.v.addWidget(QLabel("Selected export range · Video scanned at up to 320 px · Audio measured before encoding"))
        self.text=QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText("\n".join(self.base) or "No offline media, missing fonts or missing LUTs detected.")
        self.v.addWidget(self.text)
        self.info=QLabel("Scan to check gaps, overlaps, disabled clips, black frames, peaks and silence.")
        self.info.setWordWrap(True)
        self.v.addWidget(self.info)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.scan=buttons.addButton("Scan Video and Audio",QDialogButtonBox.ButtonRole.ActionRole)
        self.scan.clicked.connect(self.start)
        buttons.rejected.connect(self.reject)
        self.v.addWidget(buttons)

    def start(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.info.setText("Cancelling…")
            return
        d=self.export
        fmt=d.fmt.currentData()
        self.worker=PreflightScan(d.pr,dict(format=fmt,range=d._range(),size=d._size(),fps=d._fps(),
            audio=fmt in ("wav","mp3") or (fmt!="gif" and d.audio.isChecked()),loudnorm=d.loud_value()))
        self.worker.completed.connect(self.show_rows)
        self.worker.progress.connect(self.info.setText)
        self.scan.setText("Cancel Scan")
        self.worker.start()

    def show_rows(self,rows):
        self.text.setPlainText("\n".join(self.base+rows) or "No issues detected.")
        self.info.setText("Review results before export. Black frames and silence may be intentional.")
        self.scan.setText("Scan Again")

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.info.setText("Cancelling…")
            return
        super().reject()
