"""Effect registry: one entry per item of the Effects panel (video / audio effects, video / audio
transitions, color presets, effect presets), with a stable id, a type, a folder path, a description,
search keywords, the clip kinds it goes on and a version. The id is the key the panel, the timeline drop
and `MainWindow.apply_effect_to` already use ("vfx:<type>", "trans:<type>", "afade", "audio:<name>",
"lumetri:<name>", "preset:<name>"), so nothing stored in projects changes.

The processing stays where it was (video effects: `effects.PROCESS` through `Renderer`, the same code for
preview and export; transitions: `render.transition_mods`; audio: `sound` / FFmpeg) — the registry only
describes. Favorites and Recently Used are lists of ids kept in the app settings (`recent.settings()`,
redirected by ASTROCUT_SETTINGS in tests).
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import recent
from .color import PRESETS
from .effects import EFFECT_CATEGORIES, EFFECT_DEFS, canonical_type
from .model import TRANSITIONS

VFX_KINDS = ("video", "image", "text", "shape", "color", "adjust", "nest", "bars", "leader")   # take video effects
COLOR_KINDS = ("video", "image", "adjust")                                                      # take Lumetri presets

KIND_LABELS = {"video_effect": "Video Effect", "audio_effect": "Audio Effect",
               "video_transition": "Video Transition", "audio_transition": "Audio Transition",
               "color_preset": "Color Preset", "preset": "Effect Preset"}

# id -> (description, keywords). Video effects take theirs from EFFECT_DEFS ("desc", "keywords").
INFO = {
    "audio:dialogue": ("Marks the clip as dialogue, reduces noise and enhances speech (Essential Sound).",
                       ("voice", "speech", "noise", "clarity", "essential sound")),
    "audio:denoise": ("Reduces steady background noise (hiss, hum, fans) on the clip.",
                      ("noise", "hiss", "clean", "essential sound")),
    "audio:music_duck": ("Marks the clip as music and lowers it automatically under dialogue.",
                         ("ducking", "music", "voice", "essential sound")),
    "afade": ("Crossfade at a cut (or a fade at a clip end) that keeps the loudness even: equal power, "
              "-3 dB at the middle.", ("fade", "crossfade", "audio", "constant power", "equal power")),
    "atrans:gain": ("Crossfade that changes the level linearly: can sound like a dip at the middle.",
                    ("fade", "crossfade", "audio", "linear", "constant gain")),
    "atrans:exp": ("Logarithmic fade: the level moves evenly in decibels, so it sounds smooth to the ear.",
                   ("fade", "crossfade", "audio", "logarithmic", "exponential", "smooth")),
    "trans:additive": ("Add light from the incoming shot, then fade out the original.", ("blend", "bright")),
    "trans:iris_diamond": ("Open a diamond around a chosen center.", ("iris", "reveal")),
    "trans:iris_cross": ("Reveal a cross expanding from a movable center.", ("iris", "reveal")),
    "trans:barn_doors": ("Open two edges from the middle.", ("wipe", "doors")),
    "trans:venetian": ("Reveal the next shot in parallel strips.", ("slats", "wipe")),
    "trans:checker_wipe": ("Wipe alternating groups of tiles.", ("checkerboard", "tiles")),
    "trans:random_blocks": ("Reveal tiles in a repeatable random order.", ("tiles", "wipe")),
    "trans:checkerboard": ("Grow alternating squares from their centers.", ("tiles", "wipe")),
    "trans:inset": ("Expand a rectangular reveal from a corner.", ("corner", "wipe")),
    "trans:paint_splatter": ("Scatter growing drops of paint across the frame.", ("dots", "wipe", "ink")),
    "trans:random_wipe": ("Sweep horizontal streaks with staggered starts.", ("strips", "wipe")),
    "trans:spiral_boxes": ("Turn over tiles in a spiral from the outside in.", ("tiles", "wipe")),
    "trans:wedge_wipe": ("Grow a triangular reveal from one edge.", ("triangle", "wipe")),
    "trans:zigzag_blocks": ("Reveal a row of blocks then change direction.", ("tiles", "wipe", "snake")),
    "trans:band_slide": ("Slide adjacent bands in from opposite sides.", ("motion", "stripes", "slide")),
    "trans:center_split": ("Slide two halves together over the outgoing shot.", ("motion", "slide")),
    "trans:whip": ("Whip the frame across the cut with a fast pan.", ("motion", "slide", "pan")),
    "trans:swish_pan": ("Sweep between shots with a directional streak and reflected edges.", ("swish pan",)),
    "trans:blur_dissolve": ("Defocus both shots through a soft dissolve.", ("blur dissolve",)),
    "trans:light_leaks": ("Sweep soft, animated light across the cut.", ("light leaks dissolve",)),
    "trans:crash_zoom": ("Punch in and spin through a dissolve with adjustable RGB separation.", ("crash zoom dissolve", "prism", "spin")),
    "trans:cross_zoom": ("Enlarge both shots while blending across the cut.", ("motion", "scale", "zoom")),
    "trans:non_additive": ("Blend by taking the brighter of the two fading channel values.", ("dissolve", "fade", "blend")),
    "trans:pinwheel": ("Rotate several radial blades around a chosen center.", ("spin", "wipe")),
    "trans:cross": ("Blends the outgoing clip into the incoming one.", ("dissolve", "fade", "mix", "blend")),
    "trans:clock_wipe": ("Sweeps around a movable center.", ("clock", "angular")),
    "trans:radial_wipe": ("Reveals the incoming clip in two fans.", ("radial", "angular")),
    "trans:dip_color": ("Fades through a custom color.", ("color", "fade")),
    "trans:dip_black": ("Fades the outgoing clip to black, then the incoming one up from black.",
                        ("fade", "black", "dip")),
    "trans:dip_white": ("Fades the outgoing clip to white, then the incoming one up from white.",
                        ("fade", "white", "flash", "dip")),
    "trans:push": ("The incoming clip pushes the outgoing one off the frame.", ("slide", "move")),
    "trans:wipe": ("A straight edge wipes the incoming clip over the outgoing one.", ("reveal", "edge")),
    "trans:zoom": ("Zooms into the outgoing clip and out of the incoming one.", ("scale", "zoom")),
    "trans:film_dissolve": ("A dissolve blended in linear light, like film: brighter, more natural mids.",
                            ("dissolve", "fade", "linear", "gamma", "blend")),
    "trans:iris_round": ("The incoming clip opens in a growing circle (Reverse: the outgoing one closes).",
                         ("circle", "iris", "round", "reveal", "shape")),
    "trans:iris_box": ("The incoming clip opens in a growing rectangle from the center.",
                       ("box", "rectangle", "iris", "reveal", "shape")),
    "trans:slide": ("The incoming clip slides in over the outgoing one.", ("move", "slide", "cover")),
    "trans:split": ("The outgoing clip splits in two halves that slide apart to show the incoming one.",
                    ("barn door", "split", "open", "doors")),
    "trans:band_wipe": ("Bands wipe in from alternate sides.", ("bands", "stripes", "wipe", "venetian")),
}
COLOR_DESC = "Lumetri Color look: replaces the clip's Lumetri settings."


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    kind: str                      # a KIND_LABELS key
    path: tuple = ()               # folders under the Effects panel root
    desc: str = ""
    keywords: tuple = ()
    version: int = 1

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    def matches(self, query: str) -> bool:
        """Every word of the query appears in the name, a keyword, a folder or the type."""
        words = query.lower().split()
        if not words:
            return True
        hay = " ".join((self.name, " ".join(self.keywords), " ".join(self.path), self.kind_label)).lower()
        return all(w in hay for w in words)

    def tooltip(self) -> str:
        return f"{self.name}\n{self.kind_label}" + (f"\n{self.desc}" if self.desc else "")


def _builtins() -> list[Entry]:
    out = []
    for n in PRESETS:
        if n != "Original":
            out.append(Entry(f"lumetri:{n}", n, "color_preset", ("Color Presets",), COLOR_DESC,
                             ("lumetri", "look", "grade", "color")))
    for key, name in (("audio:dialogue", "Dialogue – denoise & clarity"), ("audio:denoise", "DeNoise"),
                      ("audio:music_duck", "Music – Auto Ducking")):
        out.append(Entry(key, name, "audio_effect", ("Audio Effects",), *INFO[key]))
    out.append(Entry("afade", "Constant Power", "audio_transition", ("Audio Transitions",), *INFO["afade"]))
    out.append(Entry("atrans:gain", "Constant Gain", "audio_transition", ("Audio Transitions",), *INFO["atrans:gain"]))
    out.append(Entry("atrans:exp", "Exponential Fade", "audio_transition", ("Audio Transitions",),
                     *INFO["atrans:exp"]))
    for cat in EFFECT_CATEGORIES:
        for k, d in EFFECT_DEFS.items():
            if d["cat"] == cat:
                out.append(Entry(f"vfx:{k}", d["name"], "video_effect", ("Video Effects", cat), d.get("desc", ""),
                                 tuple(d.get("keywords", ())), d.get("version", 1)))
    for k, name in TRANSITIONS.items():
        desc, kw = INFO.get(f"trans:{k}", ("", ()))
        out.append(Entry(f"trans:{k}", name, "video_transition", ("Video Transitions",), desc, kw))
    return out


BUILTINS = _builtins()
_BY_ID = {e.id: e for e in BUILTINS}
TOP_FOLDERS = ("Color Presets", "Audio Effects", "Audio Transitions", "Video Effects", "Video Transitions")


def canonical_id(key: str) -> str:
    """The current id of a stored id (an effect type renamed in a later version keeps working)."""
    if key.startswith("vfx:"):
        return "vfx:" + canonical_type(key[4:])
    return key


def preset_entries() -> list[Entry]:
    from . import fx_presets
    out = []
    for p in fx_presets.load():
        types = [EFFECT_DEFS[canonical_type(e.get("type", ""))]["name"] for e in p["effects"]
                 if canonical_type(e.get("type", "")) in EFFECT_DEFS]
        desc = "Effects: " + ", ".join(types) if types else "No effect this version knows."
        out.append(Entry(f"preset:{p['name']}", p["name"], "preset", ("Presets",), desc,
                         tuple(t.lower() for t in types), int(p.get("version", 1))))
    return out


def get(key: str) -> Entry | None:
    key = canonical_id(key or "")
    if key.startswith("preset:"):
        return next((e for e in preset_entries() if e.id == key), None)
    return _BY_ID.get(key)


def tree() -> list:
    """The panel's built-in folders: [(folder, [entry | (sub-folder, [entry, ...])]), ...]."""
    out = []
    for top in TOP_FOLDERS:
        items = [e for e in BUILTINS if e.path == (top,)]
        subs = []
        for e in BUILTINS:
            if len(e.path) == 2 and e.path[0] == top and e.path[1] not in subs:
                subs.append(e.path[1])
        items += [(s, [e for e in BUILTINS if e.path == (top, s)]) for s in subs]
        out.append((top, items))
    return out


