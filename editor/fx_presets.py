"""Effect presets (Effect Controls > Save Preset…): one or more video effects with their settings and
keyframes, kept in the app settings (not in a project) so every project can use them.

A preset is {"name", "effects": [effect dicts], "keys": {"<old effect id>:<param>": [[t, v, ...], ...]}}.
Keyframe times are relative to the clip start, as on the clip they came from.
"""
from __future__ import annotations

import copy
import json

from . import recent
from .effects import EFFECT_DEFS
from .model import new_id

KEY = "fx_presets"


def load() -> list[dict]:
    raw = recent.settings().value(KEY, "")
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("name") and isinstance(p.get("effects"), list)]


def _store(presets: list[dict]) -> None:
    st = recent.settings()
    st.setValue(KEY, json.dumps(presets))
    st.sync()


def get(name: str) -> dict | None:
    return next((p for p in load() if p["name"] == name), None)


def save(name: str, clip, fids: list[str]) -> dict | None:
    """Save the clip's effects `fids` (in stack order) as preset `name` (replaces one of the same name)."""
    name = name.strip()
    effects = [copy.deepcopy(e) for e in clip.effects if e.get("id") in fids and e.get("type") in EFFECT_DEFS]
    if not name or not effects:
        return None
    keys = {}
    for e in effects:
        for attr, kl in clip.keyframes.items():
            if attr.startswith(f"fx:{e['id']}:"):
                keys[attr[3:]] = copy.deepcopy(kl)
    preset = {"name": name, "effects": effects, "keys": keys}
    presets = [p for p in load() if p["name"] != name] + [preset]
    _store(presets)
    return preset


def remove(name: str) -> bool:
    presets = load()
    rest = [p for p in presets if p["name"] != name]
    if len(rest) == len(presets):
        return False
    _store(rest)
    return True


def apply(clip, name: str) -> list[str]:
    """Append the preset's effects to the clip (new ids, keyframes kept inside the clip). Returns new ids."""
    p = get(name)
    if p is None:
        return []
    out = []
    for e in p["effects"]:
        if e.get("type") not in EFFECT_DEFS:
            continue
        ne = copy.deepcopy(e)
        old, ne["id"] = e["id"], new_id()
        clip.effects.append(ne)
        out.append(ne["id"])
        for k, kl in p.get("keys", {}).items():
            fid, param = k.split(":", 1)
            if fid == old:
                keys = [[min(max(0.0, kk[0]), clip.duration)] + list(kk[1:]) for kk in copy.deepcopy(kl)]
                clip.keyframes[f"fx:{ne['id']}:{param}"] = keys
    return out
