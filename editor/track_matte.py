"""Sequence-space key after layer motion and opacity, before the final blend."""
from PyQt6.QtWidgets import QDialog,QFormLayout,QCheckBox,QComboBox,QDialogButtonBox,QLabel
import numpy as np


def sources(pr):
    return {c.track_matte["track"] for c in pr.clips if c.enabled and c.track_matte.get("track") and c.track_matte["track"]!=c.track_id}


def valid(pr,clip,tid):
    tr=pr.track(tid)
    return (tr and tr.kind=="video" and tid!=clip.track_id and clip.track_id not in sources(pr)
            and not any(x.track_matte or x.kind=="adjust" for x in pr.clips_on(tid)))


def configure(win):
    s=win.s
    pr=s.project
    clips=[c for c in s.selected_clips() if c.kind not in ("audio","adjust") and pr.track(c.track_id) and pr.track(c.track_id).kind=="video"]
    if len(clips)!=1 or s.track_locked(clips[0].track_id):
        s.message.emit("Select one unlocked video or graphic clip.",4000)
        return
    c=clips[0]
    d=QDialog(win)
    d.setWindowTitle("Track Matte Key")
    form=QFormLayout(d)
    track=QComboBox()
    track.addItem("None","")
    for tr in pr.tracks_of("video"):
        if valid(pr,c,tr.id):
            track.addItem(tr.name,tr.id)
    track.setCurrentIndex(max(0,track.findData(c.track_matte.get("track",""))))
    mode=QComboBox()
    mode.addItems(["Matte Alpha","Matte Luma"])
    mode.setCurrentIndex(int(bool(c.track_matte.get("luma"))))
    reverse=QCheckBox("Reverse")
    reverse.setChecked(c.track_matte.get("reverse",False))
    form.addRow("Matte",track)
    form.addRow("Composite Using",mode)
    form.addRow(reverse)
    form.addRow(QLabel("The matte track supplies the key only. Empty or hidden areas have zero coverage before Reverse."))
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    form.addRow(buttons)
    if win._run_dialog(d):
        tid=track.currentData()
        c.track_matte=dict(track=tid,luma=bool(mode.currentIndex()),reverse=reverse.isChecked()) if tid else {}
        s.structure()


def apply(layer,matte,key):
    # Premultiplied RGB already includes coverage. Scale all four components equally.
    from . import native_core
    if native_core.matte(layer, matte, key.get("luma"), key.get("reverse")):
        return
    if key.get("luma"):
        b,g,r=matte[:,:,:3].astype(np.uint16).transpose(2,0,1)
        coverage=(19*b+183*g+54*r+128)>>8
    else:
        coverage=matte[:,:,3]
    if key.get("reverse"):
        coverage=255-coverage
    layer[:]=((layer.astype(np.uint16)*coverage[:,:,None]+127)//255).astype(np.uint8)
