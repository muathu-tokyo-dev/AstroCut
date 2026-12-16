"""Recent-projects store shared by the Home screen and the editor.

Entries live in QSettings as a JSON list of dicts:
    {path, name, last_opened, created, pinned, thumb, duration, width, height, fps, ignore_autosave}
At most MAX_ENTRIES are kept; pinned entries always sort first.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time

from PyQt6.QtCore import QSettings

KEY = "recent_projects"
LEGACY_KEY = "recent"
MAX_ENTRIES = 30


def settings() -> QSettings:
    """App settings. ASTROCUT_SETTINGS=<file.ini> redirects them (used by tests to keep the registry clean)."""
    ini = os.environ.get("ASTROCUT_SETTINGS")
    if ini:
        return QSettings(ini, QSettings.Format.IniFormat)
    return QSettings("AstroCut", "AstroCut")


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def same(a: str, b: str) -> bool:
    return _norm(a) == _norm(b)


def autosave_path(path: str) -> str:
    return os.path.splitext(path)[0] + ".autosave.hcproj"


def thumb_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "AstroCut", "thumbs")
    os.makedirs(d, exist_ok=True)
    return d


def thumb_path(path: str) -> str:
    h = hashlib.sha1(_norm(path).encode("utf-8")).hexdigest()[:16]
    return os.path.join(thumb_dir(), h + ".png")


def _new_entry(path: str) -> dict:
    try:
        created = os.path.getctime(path)
    except OSError:
        created = time.time()
    return {"path": path, "name": os.path.splitext(os.path.basename(path))[0], "last_opened": 0.0,
            "created": created, "pinned": False, "thumb": ""}


def load() -> list[dict]:
    s = settings()
    raw = s.value(KEY, "")
    entries: list[dict] = []
    if raw:
        try:
            entries = [e for e in json.loads(raw) if isinstance(e, dict) and e.get("path")]
        except (ValueError, TypeError):
            entries = []
    else:
        legacy = s.value(LEGACY_KEY, []) or []
        if isinstance(legacy, str):
            legacy = [legacy]
        now = time.time()
        for i, p in enumerate(legacy):
            e = _new_entry(p)
            try:
                e["last_opened"] = os.path.getmtime(p)
            except OSError:
                e["last_opened"] = now - 60 * (i + 1)
            entries.append(e)
        if entries:
            store(entries)
    return order(entries)


def order(entries: list[dict], key: str = "last_opened") -> list[dict]:
    if key == "name":
        rest = sorted(entries, key=lambda e: e.get("name", "").lower())
    elif key == "created":
        rest = sorted(entries, key=lambda e: e.get("created", 0), reverse=True)
    else:
        rest = sorted(entries, key=lambda e: e.get("last_opened", 0), reverse=True)
    return [e for e in rest if e.get("pinned")] + [e for e in rest if not e.get("pinned")]


def store(entries: list[dict]) -> None:
    entries = order(entries)
    if len(entries) > MAX_ENTRIES:
        pinned = [e for e in entries if e.get("pinned")]
        others = [e for e in entries if not e.get("pinned")]
        entries = pinned + others[:max(0, MAX_ENTRIES - len(pinned))]
    settings().setValue(KEY, json.dumps(entries, ensure_ascii=False))


def find(entries: list[dict], path: str) -> dict | None:
    return next((e for e in entries if same(e["path"], path)), None)


def touch(path: str, **meta) -> dict:
    """Mark a project as just opened/saved, updating any metadata given."""
    entries = load()
    e = find(entries, path)
    if e is None:
        e = _new_entry(path)
        entries.append(e)
    e["path"] = path
    e["name"] = os.path.splitext(os.path.basename(path))[0]
    e["last_opened"] = time.time()
    e.update({k: v for k, v in meta.items() if v is not None})
    store(entries)
    return e


def update(path: str, **fields) -> None:
    entries = load()
    e = find(entries, path)
    if e is not None:
        e.update(fields)
        store(entries)


def set_pinned(path: str, pinned: bool) -> None:
    update(path, pinned=bool(pinned))


def remove(path: str) -> None:
    """Remove from the list only — the project file itself is never touched."""
    store([e for e in load() if not same(e["path"], path)])


def relocate(old: str, new: str) -> None:
    entries = [e for e in load() if not same(e["path"], new)]
    e = find(entries, old)
    if e is None:
        e = _new_entry(new)
        entries.append(e)
    old_thumb = e.get("thumb", "")
    e["path"] = new
    e["name"] = os.path.splitext(os.path.basename(new))[0]
    if old_thumb and os.path.exists(old_thumb):
        nt = thumb_path(new)
        try:
            os.replace(old_thumb, nt)
            e["thumb"] = nt
        except OSError:
            pass
    store(entries)


def pending_recovery(entries: list[dict]) -> list[dict]:
    """Entries whose autosave is newer than the saved project and was not dismissed."""
    out = []
    for e in entries:
        a = autosave_path(e["path"])
        try:
            am = os.path.getmtime(a)
        except OSError:
            continue
        try:
            pm = os.path.getmtime(e["path"])
        except OSError:
            pm = 0.0
        if am > pm + 1 and abs(e.get("ignore_autosave", 0) - am) > 0.5:
            out.append(e)
    return out


def project_meta(path: str) -> dict:
    """Read duration / size / fps straight from a .hcproj without building the whole project."""
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    if d.get("sequences"):      # version 3: the sequence that was open
        d = next((q for q in d["sequences"] if q.get("id") == d.get("active")), d["sequences"][0])
    end = 0.0
    for c in d.get("clips", []) or []:
        try:
            end = max(end, float(c.get("start", 0)) + float(c.get("duration", 0)))
        except (TypeError, ValueError):
            pass
    return {"duration": end, "width": int(d.get("width", 1920)), "height": int(d.get("height", 1080)),
            "fps": int(d.get("fps", 30))}


def ago(ts: float, now: float | None = None) -> str:
    if not ts:
        return "never opened"
    s = max(0, (now or time.time()) - ts)
    if s < 60:
        return "opened just now"
    for unit, n in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if s >= n:
            v = int(s // n)
            if unit == "day" and v == 1:
                return "opened yesterday"
            if unit == "day" and v >= 30:
                return "opened " + time.strftime("%b %d, %Y", time.localtime(ts))
            return f"opened {v} {unit}{'s' if v != 1 else ''} ago"
    return "opened just now"


def fmt_duration(sec: float) -> str:
    sec = int(round(sec or 0))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
