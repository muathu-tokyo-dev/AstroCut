"""Plan and copy a portable snapshot. No edits to the live Project or original files."""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from pathlib import Path


def clips(data):
    for sequence in data["sequences"]:
        yield from sequence.get("clips", [])


def sources(data):
    yield from data["media"]
    for item in data["media"].values():
        if item.get("proxy"):
            yield item["proxy"]
    for sub in data["subclips"]:
        yield sub["path"]
    for clip in clips(data):
        if clip.get("path") and not clip["path"].startswith("syn:"):
            yield clip["path"]
        yield from clip.get("takes", [])
        lut = clip.get("lumetri", {}).get("lut")
        if lut:
            yield lut


def remap(data, mapping):
    """Rewrite file fields only. Labels, captions and user text may also look like paths."""
    def path(value):
        return mapping.get(value, value)

    data["media"] = {path(k): v for k, v in data["media"].items()}
    for key, item in data["media"].items():
        item["path"] = key
        if item.get("proxy"):
            item["proxy"] = path(item["proxy"])
    data["freeform"] = {path(k): v for k, v in data["freeform"].items()}
    data["item_labels"] = {path(k): v for k,v in data.get("item_labels",{}).items()}
    for sub in data["subclips"]:
        sub["path"] = path(sub["path"])
    for clip in clips(data):
        if clip.get("path"):
            clip["path"] = path(clip["path"])
        if clip.get("takes"):
            clip["takes"] = [path(x) for x in clip["takes"]]
        color = clip.get("lumetri", {})
        if color.get("lut"):
            color["lut"] = path(color["lut"])


def portable_paths(data, project_file, loading):
    """Keep collected paths relative on disk and absolute in memory, even after Save."""
    root = Path(project_file).absolute().parent
    mapping = {}
    for source in set(sources(data)):
        p = Path(source)
        if loading:
            if not p.anchor and p.parts and p.parts[0] == "Media" and ".." not in p.parts:
                mapping[source] = str(root / p)
        elif p.is_relative_to(root / "Media"):
            mapping[source] = p.relative_to(root).as_posix()
    remap(data, mapping)


def plan(snapshot, selected, exclude=True, proxies=False, cancelled=None):
    data = copy.deepcopy(snapshot)
    sequences = {s["id"]: s for s in data["sequences"]}
    keep = set()
    todo = list(selected)
    if not todo:
        raise ValueError("Select at least one sequence.")
    while todo:
        sid = todo.pop()
        if sid in keep:
            continue
        if sid not in sequences:
            raise ValueError("A nested sequence is missing.")
        keep.add(sid)
        todo.extend(c["seq_ref"] for c in sequences[sid].get("clips", []) if c.get("seq_ref"))
    data["sequences"] = [s for sid, s in sequences.items() if sid in keep]
    if data["active"] not in keep:
        data["active"] = data["sequences"][0]["id"]
    if exclude:
        used = {c.get("path") for c in clips(data)}
        used.update(x for c in clips(data) for x in c.get("takes", []))
        synth = {c.get("syn_ref") for c in clips(data)}
        data["media"] = {k: v for k, v in data["media"].items() if k in used}
        data["subclips"] = [s for s in data["subclips"] if s["path"] in used]
        data["synthetics"] = [s for s in data["synthetics"] if s["id"] in synth]
    if not proxies:
        for item in data["media"].values():
            item["proxy"] = ""
    keys = set(data["media"]) | {"seq:" + sid for sid in keep}
    keys.update(prefix + x["id"] for prefix, field in (("sub:", "subclips"), ("syn:", "synthetics"))
                for x in data[field])
    data["freeform"] = {k: v for k, v in data["freeform"].items() if k in keys}
    data["item_labels"]={k:v for k,v in data.get("item_labels",{}).items() if k in keys}
    files = {}
    names = set()
    missing = []
    for source in dict.fromkeys(sources(data)):
        if cancelled and cancelled():
            raise InterruptedError()
        p = Path(source)
        if not p.is_file():
            missing.append(source)
            continue
        name = p.name
        n = 1
        while name.casefold() in names:
            n += 1
            name = f"{p.stem}_{n}{p.suffix}"
        names.add(name.casefold())
        files[source] = ("Media/" + name, p.stat().st_size)
    if missing:
        raise ValueError(f"{len(missing)} offline file(s). Restore them or use File > Link Media before collecting.\n"
                         + "\n".join(missing[:4]))
    remap(data, {src: dest for src, (dest, _) in files.items()})
    data["collected"] = True
    return data, files


def transcode_bounds(data, relative, handles):
    """Use a single contiguous range per master, preserving gaps and source handles."""
    import math
    m = data["media"][relative]
    duration = m["duration"]
    fps = m.get("fps") or 30.
    refs = [c for c in clips(data) if c.get("path")==relative]
    if (not refs or any(s["path"]==relative for s in data["subclips"]) or
            any(relative in c.get("takes",[]) for c in clips(data)) or
            any(c.get("reverse") or c.get("hold",-1)>=0 or c.get("remap",1)!=1
                or c.get("keyframes",{}).get("remap") or c.get("trans_in") or c.get("trans_out")
                or c.get("audio_fade_in") or c.get("audio_fade_out")
                or c.get("effects") for c in refs)):
        return 0.,duration
    a = min(c["in_point"] for c in refs)
    b = max(c["in_point"]+c["duration"]*c.get("speed",1.) for c in refs)
    for point in m.get("markers",[]):
        a=min(a,point["t"])
        b=max(b,point["t"]+point.get("dur",0)+1/fps)
    return max(0.,(math.floor(a*fps)-handles)/fps), min(duration,(math.ceil(b*fps)+handles)/fps)


