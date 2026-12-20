"""Explicit one-to-one media assignment. Never infer a bin from a basename."""
import os
from uuid import uuid4

from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                             QFormLayout, QLineEdit, QMessageBox, QSpinBox)
from .. import ffmpeg_utils as fu
from ..model import MediaInfo
from ..preview import stamp


def facts(m):
    return (f"{m.path}\n{m.width}×{m.height}   {m.duration:.3f} s   {m.fps:g} fps   "
            f"Audio streams {m.n_audio}, channels {m.channels or '—'}")


def assigned_paths(project):
    return ({identity(p): p for p in project.media},
            {identity(m.proxy): p for p, m in project.media.items() if m.proxy})


def identity(path):
    return os.path.normcase(os.path.realpath(path))


def inspect_links(project, pairs, proxy, *, mixed=False, assignments=None):
    occupied, attached = assignments or assigned_paths(project)
    seen = set()
    plan = []
    for old, path in pairs:
        m = project.media[old]
        path = os.path.normpath(os.path.abspath(path))
        key = identity(path)
        if (key in seen or (key in occupied and (proxy or occupied[key] != old))
                or (key in attached and (not proxy or attached[key] != old))):
            raise ValueError(f"Already assigned or duplicate file. Check the bin and path.\n{path}")
        seen.add(key)
        sig = stamp(path)
        info = fu.probe(path)
        issues = []
        if m.kind != info.kind or ((proxy or not mixed) and m.kind != "video"):
            issues.append("media type")
        elif m.kind == "video":
            rate = m.native_fps or m.fps
            if abs(rate-info.fps) > .02:
                issues.append("frame rate")
            if abs(m.duration*m.fps/rate-info.duration) > 2/max(1,rate):
                issues.append("duration")
            if abs(m.width/max(1,m.height)-info.width/max(1,info.height)) > .02:
                issues.append("aspect ratio")
            from ..video_format import source_par
            if proxy and abs(source_par(m)-source_par(info))>.001:
                issues.append("pixel aspect ratio")
            if not proxy and (m.width,m.height) != (info.width,info.height):
                issues.append("full resolution")
            if m.timecode and info.timecode and m.timecode != info.timecode:
                issues.append("media start")
        elif m.kind == "audio" and abs(m.duration-info.duration) > .05:
            issues.append("duration")
        if m.kind != "image" and (m.n_audio != info.n_audio or (m.channels and m.channels != info.channels)):
            issues.append("audio layout")
        if issues or not sig or sig != stamp(path):
            raise ValueError("Mismatch in " + (", ".join(issues) or "file timestamp") +
                             f"\n{m.bin or '/'} • {m.display}\n{facts(m)}\n→ {facts(info)}")
        plan.append((old, path, info, sig))
    if len({row[0] for row in plan}) != len(plan):
        raise ValueError("Select each source only once.")
    return plan


def review_sources(project, check=True):
    """Return explicitly attached picture paths. Audio always uses the full-resolution project."""
    from ..video_format import enabled
    seen=set()
    proxies={}
    lines=[]
    def visit(pr):
        if pr.seq_id in seen:
            return
        seen.add(pr.seq_id)
        for c in pr.clips:
            if not c.enabled:
                continue
            if c.seq_ref:
                sub=pr.nest_project(c)
                if sub:
                    visit(sub)
                continue
            if c.kind not in ("video","audio","image") or not c.path or c.path.startswith("syn:"):
                continue
            m=project.media.get(c.path)
            if check and (not m or m.offline or not os.path.isfile(c.path)):
                raise ValueError("Proxy review requires linked originals for audio and fallback.\n"+c.path)
            kind="Original"
            if c.kind=="video" and m and m.proxy:
                if check and enabled(pr):
                    raise ValueError("Use full resolution for managed SDR sequences.")
                proxies[c.path]=m.proxy
                kind="Proxy"
            lines.append(f"{pr.seq_name} · {c.start:.3f}s · {kind} {c.kind} · {proxies[c.path] if kind=='Proxy' else c.path}")
    visit(project)
    if check:
        if not proxies:
            raise ValueError("Attach a video proxy before exporting a proxy review.")
        inspect_links(project,list(proxies.items()),True)
    return proxies,lines


def apply_links(s, plan, proxy):
    pr = s.project
    if not plan or any(old not in pr.media or stamp(path) != sig for old,path,_,sig in plan):
        raise ValueError("Files changed. Review the selection again.")
    for old, path, info, _ in plan:
        m = pr.media[old]
        if proxy:
            m.proxy = path
            continue
        if identity(path) != identity(old):
            pr.media[path] = pr.media.pop(old)
            m.path = path
            s._replace_path(old, path)
            s._relinks[path] = old
        m.offline = False
        for field in ("duration", "width", "height", "fps", "has_audio", "audio_streams",
                      "channels", "sample_rate", "vcodec", "acodec", "timecode", "video_format"):
            if not (m.native_fps and field in ("duration", "fps")):
                setattr(m, field, getattr(info, field))
    before = set(s.offline)
    s.check_offline()
    if before == s.offline:
        s.offlineChanged.emit()  # Online-to-online reassignment or proxy status changed.
    s.structure()


def choose(panel, paths, proxy):
    title = "Attach Proxies" if proxy else "Reconnect Full Resolution Media"
    pr = panel.s.project
    pairs = []
    for old in paths:
        m = pr.media[old]
        path, _ = QFileDialog.getOpenFileName(panel, f"{title} — {m.bin or '/'} • {m.display} — {old}")
        if not path:
            return
        pairs.append((old, path))
    try:
        plan = inspect_links(pr, pairs, proxy)
        review = QMessageBox(panel)
        review.setWindowTitle(title)
        review.setText(f"Apply {len(plan)} assignments? Check each bin and path in Details.")
        review.setDetailedText("\n\n".join(f"{pr.media[o].bin or '/'} • {pr.media[o].display}\n"
                                           f"{facts(pr.media[o])}\n→ {facts(i)}" for o,_,i,_ in plan))
        review.setStandardButtons(QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel)
        review.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if review.exec() == QMessageBox.StandardButton.Apply and panel.s.project is pr:
            apply_links(panel.s, plan, proxy)
            panel.controller().renderer.clear()
            panel.controller().program.cameras.invalidate()
    except Exception as exc:
        QMessageBox.warning(panel, title, str(exc))


def offline_file(panel):
    dlg = QDialog(panel)
    dlg.setWindowTitle("Offline File")
    form = QFormLayout(dlg)
    name = QLineEdit("Offline Video")
    form.addRow("Name", name)
    def number(label, value, maximum, decimal=False):
        box = QDoubleSpinBox() if decimal else QSpinBox()
        if decimal:
            box.setDecimals(4)
        box.setRange(.001 if decimal else 1, maximum)
        box.setValue(value)
        form.addRow(label, box)
        return box
    width = number("Width", 1920, 32768)
    height = number("Height", 1080, 32768)
    fps = number("Frame Rate", 30., 240, True)
    duration = number("Duration (seconds)", 10., 86400, True)
    audio = QCheckBox("Include one audio stream")
    form.addRow(audio)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    if dlg.exec() and name.text().strip():
        path = os.path.join(os.path.expanduser("~"), "Offline", uuid4().hex + ".mov")
        panel.s.project.media[path] = MediaInfo(path, "video", duration.value(), width.value(),
            height.value(), fps.value(), audio.isChecked(), bin=panel.cur_bin,
            label=name.text().strip(), offline=True)
        panel.s.check_offline()
        panel.s.structure()
