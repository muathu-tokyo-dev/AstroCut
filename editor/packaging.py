"""Plan and copy a portable snapshot. No edits to the live Project or original files."""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from pathlib import Path
from .lut_refs import references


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
        prior = clip.get("unrendered")
        if prior:
            yield prior["path"]
            yield from (ref.path for ref in references(prior))
        yield from (ref.path for ref in references(clip))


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
        prior = clip.get("unrendered")
        if prior:
            prior["path"] = path(prior["path"])
            for ref in references(prior):
                ref.params["lut"] = path(ref.path)
        for ref in references(clip):
            ref.params["lut"] = path(ref.path)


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
        used.update(c["unrendered"]["path"] for c in clips(data) if c.get("unrendered"))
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
        if not p.is_file() or data["media"].get(source, {}).get("offline"):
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
                         + "\n".join(missing))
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


def fonts(data):
    names = set()
    for seq in data["sequences"]:
        for track in seq.get("tracks", []):
            names.add(track.get("caption_style", {}).get("font_family"))
    for c in clips(data):
        if c["kind"] == "text":
            names.add(c.get("font_family", "Arial"))
        for layer in c.get("graphic_layers", []):
            names.add(layer.get("style", {}).get("font_family"))
    return sorted(filter(None, names))


def source_plan(data, files, handles):
    """Compute disjoint source spans only when a clip maps directly to source time."""
    import math
    nested = {c.get("seq_ref") for c in clips(data) if c.get("seq_ref")}
    protected = {c.get("path") for seq in data["sequences"]
                 if seq["id"] in nested or seq.get("multicam") for c in seq.get("clips", [])}
    protected.update(c["unrendered"]["path"] for c in clips(data) if c.get("unrendered"))
    proxies = {m.get("proxy") for m in data["media"].values()}
    rows = []
    for path, (rel, size) in files.items():
        m = data["media"].get(rel, {})
        refs = [c for c in clips(data) if c.get("path") == rel]
        fps = m.get("fps") or 30.
        dur = m.get("duration", 0)
        reason = ""
        if rel in proxies:
            reason = "Proxy"
        elif not m:
            reason = "Dependency / LUT"
        elif handles is None:
            reason = "Copy original"
        elif not refs or m.get("kind") != "video" or dur <= 0 or m.get("width", 0) % 2:
            reason = "Unused or unsupported format"
        elif m.get("proxy") or m.get("native_fps") or m.get("vcodec") in ("prores","qtrle","png","vp9"):
            reason = "Proxy, interpreted rate or protected codec"
        elif (m.get("video_format",{}).get("sample_aspect_ratio","1:1") not in ("1:1","0:1") or
              m.get("video_format",{}).get("field_order") in ("tt","bb","tb","bt")):
            reason = "Anamorphic or interlaced source"
        elif rel in protected:
            reason = "Nested sequence or multicamera"
        elif (m.get("markers") or m.get("poster", -1) >= 0 or
              any(s["path"] == rel for s in data["subclips"]) or
              any(rel in c.get("takes", []) for c in clips(data))):
            reason = "Source markers, poster, subclips or takes"
        elif any(c.get("speed", 1) != 1 or c.get("reverse") or c.get("hold",-1) >= 0 or
                 c.get("remap",1) != 1 or c.get("keyframes",{}).get("remap") or
                 any(c.get(k) for k in ("trans_in","trans_out","audio_fade_in","audio_fade_out","effects"))
                 for c in refs):
            reason = "Retime, transition or effect"
        spans = sorted((c["in_point"], c["in_point"] + c["duration"] * c.get("speed", 1)) for c in refs)
        ranges = []
        estimate = size
        if not reason:
            for a, b in spans:
                if a < 0 or b > dur + .001 or b <= a:
                    reason, ranges = "Outside source duration", []
                    break
                start = max(0., (math.floor(a*fps) - handles)/fps)
                end = min(dur, (math.ceil(b*fps) + handles)/fps)
                if ranges and start <= ranges[-1][1] + .5:
                    ranges[-1][1] = max(ranges[-1][1], end)
                else:
                    ranges.append([start, end])
            if ranges:
                # Approximate ProRes 422 at 147 Mb/s for 1080p30, plus PCM audio.
                rate = 147e6/8 * m["width"]*m["height"]/(1920*1080)*fps/30
                estimate = round(sum(b-a for a,b in ranges) *
                                 (rate + 3*m.get("sample_rate",0)*m.get("channels",0)))
        rows.append(dict(file=rel, used=spans, ranges=ranges, handles=handles if ranges else 0,
                         action=reason or "ProRes 422", estimated_bytes=estimate, outputs=[]))
    return rows