def transcode_source(data, source, target, relative, handles, cancelled):
    from . import ffmpeg_utils as fu
    import subprocess
    from .timecode import source_clock
    from .model import MediaInfo
    m = data["media"][relative]
    a,b = transcode_bounds(data,relative,handles)
    if b<=a:
        raise ValueError("Invalid media range for "+source)
    cmd=[fu.FFMPEG,"-v","error","-nostdin","-n","-ss",str(a),"-i",source,
         "-t",str(b-a),"-map","0:v:0","-map","0:a?","-c:v","prores_ks",
         "-profile:v","2","-pix_fmt","yuv422p10le","-c:a","pcm_s24le"]
    if m.get("timecode"):
        clock=source_clock(MediaInfo(**m))
        cmd+=["-timecode",clock.show(a)]
    with tempfile.TemporaryFile() as err:
        proc=subprocess.Popen(cmd+[str(target)],stderr=err,stdout=subprocess.DEVNULL,creationflags=fu.NO_WINDOW)
        while proc.poll() is None:
            if cancelled():
                proc.kill()
                proc.wait()
                raise InterruptedError()
            try:
                proc.wait(.15)
            except subprocess.TimeoutExpired:
                pass
        if proc.returncode:
            err.seek(0)
            raise ValueError("Transcode failed: "+err.read().decode("utf8","replace")[-500:])
    result=fu.probe(str(target))
    if (result.kind!="video" or (result.width,result.height)!=(m["width"],m["height"])
            or result.has_audio!=m["has_audio"] or result.duration+1.1/max(1,m["fps"])<b-a
            or result.audio_streams<m.get("audio_streams",0) or abs(result.fps-m["fps"])>.05):
        raise ValueError("Transcoded file failed verification: "+source)
    for c in clips(data):
        if c.get("path")==relative:
            c["in_point"]=max(0.,c["in_point"]-a)
    for point in m.get("markers",[]):
        point["t"]=max(0.,point["t"]-a)
    if m.get("poster",-1)>=0:
        m["poster"]=max(0.,min(result.duration,m["poster"]-a))
    for key in ("duration","fps","timecode","vcodec","acodec","audio_streams","channels","sample_rate"):
        m[key]=getattr(result,key)


def collect(data, files, destination, title, cancelled, progress, handles=None):
    parent = Path(destination)
    if not parent.is_dir():
        raise ValueError("Choose an existing destination folder.")
    total = sum(size for _, size in files.values())
    if shutil.disk_usage(parent).free < total:
        raise ValueError("Not enough free disk space.")
    stage = Path(tempfile.mkdtemp(prefix=".astrocut-", dir=parent))
    done = 0
    try:
        (stage / "Media").mkdir()
        data=copy.deepcopy(data)
        names={dest.casefold() for dest,_ in files.values()}
        mapping={}
        for source, (relative, size) in files.items():
            if cancelled():
                raise InterruptedError()
            target = stage / relative
            item=data["media"].get(relative)
            if (handles is not None and item and item.get("kind")=="video" and not item.get("native_fps")
                    and not item.get("proxy") and item.get("duration",0)>0
                    and item.get("width",0)%2==0 and item.get("vcodec") not in ("prores","qtrle","png","vp9")):
                dest=f"Media/{target.stem}_trim.mov"
                i=1
                while dest.casefold() in names:
                    i+=1
                    dest=f"Media/{target.stem}_trim_{i}.mov"
                names.add(dest.casefold())
                progress(done,total,"Transcoding "+target.name)
                stamp = os.stat(source)
                transcode_source(data,source,stage/dest,relative,max(0,handles),cancelled)
                if stamp.st_mtime_ns!=os.stat(source).st_mtime_ns or stamp.st_size!=size:
                    raise ValueError("Source changed while transcoding: "+source)
                mapping[relative]=dest
                done+=size
                progress(done,total,dest)
                continue
            with open(source, "rb") as src, target.open("xb") as dst:
                before = os.fstat(src.fileno())
                while chunk := src.read(4 << 20):
                    if cancelled():
                        raise InterruptedError()
                    dst.write(chunk)
                    done += len(chunk)
                    progress(done, total, target.name)
                after = os.fstat(src.fileno())
            if size != target.stat().st_size or before.st_mtime_ns != after.st_mtime_ns:
                raise ValueError(f"Source changed while copying: {source}")
        remap(data,mapping)
        project = stage / (title + ".hcproj")
        project.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8")
        if cancelled():
            raise InterruptedError()
        folder = parent / ("Copied_" + title)
        n = 1
        while folder.exists():
            n += 1
            folder = parent / f"Copied_{title}_{n}"
        stage.rename(folder)
        return folder / project.name
    finally:
        if stage.exists():
            shutil.rmtree(stage)
