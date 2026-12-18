"""Effect presets (Effect Controls > Save Preset…): one or more video effects with their settings and
keyframes, kept in the app settings (not in a project) so every project can use them. They can be
renamed, replaced (Save Preset with the same name), deleted, and exported to / imported from a
.acpreset file (JSON).

A preset is {"name", "version", "effects": [effect dicts], "keys": {"<old effect id>:<param>": [[t, v, ...]]}}.
Keyframe times are relative to the clip start, as on the clip they came from. A preset may hold an effect
type this version does not know (from a newer version or a file): it is kept, and skipped when applied.
"""
from __future__ import annotations

import copy
import json

from . import recent
from .effects import EFFECT_DEFS, canonical_type, migrate
from .model import keys_value, new_id

KEY = "fx_presets"
VERSION = 1
FILE_FILTER = "AstroCut Effect Presets (*.acpreset);;All files (*.*)"
FILE_KIND = "astrocut-effect-presets"


def _valid(p) -> bool:
    return (isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"].strip() != ""
            and isinstance(p.get("effects"), list) and all(isinstance(e, dict) for e in p["effects"])
            and isinstance(p.get("keys", {}), dict))


def load() -> list[dict]:
    raw = recent.settings().value(KEY, "")
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    out = [p for p in data if _valid(p)] if isinstance(data, list) else []
    for p in out:
        migrate(p["effects"])
    return out


def _store(presets: list[dict]) -> None:
    st = recent.settings()
    st.setValue(KEY, json.dumps(presets))
    st.sync()


def get(name: str) -> dict | None:
    return next((p for p in load() if p["name"] == name), None)


def save(name: str, clip, fids: list[str]) -> dict | None:
    """Save the clip's effects `fids` (in stack order) as preset `name`. A preset of the same name is
    replaced where it is in the list (Update)."""
    name = name.strip()
    effects = [copy.deepcopy(e) for e in clip.effects if e.get("id") in fids and e.get("type") in EFFECT_DEFS]
    if not name or not effects:
        return None
    keys = {}
    for e in effects:
        for attr, kl in clip.keyframes.items():
            if attr.startswith(f"fx:{e['id']}:"):
                keys[attr[3:]] = copy.deepcopy(kl)
    preset = {"name": name, "version": VERSION, "effects": effects, "keys": keys}
    presets = load()
    i = next((i for i, p in enumerate(presets) if p["name"] == name), None)
    if i is None:
        presets.append(preset)
    else:
        presets[i] = preset
    _store(presets)
    return preset


def remove(name: str) -> bool:
    presets = load()
    rest = [p for p in presets if p["name"] != name]
    if len(rest) == len(presets):
        return False
    _store(rest)
    from . import fx_registry
    fx_registry.rename_id(f"preset:{name}", None)
    return True


def rename(old: str, new: str) -> bool:
    """False when `new` is empty, taken by another preset, or `old` does not exist."""
    new = new.strip()
    presets = load()
    p = next((p for p in presets if p["name"] == old), None)
    if p is None or not new or (new != old and any(q["name"] == new for q in presets)):
        return False
    if new == old:
        return True
    p["name"] = new
    _store(presets)
    from . import fx_registry
    fx_registry.rename_id(f"preset:{old}", f"preset:{new}")
    return True


def unique_name(name: str, taken) -> str:
    if name not in taken:
        return name
    i = 2
    while f"{name} ({i})" in taken:
        i += 1
    return f"{name} ({i})"


def export_file(names: list[str], path: str) -> int:
    """Write the presets `names` to a .acpreset file. Returns how many were written."""
    chosen = [p for p in load() if p["name"] in names]
    if not chosen:
        return 0
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"app": "AstroCut", "kind": FILE_KIND, "version": VERSION, "presets": chosen}, f, indent=1)
    return len(chosen)


def import_file(path: str) -> list[str]:
    """Add the presets of a .acpreset file (a name already used gets " (2)"…). Returns the new names.
    Raises ValueError when the file is not an effect preset file."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as ex:
        raise ValueError(f"Can't read the file: {ex}") from ex
    if isinstance(data, dict) and data.get("kind") == FILE_KIND:
        items = data.get("presets")
    elif isinstance(data, list):
        items = data
    else:
        items = None
    if not isinstance(items, list):
        raise ValueError("This is not an AstroCut effect preset file.")
    presets = load()
    taken = {p["name"] for p in presets}
    added = []
    for p in items:
        if not _valid(p):
            continue
        p = copy.deepcopy(p)
        p["name"] = unique_name(p["name"].strip(), taken)
        p.setdefault("version", VERSION)
        p.setdefault("keys", {})
        migrate(p["effects"])
        taken.add(p["name"])
        presets.append(p)
        added.append(p["name"])
    if added:
        _store(presets)
    return added


def missing_types(name: str) -> list[str]:
    """Effect types in the preset that this version can't draw (they are skipped when it is applied)."""
    p = get(name)
    return [] if p is None else [e.get("type", "?") for e in p["effects"]
                                 if canonical_type(e.get("type", "")) not in EFFECT_DEFS]


def _fit_keys(kl: list, dur: float) -> list:
    """Keyframes inside the clip: those past its end are replaced by one key holding the value there, so
    the animation inside the clip is the same and no two keys share a time."""
    kl = sorted(copy.deepcopy(kl), key=lambda k: k[0])
    inside = [k for k in kl if 0.0 <= k[0] <= dur]
    if kl and kl[0][0] < 0.0 and (not inside or inside[0][0] > 0.0):
        inside.insert(0, [0.0, keys_value(kl, 0.0)])
    if kl and kl[-1][0] > dur and (not inside or inside[-1][0] < dur):
        before = [k for k in kl if k[0] < dur]
        interp = [before[-1][2]] if before and len(before[-1]) > 2 and isinstance(before[-1][2], str) else []
        inside.append([dur, keys_value(kl, dur)] + interp)
    return inside


def apply(clip, name: str) -> list[str]:
    """Append the preset's effects to the clip (new ids, keyframes kept inside the clip). Returns new ids."""
    p = get(name)
    if p is None:
        return []
    out = []
    for e in p["effects"]:
        if canonical_type(e.get("type", "")) not in EFFECT_DEFS:
            continue
        ne = copy.deepcopy(e)
        ne["type"] = canonical_type(ne["type"])
        old, ne["id"] = e.get("id"), new_id()
        ne.setdefault("on", True)
        ne.setdefault("params", {})
        clip.effects.append(ne)
        out.append(ne["id"])
        for k, kl in p.get("keys", {}).items():
            fid, _, param = k.partition(":")
            if fid == old and param and isinstance(kl, list) and kl:
                keys = _fit_keys(kl, clip.duration)
                if keys:
                    clip.keyframes[f"fx:{ne['id']}:{param}"] = keys
    return out