def accepts(entry: Entry, clip, project=None) -> bool:
    """Whether the item can go on `clip` (an audio clip linked to video counts for video effects, and a
    video clip linked to audio for audio effects — `apply_effect_to` puts it on the partner)."""
    linked = project.linked(clip) if project is not None else [clip]
    kinds = {clip.kind} | {x.kind for x in linked}
    if entry.kind in ("video_effect", "preset"):
        return any(k in VFX_KINDS for k in kinds)
    if entry.kind in ("audio_effect", "audio_transition"):
        return "audio" in kinds
    if entry.kind == "color_preset":
        return clip.kind in COLOR_KINDS
    if entry.kind == "video_transition":
        if project is None:
            return clip.kind not in ("audio", "adjust")
        from .transitions import video_target
        return video_target(project, clip, True) is not None
    return True


# ------------------------------------------------------------------ Favorites / Recently Used
FAV_KEY = "fx_favorites"
RECENT_KEY = "fx_recent"
RECENT_MAX = 10


def _ids(key: str) -> list[str]:
    raw = recent.settings().value(key, "")
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    out = []
    for k in data:
        if isinstance(k, str) and canonical_id(k) not in out:
            out.append(canonical_id(k))
    return out


def _store(key: str, ids: list[str]) -> None:
    st = recent.settings()
    st.setValue(key, json.dumps(ids))
    st.sync()


def favorites() -> list[str]:
    return _ids(FAV_KEY)


def is_favorite(key: str) -> bool:
    return canonical_id(key) in favorites()


def set_favorite(key: str, on: bool) -> None:
    key = canonical_id(key)
    ids = [k for k in favorites() if k != key] + ([key] if on else [])
    _store(FAV_KEY, ids)


def recently_used() -> list[str]:
    return _ids(RECENT_KEY)


def note_used(key: str) -> None:
    key = canonical_id(key)
    _store(RECENT_KEY, ([key] + [k for k in recently_used() if k != key])[:RECENT_MAX])


def clear_recent() -> None:
    _store(RECENT_KEY, [])


def rename_id(old: str, new: str | None) -> None:
    """A preset was renamed (new) or deleted (None): follow it in Favorites and Recently Used."""
    for key in (FAV_KEY, RECENT_KEY):
        ids = _ids(key)
        if old in ids:
            _store(key, [new if k == old else k for k in ids if new is not None or k != old])
