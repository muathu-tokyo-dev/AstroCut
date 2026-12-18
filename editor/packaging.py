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


def collect(data, files, destination, title, cancelled, progress):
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
        for source, (relative, size) in files.items():
            if cancelled():
                raise InterruptedError()
            target = stage / relative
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
