"""Discrete 5.1. Three independent stereo buses reuse the sequence mixer."""
import copy
import os
import re

LABELS = ("FL", "FR", "FC", "LFE", "BL", "BR")
PAIRS = ("Front L/R", "Center/LFE", "Back L/R")
NATIVE = "Native 5.1"


def routing(parent):
    from PyQt6.QtWidgets import QDialog, QCheckBox, QFormLayout, QComboBox, QLabel, QDialogButtonBox
    s = parent.s
    pr = s.project
    d = QDialog(parent)
    d.setWindowTitle("5.1 Routing")
    form = QFormLayout(d)
    on = QCheckBox("Enable 5.1 buses")
    on.setChecked("surround" in pr.settings)
    form.addRow(on)
    form.addRow(QLabel("Single speakers use source channel 1. Native requires FL FR FC LFE BL BR.\n"
                       "Effects and pan operate within each pair. Use dry tracks for isolation.\n"
                       "Monitoring folds to stereo at half gain, excluding LFE. Export QC shows peaks."))
    boxes = {}
    for t in pr.tracks_of("audio"):
        box = boxes[t.id] = QComboBox()
        box.addItems([*PAIRS, *LABELS, NATIVE])
        box.setCurrentText(pr.settings.get("surround", {}).get(t.id, PAIRS[0]))
        form.addRow(t.name, box)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    form.addRow(buttons)
    if parent._run_dialog(d):
        st = dict(pr.settings)
        if on.isChecked():
            st["surround"] = {k: v.currentText() for k, v in boxes.items()}
        else:
            st.pop("surround", None)
        s.sequence_settings(pr.seq_id, settings=st)


def mix(pr, out, work, start, end, loud, solo, sources, channels):
    from . import ffmpeg_utils as fu
    routes = pr.settings["surround"]
    cmd = [fu.FFMPEG, "-v", "error", "-y"]
    filters = []
    for pair in range(3):
        sub = copy.copy(pr)
        sub.settings = dict(pr.settings)
        del sub.settings["surround"]
        sub._pair = pair, routes
        chains = fu._audio_mix(sub, out, work, start, end, None, solo, True)
        for line in chains:
            # Leave quoted filenames untouched. Route original channels before stereo processing.
            if line.startswith("amovie="):
                head, tail = line.rsplit("," + fu.AFMT, 1)
                line = head + ",aformat=sample_fmts=fltp:sample_rates=48000" + tail
                line = line[:line.rindex("[")] + f"[pair{pair}_" + line.rsplit("[", 1)[1]
            else:
                line = re.sub(r"\[([a-zA-Z0-9_]+)\]", rf"[pair{pair}_\1]", line)
            filters.append(line)
    mapping = "|".join(f"{i//2}.{i%2}-{label}" for i, label in enumerate(LABELS))
    graph = "[pair0_aout][pair1_aout][pair2_aout]join=inputs=3:channel_layout=5.1:map=" + mapping
    if channels != 6:
        graph += ",pan=stereo|c0=0.5*FL+0.353553*FC+0.353553*BL|c1=0.5*FR+0.353553*FC+0.353553*BR"
    if loud is not None:
        graph += f",loudnorm=I={loud}:TP=-1.5:LRA=11,aresample=48000"
    script = os.path.join(work, f"surround_{os.getpid()}_{next(fu._script_no)}.txt")
    with open(script, "w", encoding="utf8") as target:
        target.write(";\n".join(filters + [graph + "[master]"]))
    option = "-/filter_complex" if fu.ffmpeg_major() >= 7 else "-filter_complex_script"
    return cmd + [option, script, "-map", "[master]", "-ar", "48000", "-c:a",
                  "pcm_f32le" if channels == 6 else "pcm_s16le", out]


def selection(project, clips):
    pair, routes = project._pair
    selected = {}
    for c in clips:
        route = routes.get(c.track_id, PAIRS[0])
        if route == NATIVE:
            if getattr(project.media.get(c.path), "channels", 0) != 6 or c.stream:
                raise ValueError("Native 5.1 requires six channels on the first audio stream.")
            selected[id(c)] = f"pan=stereo|c0=c{2*pair}|c1=c{2*pair+1}"
        elif route == PAIRS[pair]:
            selected[id(c)] = ""
        elif route in LABELS[2*pair:2*pair+2]:
            selected[id(c)] = ("pan=stereo|c0=c0|c1=0*c0" if route == LABELS[2*pair]
                               else "pan=stereo|c0=0*c0|c1=c0")
    return selected