def split_ranges(data, row, names):
    rel = row["file"]
    refs = [c for c in clips(data) if c.get("path") == rel]
    for i, (start, end) in enumerate(row["ranges"]):
        key = rel
        if i:
            key = f"{rel}.part{i}"
            while key.casefold() in names:
                key += "_"
            names.add(key.casefold())
            data["media"][key] = dict(copy.deepcopy(data["media"][rel]), path=key)
            if rel in data["item_labels"]:
                data["item_labels"][key] = data["item_labels"][rel]
            for c in refs:
                if start <= c["in_point"] < end:
                    c["path"] = key
        yield key


def digest(path, cancelled):
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 << 20):
            if cancelled():
                raise InterruptedError()
            h.update(chunk)
    return h.hexdigest()


def verify(project, installed=None, cancelled=lambda: False):
    """Verify a moved package without reading paths outside its directory."""
    project = Path(project).resolve()
    root = project.parent
    manifest = root/"manifest.json"
    if cancelled():
        raise InterruptedError()
    if not manifest.is_file():
        return ["Missing manifest"]
    if manifest.resolve().parent != root:
        return ["External manifest"]
    try:
        report = json.loads(manifest.read_text(encoding="utf8"))
        entries = report["files"]
        if not isinstance(entries, dict) or any(not isinstance(v.get("sha256"), str) for v in entries.values()):
            return ["Invalid manifest"]
        if report["version"] == 1:
            errors = ["Legacy manifest · Project status unknown"]
        elif report["version"] == 2:
            original = report["project"]
            if original["path"] != project.name:
                return ["Wrong project · Expected " + str(original["path"])]
            errors = [] if digest(project, cancelled) == original["sha256"] else ["Project modified"]
        else:
            return ["Unsupported manifest"]
    except (KeyError, TypeError, AttributeError, ValueError):
        return ["Invalid manifest"]
    try:
        data = json.loads(project.read_text(encoding="utf8"))
        if data.get("app") != "AstroCut" or not isinstance(data["sequences"], list):
            return ["Invalid project"]
        paths = sorted(set(sources(data)) | set(entries))
        required = fonts(data)
    except (KeyError, TypeError, AttributeError, ValueError):
        return ["Invalid project"]
    for rel in paths:
        if cancelled():
            raise InterruptedError()
        path = (root / rel).resolve()
        if not path.is_relative_to(root/"Media") or not rel.startswith("Media/"):
            errors.append("External path: " + rel)
        elif not path.is_file():
            errors.append("Missing media: " + rel)
        elif rel not in entries or digest(path, cancelled) != entries[rel]["sha256"]:
            errors.append("Changed media: " + rel)
    if installed is not None:
        errors.extend("Missing font: " + name for name in required if name not in installed)
    return errors


def collect(data, files, destination, title, cancelled, progress, handles=None):
    parent = Path(destination)
    if not parent.is_dir():
        raise ValueError("Choose an existing destination folder.")
    rows = source_plan(data, files, handles)
    total = sum(size for _, size in files.values())
    if shutil.disk_usage(parent).free < sum(r["estimated_bytes"] for r in rows):
        raise ValueError("Not enough free disk space.")
    stage = Path(tempfile.mkdtemp(prefix=".astrocut-", dir=parent))
    done = 0
    try:
        (stage / "Media").mkdir()
        data=copy.deepcopy(data)
        names={dest.casefold() for dest,_ in files.values()}
        mapping={}
        for row, (source, (relative, size)) in zip(rows, files.items(), strict=True):
            if cancelled():
                raise InterruptedError()
            target = stage / relative
            if row["ranges"]:
                stamp = os.stat(source)
                # Partition references before changing any source-relative In points.
                pieces = list(split_ranges(data, row, names))
                for key in pieces:
                    if cancelled():
                        raise InterruptedError()
                    dest = f"Media/{target.stem}_trim.mov"
                    i = 1
                    while dest.casefold() in names:
                        i += 1
                        dest = f"Media/{target.stem}_trim_{i}.mov"
                    names.add(dest.casefold())
                    progress(done, total, "Transcoding " + target.name)
                    transcode_source(data, source, stage/dest, key, max(0, handles), cancelled)
                    mapping[key] = dest
                    row["outputs"].append(dest)
                if stamp.st_mtime_ns != os.stat(source).st_mtime_ns or stamp.st_size != size:
                    raise ValueError("Source changed while transcoding: " + source)
                done += size
                progress(done, total, dest)
                continue
            row["outputs"].append(relative)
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
        progress(done, total, "Verifying media")
        records = {}
        for rel in set(sources(data)):
            path = (stage/rel).resolve()
            if not path.is_relative_to((stage/"Media").resolve()) or not path.is_file():
                raise ValueError("Missing package dependency: " + rel)
            records[rel] = dict(bytes=path.stat().st_size, sha256=digest(path, cancelled))
        manifest = dict(version=2, sources=rows, files=records, fonts=fonts(data),
                        project=dict(path=project.name, sha256=digest(project, cancelled)))
        (stage/"manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf8")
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
