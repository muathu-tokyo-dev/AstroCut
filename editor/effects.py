"""Video effects stack (Clip.effects): definitions + processing.

Each effect instance on a clip is a dict {"id", "type", "on", "params"}. Numeric parameters can be
keyframed under the attribute name "fx:<id>:<param>" (see Clip.value). Processing works on
premultiplied BGRA uint8 arrays (the layer image before Motion / Opacity, like Premiere), so the same
code serves preview and export. Pixel-sized parameters are in sequence pixels; `k` converts them to
pixels of the image being processed.
"""
from __future__ import annotations

import math

from functools import lru_cache

import cv2
import numpy as np

# param kinds: num (keyframeable) | bool | choice | color
def _num(key, label, lo, hi, default, step=1.0, dec=1, suffix=""):
    return {"key": key, "label": label, "kind": "num", "lo": lo, "hi": hi, "default": default,
            "step": step, "dec": dec, "suffix": suffix}


EFFECT_DEFS = {
    "gaussian_blur": {
        "name": "Gaussian Blur", "cat": "Blur & Sharpen",
        "params": [_num("blurriness", "Blurriness", 0, 500, 20.0, 1, 1),
                   {"key": "dimensions", "label": "Blur Dimensions", "kind": "choice", "default": "both",
                    "choices": [("both", "Horizontal and Vertical"), ("h", "Horizontal"), ("v", "Vertical")]},
                   {"key": "repeat_edges", "label": "Repeat Edge Pixels", "kind": "bool", "default": False}]},
    "sharpen": {
        "name": "Sharpen", "cat": "Blur & Sharpen",
        "params": [_num("amount", "Sharpen Amount", 0, 500, 50.0, 1, 0)]},
    "crop": {
        "name": "Crop", "cat": "Transform",
        "params": [_num("left", "Left", 0, 100, 0.0, 0.5, 1, " %"), _num("top", "Top", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("right", "Right", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("bottom", "Bottom", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("feather", "Edge Feather", 0, 500, 0.0, 1, 0, " px")]},
    "mirror": {
        "name": "Mirror", "cat": "Distort",
        "params": [_num("center_x", "Reflection Center X", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("center_y", "Reflection Center Y", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("angle", "Reflection Angle", -3600, 3600, 0.0, 1, 1, " °")]},
    "lens_distortion": {
        "name": "Lens Distortion", "cat": "Distort",
        "params": [_num("curvature", "Curvature", -100, 100, 0.0, 1, 0),
                   _num("v_decenter", "Vertical Decentering", -100, 100, 0.0, 1, 0),
                   _num("h_decenter", "Horizontal Decentering", -100, 100, 0.0, 1, 0)]},
    "black_white": {"name": "Black & White", "cat": "Image Control", "params": []},
    "tint": {
        "name": "Tint", "cat": "Image Control",
        "params": [{"key": "map_black", "label": "Map Black To", "kind": "color", "default": "#000000"},
                   {"key": "map_white", "label": "Map White To", "kind": "color", "default": "#ffffff"},
                   _num("amount", "Amount to Tint", 0, 100, 100.0, 1, 1, " %")]},
    "transform": {
        "name": "Transform", "cat": "Distort",
        "params": [_num("anchor_x", "Anchor Point X", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("anchor_y", "Anchor Point Y", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("pos_x", "Position X", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("pos_y", "Position Y", -100, 200, 50.0, 0.5, 1, " %"),
                   {"key": "uniform", "label": "Uniform Scale", "kind": "bool", "default": True},
                   _num("scale_h", "Scale Height", 0, 1000, 100.0, 1, 1, " %"),
                   _num("scale_w", "Scale Width", 0, 1000, 100.0, 1, 1, " %"),
                   _num("skew", "Skew", -89, 89, 0.0, 0.5, 1, " °"),
                   _num("skew_axis", "Skew Axis", -3600, 3600, 0.0, 1, 1, " °"),
                   _num("rotation", "Rotation", -3600, 3600, 0.0, 1, 1, " °"),
                   _num("opacity", "Opacity", 0, 100, 100.0, 1, 1, " %")]},
    "warp_stabilizer": {
        "name": "Warp Stabilizer", "cat": "Distort",
        "params": [_num("smoothness", "Smoothness", 0, 1000, 50.0, 1, 0, " %"),
                   {"key": "framing", "label": "Framing", "kind": "choice", "default": "crop",
                    "choices": [("crop", "Stabilize, Crop, Auto-scale"), ("stabilize", "Stabilize Only")]}]},
    "ultra_key": {
        "name": "Ultra Key", "cat": "Keying",
        "params": [{"key": "output", "label": "Output", "kind": "choice", "default": "composite",
                    "choices": [("composite", "Composite"), ("alpha", "Alpha Channel"), ("color", "Color Channel")]},
                   {"key": "key_color", "label": "Key Color", "kind": "color", "default": "#00ff00"},
                   _num("tolerance", "Tolerance", 0, 100, 30.0, 0.5, 1),
                   _num("softness", "Softness", 0, 100, 15.0, 0.5, 1),
                   _num("pedestal", "Pedestal", 0, 100, 10.0, 0.5, 1),
                   _num("choke", "Choke", 0, 100, 0.0, 0.5, 1),
                   _num("soften", "Soften", 0, 100, 0.0, 0.5, 1),
                   _num("spill", "Spill Suppression", 0, 100, 50.0, 0.5, 1)]},
    "brightness_contrast": {
        "name": "Brightness & Contrast", "cat": "Color Correction",
        "params": [_num("brightness", "Brightness", -100, 100, 0.0, 0.5, 1),
                   _num("contrast", "Contrast", -100, 100, 0.0, 0.5, 1)]},
    "invert": {
        "name": "Invert", "cat": "Channel",
        "params": [_num("blend", "Blend With Original", 0, 100, 0.0, 1, 0, " %")]},
    "mosaic": {
        "name": "Mosaic", "cat": "Stylize",
        "params": [_num("h_blocks", "Horizontal Blocks", 1, 1000, 32.0, 1, 0),
                   _num("v_blocks", "Vertical Blocks", 1, 1000, 18.0, 1, 0),
                   {"key": "sharp", "label": "Sharp Colors", "kind": "bool", "default": False}]},
    "posterize": {
        "name": "Posterize", "cat": "Stylize",
        "params": [_num("levels", "Level", 2, 32, 6.0, 1, 0)]},
    "find_edges": {
        "name": "Find Edges", "cat": "Stylize",
        "params": [{"key": "invert", "label": "Invert", "kind": "bool", "default": False},
                   _num("blend", "Blend With Original", 0, 100, 0.0, 1, 0, " %")]},
    "noise": {
        "name": "Noise", "cat": "Noise & Grain",
        "params": [_num("amount", "Amount of Noise", 0, 100, 20.0, 0.5, 1, " %"),
                   {"key": "color_noise", "label": "Use Color Noise", "kind": "bool", "default": True}]},
    "drop_shadow": {
        "name": "Drop Shadow", "cat": "Perspective",
        "params": [{"key": "color", "label": "Shadow Color", "kind": "color", "default": "#000000"},
                   _num("opacity", "Opacity", 0, 100, 50.0, 1, 0, " %"),
                   _num("direction", "Direction", -3600, 3600, 135.0, 1, 1, " °"),
                   _num("distance", "Distance", 0, 4000, 10.0, 1, 1, " px"),
                   _num("softness", "Softness", 0, 500, 10.0, 1, 1, " px"),
                   {"key": "shadow_only", "label": "Shadow Only", "kind": "bool", "default": False}]},
    "horizontal_flip": {"name": "Horizontal Flip", "cat": "Transform", "params": []},
    "vertical_flip": {"name": "Vertical Flip", "cat": "Transform", "params": []},
    "corner_pin": {
        "name": "Corner Pin", "cat": "Distort",
        "params": [_num("ul_x", "Upper Left X", -500, 600, 0.0, 0.5, 1, " %"),
                   _num("ul_y", "Upper Left Y", -500, 600, 0.0, 0.5, 1, " %"),
                   _num("ur_x", "Upper Right X", -500, 600, 100.0, 0.5, 1, " %"),
                   _num("ur_y", "Upper Right Y", -500, 600, 0.0, 0.5, 1, " %"),
                   _num("ll_x", "Lower Left X", -500, 600, 0.0, 0.5, 1, " %"),
                   _num("ll_y", "Lower Left Y", -500, 600, 100.0, 0.5, 1, " %"),
                   _num("lr_x", "Lower Right X", -500, 600, 100.0, 0.5, 1, " %"),
                   _num("lr_y", "Lower Right Y", -500, 600, 100.0, 0.5, 1, " %")]},
    "directional_blur": {
        "name": "Directional Blur", "cat": "Blur & Sharpen",
        "params": [_num("direction", "Direction", -3600, 3600, 0.0, 1, 1, " °"),
                   _num("length", "Blur Length", 0, 1000, 10.0, 1, 1, " px"),
                   {"key": "edge", "label": "Edges", "kind": "choice", "default": "transparent",
                    "choices": [("transparent", "Transparent"), ("repeat", "Repeat"), ("mirror", "Mirror")]}]},
    "radial_blur": {
        "name": "Radial Blur", "cat": "Blur & Sharpen",
        "params": [_num("amount", "Amount", 0, 100, 10.0, 0.5, 1),
                   _num("center_x", "Center X", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("center_y", "Center Y", -100, 200, 50.0, 0.5, 1, " %"),
                   {"key": "method", "label": "Type", "kind": "choice", "default": "spin",
                    "choices": [("spin", "Spin"), ("zoom", "Zoom")]},
                   {"key": "quality", "label": "Antialiasing (Best Quality)", "kind": "choice", "default": "low",
                    "choices": [("low", "Low"), ("high", "High")]}]},
    "unsharp_mask": {
        "name": "Unsharp Mask", "cat": "Blur & Sharpen",
        "params": [_num("amount", "Amount", 0, 500, 50.0, 1, 0, " %"),
                   _num("radius", "Radius", 0.1, 250, 1.0, 0.1, 1, " px"),
                   _num("threshold", "Threshold", 0, 255, 0.0, 1, 0)]},
    "levels": {
        "name": "Levels", "cat": "Adjust",
        "params": [_num("in_black", "Input Black Level", 0, 255, 0.0, 1, 0),
                   _num("in_white", "Input White Level", 0, 255, 255.0, 1, 0),
                   _num("gamma", "Gamma", 0.1, 10, 1.0, 0.01, 2),
                   _num("out_black", "Output Black Level", 0, 255, 0.0, 1, 0),
                   _num("out_white", "Output White Level", 0, 255, 255.0, 1, 0)] +
                  [_num(channel+"_"+key, channel.title()+" "+title, *spec)
                   for channel in ("red", "green", "blue")
                   for key,title,spec in (("in_black","Input Black",(0,255,0.,1,0)),
                                          ("in_white","Input White",(0,255,255.,1,0)),
                                          ("gamma","Gamma",(.1,10,1.,.01,2)),
                                          ("out_black","Output Black",(0,255,0.,1,0)),
                                          ("out_white","Output White",(0,255,255.,1,0)))]},
    "color_key": {
        "name": "Color Key", "cat": "Keying",
        "params": [{"key": "key_color", "label": "Key Color", "kind": "color", "default": "#0000ff"},
                   _num("tolerance", "Color Tolerance", 0, 255, 30.0, 1, 0),
                   _num("edge_thin", "Edge Thin", -5, 5, 0.0, 1, 0),
                   _num("edge_feather", "Edge Feather", 0, 10, 0.0, 0.1, 1)]},
    "luma_key": {
        "name": "Luma Key", "cat": "Keying",
        "params": [_num("threshold", "Threshold", 0, 100, 25.0, 0.5, 1, " %"),
                   _num("cutoff", "Cutoff", 0, 100, 0.0, 0.5, 1, " %"),
                   {"key": "key_out", "label": "Key Out", "kind": "choice", "default": "dark",
                    "choices": [("dark", "Darker Areas"), ("bright", "Brighter Areas")]}]},
}
# registry metadata (fx_registry / Effects panel): description, search keywords; "version" of the parameter set
_INFO = {
    "gaussian_blur": ("Blurs the image evenly; can blur only horizontally or vertically.", ("soft", "defocus", "blur")),
    "sharpen": ("Increases contrast at edges to make the image look crisper.", ("detail", "crisp", "unsharp")),
    "crop": ("Trims the edges of the layer, with an optional feathered edge.", ("trim", "edge", "letterbox")),
    "mirror": ("Reflects the image across a line through a center point.", ("reflect", "flip", "symmetry")),
    "lens_distortion": ("Bends the image like a wide-angle or fisheye lens.", ("fisheye", "barrel", "warp")),
    "black_white": ("Turns the image into grayscale.", ("grayscale", "monochrome", "desaturate", "bw")),
    "tint": ("Maps dark and light tones to two colors.", ("duotone", "colorize", "monochrome")),
    "transform": ("Moves, scales, skews and rotates the layer inside the effect stack, with its own opacity.",
                  ("position", "scale", "skew", "rotate", "move")),
    "warp_stabilizer": ("Analyzes the clip and smooths camera shake.", ("shake", "stabilize", "steady", "jitter")),
    "ultra_key": ("Removes a key color (green / blue screen) with matte and spill controls.",
                  ("chroma", "green screen", "blue screen", "keying", "matte", "transparent")),
    "brightness_contrast": ("Adjusts the brightness and contrast of the whole image.",
                            ("exposure", "light", "levels")),
    "invert": ("Inverts the colors of the image.", ("negative", "reverse")),
    "mosaic": ("Fills the image with solid-color blocks.", ("pixelate", "censor", "blocks", "blur face")),
    "posterize": ("Reduces the number of tone levels in each channel.", ("levels", "cartoon", "banding")),
    "find_edges": ("Outlines the edges of the image like a drawing.", ("outline", "sketch", "lines")),
    "noise": ("Adds random grain that changes every frame.", ("grain", "film", "static")),
    "drop_shadow": ("Draws a soft shadow behind the layer's alpha.", ("shadow", "depth")),
    "horizontal_flip": ("Flips the layer left to right.", ("mirror", "reverse", "flop")),
    "vertical_flip": ("Flips the layer upside down.", ("mirror", "upside down")),
    "corner_pin": ("Moves each of the four corners to distort the layer into any quadrilateral.",
                   ("perspective", "screen replace", "four corner", "distort", "pin")),
    "directional_blur": ("Blurs along one direction, like motion.", ("motion blur", "streak", "speed")),
    "radial_blur": ("Blurs around a center point: Spin rotates, Zoom streaks outward.",
                    ("spin", "zoom", "rotate", "circular", "motion")),
    "unsharp_mask": ("Sharpens edges with a radius, and a threshold that leaves flat areas alone.",
                     ("sharpen", "detail", "crisp")),
    "levels": ("Remaps input black, white and gamma to the output range.",
               ("contrast", "gamma", "black point", "white point", "histogram")),
    "color_key": ("Makes every pixel close to the key color transparent.",
                  ("chroma", "transparent", "keying", "green screen", "blue screen")),
    "luma_key": ("Makes dark (or bright) areas transparent by brightness.",
                 ("luminance", "brightness", "black", "white", "transparent", "keying")),
}
EFFECT_DEFS["curve_lut"] = {
    "name": "RGB Curves & LUT", "cat": "Color Correction",
    "params": [
        {"key": "lut", "label": "Load LUT…", "kind": "lut", "default": "", "group": "Input LUT"},
        dict(_num("lut_intensity", "Intensity", 0, 100, 100., 1, 1, " %"), visible_if="lut"),
        {"key": "curve_master", "label": "Master", "kind": "curve", "default": None, "group": "RGB Curves"},
        *({"key": "curve_" + channel, "label": channel.title(), "kind": "curve", "default": None}
          for channel in ("red", "green", "blue"))]}
_INFO["curve_lut"] = ("Apply a .cube LUT followed by master and channel curves.", ("grade", "color"))
EFFECT_DEFS["channel_blur"] = {
    "name": "Channel Blur", "cat": "Blur & Sharpen",
    "params": [_num(ch, ch.title()+" Blurriness", 0, 250, 12. if ch == "red" else 0., 1., 1)
               for ch in ("red", "green", "blue", "alpha")] +
              [{"key": "repeat_edges", "label": "Repeat Edge Pixels", "kind": "bool", "default": True}]}
EFFECT_DEFS["alpha_adjust"] = {
    "name": "Alpha Adjust", "cat": "Channel",
    "params": [_num("opacity", "Opacity", 0., 100., 100., 1., 1, " %"),
               {"key": "invert", "label": "Invert Alpha", "kind": "bool", "default": False}]}
EFFECT_DEFS["asc_cdl"] = {
    "name": "ASC CDL", "cat": "Color Correction",
    "params": [_num(kind+"_"+ch, kind.title()+" "+ch.title(), lo, hi, default, .01, 3)
               for kind, lo, hi, default in (("slope", 0., 4., 1.), ("offset", -1., 1., 0.), ("power", .01, 4., 1.))
               for ch in ("red", "green", "blue")] + [_num("saturation", "Saturation", 0., 4., 1., .01, 3)]}
_INFO.update(channel_blur=("Blur red, green, blue and alpha independently.", ("rgb", "soften", "color")),
             alpha_adjust=("Control opacity or invert the alpha channel before later effects.", ("opacity", "invert")),
             asc_cdl=("Balance RGB slope, offset, power and saturation in SDR.", ("grade", "sop", "cdl", "color")))
EFFECT_DEFS.update({
    "fast_box_blur": {"name": "Fast Box Blur", "cat": "Blur & Sharpen",
                      "params": [_num("radius", "Blur Radius", 0, 200, 6, 1, 1, " px"),
                                 _num("passes", "Iterations", 1, 4, 2, 1, 0)]},
    "focus_blur": {"name": "Focus Blur", "cat": "Blur & Sharpen",
                   "params": [_num("radius", "Blur Radius", 0, 150, 12, 1, 1, " px"),
                              _num("center", "Center Y", 0, 100, 50, 1, 1, " %"),
                              _num("band", "Focus Width", 0, 100, 20, 1, 1, " %"),
                              _num("falloff", "Falloff", 0, 100, 25, 1, 1, " %")]},
    "replicate": {"name": "Replicate", "cat": "Stylize",
                  "params": [_num("count", "Count", 1, 16, 3, 1, 0)]},
    "threshold": {"name": "Threshold", "cat": "Stylize",
                  "params": [_num("level", "Level", 0, 255, 128, 1, 0)]},
    "solarize": {"name": "Solarize", "cat": "Stylize",
                 "params": [_num("level", "Threshold", 0, 255, 160, 1, 0)]},
    "exposure": {"name": "Exposure", "cat": "Color Correction",
                 "params": [_num("stops", "Exposure", -8, 8, .5, .1, 2, " EV"),
                            _num("offset", "Offset", -1, 1, 0, .01, 3)]},
    "gamma": {"name": "Gamma Correction", "cat": "Image Control",
              "params": [_num("gamma", "Gamma", .1, 5, 1.3, .05, 2)]},
    "rgb_split": {"name": "RGB Split", "cat": "Channel",
                  "params": [_num("x", "Horizontal", -250, 250, 6, 1, 1, " px"),
                             _num("y", "Vertical", -250, 250, 0, 1, 1, " px")]},
    "channel_mixer": {"name": "Channel Mixer", "cat": "Color Correction",
                      "params": [_num(o+i, out+" from "+src, -200, 200, 100 if o == i else 0, 1, 1, " %")
                                 for o, out in zip("rgb", ("Red", "Green", "Blue"))
                                 for i, src in zip("rgb", ("Red", "Green", "Blue"))]},
    "edge_feather": {"name": "Edge Feather", "cat": "Transform",
                     "params": [_num("width", "Amount", 0, 500, 20, 1, 1, " px")]},
    "linear_wipe": {"name": "Linear Wipe", "cat": "Transform",
                    "params": [_num("completion", "Transition Completion", 0, 100, 50, 1, 1, " %"),
                               _num("angle", "Wipe Angle", -360, 360, 90, 1, 1, "°"),
                               _num("feather", "Feather", 0, 500, 15, 1, 1, " px")]},
})
_INFO.update({
    "fast_box_blur": ("Smooth pixels with repeated square averages.", ("blur", "soften")),
    "focus_blur": ("Keep a horizontal band sharp with a gradual blur above and below.", ("tilt shift", "focus")),
    "replicate": ("Repeat the frame in a square grid.", ("tile", "repeat")),
    "threshold": ("Separate shadows and highlights into black and white.", ("binary", "luma")),
    "solarize": ("Invert channels above a chosen threshold.", ("negative", "film")),
    "exposure": ("Adjust exposure in stops and offset in linear light.", ("light", "brightness")),
    "gamma": ("Lift or darken midtones while holding black and white.", ("tone", "midtone")),
    "rgb_split": ("Offset red and blue in opposite directions.", ("channel offset", "glitch")),
    "channel_mixer": ("Mix the red, green and blue inputs into each output channel.", ("rgb", "matrix")),
    "edge_feather": ("Fade the edges of the frame into transparency.", ("matte", "alpha")),
    "linear_wipe": ("Animate a soft edge to reveal the layer below.", ("angle", "alpha", "transition")),
})

EFFECT_DEFS["camera_shake"] = {
    "name": "Camera Shake", "cat": "Distort",
    "params": [
        _num("amount", "Amplitude", 0, 300, 75),
        _num("x", "Horizontal (%)", 0, 30, 2, 0.1),
        _num("y", "Vertical (%)", 0, 30, 2, 0.1),
        _num("speed", "Speed", 0, 30, 4, 0.1),
        _num("roll", "Roll (degrees)", 0, 45, 1, 0.1),
        _num("zoom", "Zoom (%)", 0, 50, 1, 0.1),
        _num("scale", "Post Scale (%)", 50, 200, 100),
        _num("seed", "Seed", 0, 9999, 7, 1, 0),
        {"key": "edge", "label": "Edges", "kind": "choice", "default": "mirror",
         "choices": [("mirror", "Mirror"), ("repeat", "Repeat"), ("wrap", "Wrap"), ("transparent", "Transparent")]}]}
_INFO["camera_shake"] = ("Animate handheld motion with repeatable translation, roll and zoom.", ("impact", "handheld", "jitter"))

EFFECT_DEFS["glow"] = {
    "name": "Glow", "cat": "Stylize",
    "params": [
        _num("threshold", "Threshold (%)", 0, 100, 65),
        _num("radius", "Radius (px)", 0, 250, 18),
        _num("intensity", "Intensity (%)", 0, 500, 120),
        {"key": "blend", "label": "Blend", "kind": "choice", "default": "screen",
         "choices": [("screen", "Screen"), ("add", "Add")]}]}
_INFO["glow"] = ("Bloom bright areas and text over transparent backgrounds.", ("bloom", "halo", "light"))

EFFECT_DEFS["video_glitch"] = {
    "name": "Video Glitch", "cat": "Stylize",
    "params": [
        _num("amount", "Intensity (%)", 0, 100, 75),
        _num("interval", "Interval (s)", 0.05, 10, 0.5, 0.05, 2),
        _num("duration", "Duration (%)", 0, 100, 45),
        _num("bands", "Bands", 1, 30, 8, 1, 0),
        _num("shift", "Displacement (%)", 0, 50, 9, 0.1),
        _num("split", "RGB Split (px)", 0, 100, 8),
        _num("rate", "Changes per Second", 0, 60, 15),
        _num("seed", "Seed", 0, 9999, 2, 1, 0)]}
_INFO["video_glitch"] = ("Trigger repeatable bursts of horizontal tearing and channel offsets.", ("rgb split", "digital", "tear"))

for _k, _d in EFFECT_DEFS.items():
    _d.setdefault("version", 1)
    _d["desc"], _d["keywords"] = _INFO.get(_k, ("", ()))

# effect types renamed in a later version: old type -> current type (projects and presets keep the old one
# until they are saved; every lookup goes through canonical_type)
EFFECT_ALIASES: dict[str, str] = {}


def canonical_type(kind: str) -> str:
    return EFFECT_ALIASES.get(kind, kind)


def migrate(effects_list: list) -> None:
    """Rename aliased effect types in place (a project or preset from an older version). Types this version
    does not know stay as they are: they are kept and saved, but not drawn."""
    for e in effects_list:
        if isinstance(e, dict) and e.get("type") in EFFECT_ALIASES:
            e["type"] = EFFECT_ALIASES[e["type"]]


EFFECT_CATEGORIES = ("Adjust", "Blur & Sharpen", "Channel", "Color Correction", "Distort", "Image Control", "Keying",
                     "Noise & Grain", "Perspective", "Stylize", "Transform")


def new_effect(kind: str, fid: str) -> dict:
    d = EFFECT_DEFS[kind]
    return {"id": fid, "type": kind, "on": True, "params": {p["key"]: p["default"] for p in d["params"]}}


def param_spec(kind: str, key: str) -> dict | None:
    return next((p for p in EFFECT_DEFS.get(kind, {}).get("params", []) if p["key"] == key), None)


def fx_attr(e: dict, key: str) -> str:
    return f"fx:{e['id']}:{key}"


def resolved_params(clip, e: dict, tk: float) -> dict:
    """Effect parameters at time tk (keyframed numbers evaluated)."""
    out = {}
    for p in EFFECT_DEFS[e["type"]]["params"]:
        if p["kind"] == "num":
            out[p["key"]] = float(clip.value(fx_attr(e, p["key"]), tk))
        else:
            out[p["key"]] = e["params"].get(p["key"], p["default"])
    return out


def active(clip) -> list:
    return [e for e in clip.effects if e.get("on", True) and e.get("type") in EFFECT_DEFS]


def blur_pad(clip, tk: float, k: float) -> int:
    """Transparent margin a text / shape layer needs so a blur can spread past its tight bounds."""
    pad = 0
    for e in active(clip):
        if e["type"] == "gaussian_blur":
            pad += int(math.ceil(3 * resolved_params(clip, e, tk)["blurriness"] * k / 2))
        elif e["type"] == "channel_blur":
            pad += int(math.ceil(1.5 * resolved_params(clip, e, tk)["alpha"] * k))
        elif e["type"] == "drop_shadow":
            p = resolved_params(clip, e, tk)
            pad += int(math.ceil((p["distance"] + 1.5 * p["softness"]) * k))
        elif e["type"] == "glow":
            pad += math.ceil(3 * resolved_params(clip, e, tk)["radius"] * k)
        elif e["type"] == "directional_blur":
            pad += int(math.ceil(resolved_params(clip, e, tk)["length"] * k / 2)) + 1
    return min(pad, 2000)


# ---------------------------------------------------------------------- processing
def _blur(a: np.ndarray, sx: float, sy: float, border) -> np.ndarray:
    if sx < 0.3 and sy < 0.3:
        return a
    h, w = a.shape[:2]
    # big blurs: work on a smaller copy (same look, much faster); each axis shrinks only by its own blur
    fx_, fy_ = max(1.0, sx / 6.0), max(1.0, sy / 6.0)
    if fx_ > 1.0 or fy_ > 1.0:
        sw, sh = max(1, int(round(w / fx_))), max(1, int(round(h / fy_)))
        kx, ky = w / sw, h / sh
        small = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), sigmaX=max(1e-3, sx / kx), sigmaY=max(1e-3, sy / ky), borderType=border)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(a, (0, 0), sigmaX=max(1e-3, sx), sigmaY=max(1e-3, sy), borderType=border)


def gaussian_blur(a, p, k):
    s = p["blurriness"] * k / 2
    sx = s if p["dimensions"] in ("both", "h") else 0.0
    sy = s if p["dimensions"] in ("both", "v") else 0.0
    if sx < 0.3 and sy < 0.3:
        return a
    border = cv2.BORDER_REPLICATE if p["repeat_edges"] else cv2.BORDER_CONSTANT
    # one-dimensional blur: a tiny sigma on the other axis keeps it effectively untouched
    return _blur(a, sx if sx >= 0.3 else 0.01, sy if sy >= 0.3 else 0.01, border)


def sharpen(a, p, k):
    amt = p["amount"] / 100.0
    if amt <= 1e-4:
        return a
    soft = cv2.GaussianBlur(a, (0, 0), 1.0 * max(0.5, k))
    out = a.astype(np.int16) + (amt * (a.astype(np.int16) - soft.astype(np.int16))).astype(np.int16)
    out = np.clip(out, 0, 255).astype(np.uint8)
    out[..., :3] = np.minimum(out[..., :3], a[..., 3:4])        # stay premultiplied
    out[..., 3] = a[..., 3]
    return out


def crop(a, p, k):
    h, w = a.shape[:2]
    x0, x1 = p["left"] / 100 * w, w - p["right"] / 100 * w
    y0, y1 = p["top"] / 100 * h, h - p["bottom"] / 100 * h
    if x0 <= 0 and y0 <= 0 and x1 >= w and y1 >= h:
        return a
    xs = np.arange(w, dtype=np.float32) + 0.5
    ys = np.arange(h, dtype=np.float32) + 0.5
    fe = max(1e-3, p["feather"] * k)
    if p["feather"] > 0:
        mx = np.clip(np.minimum(xs - x0, x1 - xs) / fe, 0, 1)
        my = np.clip(np.minimum(ys - y0, y1 - ys) / fe, 0, 1)
    else:
        mx = np.clip(np.minimum(xs - x0, x1 - xs) + 0.5, 0, 1)
        my = np.clip(np.minimum(ys - y0, y1 - ys) + 0.5, 0, 1)
    m = (my[:, None] * mx[None, :])[..., None]
    return (a.astype(np.float32) * m + 0.5).astype(np.uint8)


def mirror(a, p, k):
    h, w = a.shape[:2]
    cx, cy = p["center_x"] / 100 * w, p["center_y"] / 100 * h
    ang = math.radians(p["angle"])
    nx, ny = math.cos(ang), math.sin(ang)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    d = (xs - cx) * nx + (ys - cy) * ny
    d = np.maximum(d, 0)                          # only the far side is replaced by its reflection
    mapx = xs - 2 * d * nx
    mapy = ys - 2 * d * ny
    return cv2.remap(a, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def lens_distortion(a, p, k):
    curv = p["curvature"] / 100.0
    dx, dy = p["h_decenter"] / 100.0, p["v_decenter"] / 100.0
    if abs(curv) < 1e-4:
        return a
    h, w = a.shape[:2]
    cx, cy = w / 2 * (1 + dx), h / 2 * (1 + dy)
    half = math.hypot(w / 2, h / 2)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    ux, uy = (xs - cx) / half, (ys - cy) / half
    r2 = ux * ux + uy * uy
    kk = curv * 0.6                               # > 0: bulge (barrel) • < 0: pinch / fisheye fix
    f = (1 + kk * r2) / (1 + kk)
    mapx = cx + ux * f * half
    mapy = cy + uy * f * half
    return cv2.remap(a, mapx.astype(np.float32), mapy.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def _luma(a):
    return (a[..., 0].astype(np.float32) * 0.0722 + a[..., 1].astype(np.float32) * 0.7152
            + a[..., 2].astype(np.float32) * 0.2126)


def black_white(a, p, k):
    y = np.clip(_luma(a) + 0.5, 0, 255).astype(np.uint8)
    out = a.copy()
    out[..., 0] = out[..., 1] = out[..., 2] = y
    return out


def _bgr(hexcol: str):
    s = (hexcol or "#000000").lstrip("#")
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        r = g = b = 0
    return np.array([b, g, r], np.float32)


def tint(a, p, k):
    amt = p["amount"] / 100.0
    if amt <= 1e-4:
        return a
    alpha = a[..., 3:4].astype(np.float32) / 255.0
    y = (_luma(a) / 255.0)[..., None]                          # premultiplied luma (0..alpha)
    lo, hi = _bgr(p["map_black"]), _bgr(p["map_white"])
    mapped = lo * alpha + (hi - lo) * y                         # still premultiplied
    src = a[..., :3].astype(np.float32)
    out = a.copy()
    out[..., :3] = np.clip(src + (mapped - src) * amt + 0.5, 0, 255).astype(np.uint8)
    return out


def transform_matrix(p, w: int, h: int) -> np.ndarray:
    """2×3 affine of the Transform effect: anchor -> scale -> skew -> rotation -> position (layer px)."""
    sy = p["scale_h"] / 100
    sx = sy if p["uniform"] else p["scale_w"] / 100
    ax_ = math.radians(p["skew_axis"])
    ca, sa = math.cos(ax_), math.sin(ax_)
    rot_axis = np.array([[ca, -sa], [sa, ca]])
    shear = np.array([[1, math.tan(math.radians(max(-89.0, min(89.0, -p["skew"]))))], [0, 1]])
    r = math.radians(p["rotation"])
    rot = np.array([[math.cos(r), -math.sin(r)], [math.sin(r), math.cos(r)]])
    m = rot @ (rot_axis @ shear @ rot_axis.T) @ np.diag([sx, sy])
    anchor = np.array([p["anchor_x"] / 100 * w, p["anchor_y"] / 100 * h])
    pos = np.array([p["pos_x"] / 100 * w, p["pos_y"] / 100 * h])
    return np.hstack([m, (pos - m @ anchor)[:, None]]).astype(np.float32)


def transform(a, p, k):
    h, w = a.shape[:2]
    m = transform_matrix(p, w, h)
    op = max(0.0, min(1.0, p["opacity"] / 100))
    ident = np.allclose(m, np.float32([[1, 0, 0], [0, 1, 0]]), atol=1e-6)
    out = a if ident else cv2.warpAffine(a, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                         borderValue=0)
    if op < 0.999:
        out = (out.astype(np.float32) * op + 0.5).astype(np.uint8)
    return out


def _unpremul(a):
    """(straight BGR float 0..255, alpha float 0..1 with a trailing axis)"""
    al = a[..., 3:4].astype(np.float32) / 255.0
    rgb = a[..., :3].astype(np.float32) / np.maximum(al, 1e-6)
    return np.clip(rgb, 0, 255), al


def _premul(rgb, al):
    out = np.empty(rgb.shape[:2] + (4,), np.uint8)
    out[..., :3] = np.clip(rgb * al + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(al[..., 0] * 255 + 0.5, 0, 255).astype(np.uint8)
    return out


def _cbcr(bgr):
    """Chroma (Cb, Cr) of straight BGR 0..255 arrays (BT.709), centred on 0, range about ±128."""
    b, g, r = bgr[..., 0], bgr[..., 1], bgr[..., 2]
    y = 0.0722 * b + 0.7152 * g + 0.2126 * r
    return (b - y) / 1.8556, (r - y) / 1.5748, y


def ultra_key(a, p, k):
    rgb, al = _unpremul(a)
    kc = _bgr(p["key_color"])
    cb, cr, y = _cbcr(rgb)
    kcb, kcr, ky = _cbcr(kc[None, None, :])
    kcb, kcr = float(kcb[0, 0]), float(kcr[0, 0])
    kn = math.hypot(kcb, kcr)
    if kn < 1e-3:                                  # a grey key colour: nothing to key on
        return a
    ux, uy = kcb / kn, kcr / kn
    along = cb * ux + cr * uy                      # chroma in the key direction
    across = np.abs(-cb * uy + cr * ux)
    # how far a pixel is from the key colour: 0 = exactly the key, 1 = clearly not
    dist = np.hypot(np.maximum(kn - along, 0), across) / kn
    t0 = p["tolerance"] / 100 * 0.9
    t1 = t0 + max(0.01, p["softness"] / 100 * 0.9)
    matte = np.clip((dist - t0) / (t1 - t0), 0, 1)
    matte = matte * matte * (3 - 2 * matte)
    ped = p["pedestal"] / 100                      # pedestal: clean up low-level noise in the matte
    if ped > 0:
        matte = np.clip((matte - ped * 0.5) / max(1e-3, 1 - ped * 0.5), 0, 1)
    if p["choke"] > 0:
        r = max(1, int(round(p["choke"] / 100 * 10 * max(0.25, k))))
        matte = cv2.erode(matte, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    if p["soften"] > 0:
        matte = cv2.GaussianBlur(matte, (0, 0), max(0.3, p["soften"] / 100 * 10 * k))
    sp = p["spill"] / 100
    if sp > 0:                                     # pull the key colour's chroma out of what stays
        rem = np.maximum(along, 0) * sp * (1 - np.clip(dist - 1, 0, 1))
        cb2, cr2 = cb - rem * ux, cr - rem * uy
        r_ = y + 1.5748 * cr2
        b_ = y + 1.8556 * cb2
        g_ = (y - 0.0722 * b_ - 0.2126 * r_) / 0.7152
        rgb = np.stack([b_, g_, r_], axis=-1)
    if p["output"] == "alpha":
        m = (matte[..., None] * al)
        return _premul(np.repeat(m * 255, 3, axis=-1), np.ones_like(al))
    if p["output"] == "color":
        return _premul(rgb, al)
    return _premul(rgb, al * matte[..., None])


def brightness_contrast(a, p, k):
    b, c = p["brightness"], p["contrast"]
    if abs(b) < 1e-4 and abs(c) < 1e-4:
        return a
    rgb, al = _unpremul(a)
    f = (100 + c) / 100 if c <= 0 else 100 / max(1e-3, 100 - c * 0.99)
    rgb = (rgb - 127.5) * f + 127.5 + b * 1.275
    return _premul(rgb, al)


def invert(a, p, k):
    if cv2.extractChannel(a, 3).min() == 255:
        channel = np.arange(256, dtype=np.float32)
        blend = p["blend"] / 100
        return _tone(a, (255.0-channel)*(1-blend) + channel*blend)
    rgb, al = _unpremul(a)
    inv = 255.0 - rgb
    bl = p["blend"] / 100
    return _premul(inv * (1 - bl) + rgb * bl, al)


def mosaic(a, p, k):
    h, w = a.shape[:2]
    bx = max(1, min(w, int(round(p["h_blocks"]))))
    by = max(1, min(h, int(round(p["v_blocks"]))))
    small = cv2.resize(a, (bx, by), interpolation=cv2.INTER_NEAREST if p["sharp"] else cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def posterize(a, p, k):
    n = max(2, int(round(p["levels"])))
    rgb, al = _unpremul(a)
    q = np.round(rgb / 255.0 * (n - 1)) / (n - 1) * 255.0
    return _premul(q, al)


def find_edges(a, p, k):
    rgb, al = _unpremul(a)
    gx = cv2.Sobel(rgb, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(rgb, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.clip(np.sqrt(gx * gx + gy * gy) * 0.5, 0, 255)
    edges = mag if p["invert"] else 255.0 - mag     # Premiere: dark lines on white
    bl = p["blend"] / 100
    return _premul(edges * (1 - bl) + rgb * bl, al)


def noise(a, p, k, tk: float = 0.0):
    amt = p["amount"] / 100
    if amt <= 1e-4:
        return a
    h, w = a.shape[:2]
    rng = np.random.default_rng(int(tk * 1000) & 0xFFFFFFFF)       # same frame -> same grain
    shape = (h, w, 3) if p["color_noise"] else (h, w, 1)
    n = rng.standard_normal(shape, dtype=np.float32) * (amt * 60)
    rgb, al = _unpremul(a)
    return _premul(rgb + n, al)


def drop_shadow(a, p, k):
    op = p["opacity"] / 100
    al = a[..., 3].astype(np.float32) / 255.0
    ang = math.radians(p["direction"] - 90)        # 0° = up, 90° = right, 135° = down-right (Premiere)
    dx, dy = math.cos(ang) * p["distance"] * k, math.sin(ang) * p["distance"] * k
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    sh = cv2.warpAffine(al, m, (a.shape[1], a.shape[0]), flags=cv2.INTER_LINEAR, borderValue=0)
    if p["softness"] > 0:
        sh = cv2.GaussianBlur(sh, (0, 0), max(0.3, p["softness"] * k / 2))
    sh = sh * op
    col = _bgr(p["color"])
    shadow = np.empty_like(a)
    shadow[..., :3] = np.clip(col * sh[..., None] + 0.5, 0, 255).astype(np.uint8)
    shadow[..., 3] = np.clip(sh * 255 + 0.5, 0, 255).astype(np.uint8)
    if p["shadow_only"]:
        return shadow
    # layer over its shadow (premultiplied "over")
    fa = al[..., None]
    out = a.astype(np.float32) + shadow.astype(np.float32) * (1 - fa)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def _opaque(a) -> bool:
    """Every pixel fully opaque (most video layers): premultiplied = straight, so 8-bit fast paths apply."""
    return bool(cv2.extractChannel(a, 3).min() == 255)


def _with_alpha(a, matte_u8):
    """Opaque layer times an 8-bit matte, premultiplied."""
    m = cv2.merge([matte_u8] * 4)
    return cv2.multiply(a, m, scale=1 / 255.0)


def horizontal_flip(a, p, k):
    return a[:, ::-1]


def vertical_flip(a, p, k):
    return a[::-1]


def corner_pin(a, p, k):
    h, w = a.shape[:2]
    src = np.float32([[0, 0], [w, 0], [0, h], [w, h]])
    dst = np.float32([[p[c + "_x"] / 100 * w, p[c + "_y"] / 100 * h] for c in ("ul", "ur", "ll", "lr")])
    if np.allclose(src, dst, atol=1e-3):
        return a
    if abs(cv2.contourArea(dst[[0, 1, 3, 2]])) < 1.0:          # corners collapsed: nothing to show
        return np.zeros_like(a)
    m = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(a, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                               borderValue=0)


def _line_kernel(length: float, ang: float) -> np.ndarray:
    """Normalised line of `length` px at angle `ang` (radians, 0 = horizontal) for a motion blur."""
    n = int(math.ceil(length)) | 1
    ker = np.zeros((n, n), np.float32)
    c = (n - 1) / 2
    dx, dy = math.cos(ang) * (length - 1) / 2, math.sin(ang) * (length - 1) / 2
    cv2.line(ker, (int(round(c * 16 - dx * 16)), int(round(c * 16 - dy * 16))),
             (int(round(c * 16 + dx * 16)), int(round(c * 16 + dy * 16))), 1.0, 1, cv2.LINE_AA, shift=4)
    s = ker.sum()
    if s <= 0:
        ker[int(c), int(c)] = 1.0
        s = 1.0
    return ker / s


def directional_blur(a, p, k):
    """Premiere's Direction: 0° = vertical streaks, 90° = horizontal."""
    length = p["length"] * k
    if length < 1.0:
        return a
    ang = math.radians(p["direction"] - 90)
    border = {"repeat": cv2.BORDER_REPLICATE, "mirror": cv2.BORDER_REFLECT_101}.get(
        p.get("edge"), cv2.BORDER_CONSTANT)
    if border != cv2.BORDER_CONSTANT and p["direction"] % 90 == 0:
        n = int(round(length)) | 1
        return cv2.blur(a, (n, 1) if p["direction"] % 180 else (1, n), borderType=border)
    h, w = a.shape[:2]
    f = max(1.0, length / 24.0)                      # long blurs: work on a smaller copy
    if f > 1.0:
        sw, sh = max(1, int(round(w / f))), max(1, int(round(h / f)))
        small = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
        small = cv2.filter2D(small, -1, _line_kernel(length / f, ang), borderType=border)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.filter2D(a, -1, _line_kernel(length, ang), borderType=border)


def radial_blur(a, p, k):
    """Average of copies rotated (Spin: up to ±Amount/2 degrees) or scaled about the center (Zoom: the
    image streaks outward by up to Amount % of the distance to the center)."""
    amt = p["amount"]
    if amt < 0.05:
        return a
    full_h, full_w = a.shape[:2]
    half = p["quality"] != "high" and amt >= 15 and min(full_w, full_h) >= 64
    if half:                                       # Low quality, strong blur: work at half size
        a = cv2.resize(a, (full_w // 2, full_h // 2), interpolation=cv2.INTER_AREA)
    h, w = a.shape[:2]
    cx, cy = p["center_x"] / 100 * w, p["center_y"] / 100 * h
    n = int(min(48 if p["quality"] == "high" else 24, max(6, amt * (0.8 if p["quality"] == "high" else 0.4))))
    acc = np.zeros(a.shape, np.float32)
    for i in range(n):
        f = i / (n - 1) - 0.5 if p["method"] == "spin" else i / (n - 1)
        if p["method"] == "spin":
            m = cv2.getRotationMatrix2D((cx, cy), f * amt, 1.0)
        else:
            m = cv2.getRotationMatrix2D((cx, cy), 0.0, 1.0 + f * amt / 100 * 0.5)
        acc += cv2.warpAffine(a, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                              borderValue=0)
    out = np.clip(acc / n + 0.5, 0, 255).astype(np.uint8)
    if half:
        out = cv2.resize(out, (full_w, full_h), interpolation=cv2.INTER_LINEAR)
    return out


def unsharp_mask(a, p, k):
    amt = p["amount"] / 100
    if amt <= 1e-4:
        return a
    if _opaque(a) and p["threshold"] <= 0:
        bgr = a[..., :3].astype(np.float32)
        soft = cv2.GaussianBlur(bgr, (0, 0), max(0.1, p["radius"] * k))
        out = a.copy()
        out[..., :3] = np.clip(cv2.addWeighted(bgr, 1 + amt, soft, -amt, 0.5), 0, 255).astype(np.uint8)
        return out
    rgb, al = _unpremul(a)
    soft = cv2.GaussianBlur(rgb, (0, 0), max(0.1, p["radius"] * k))
    diff = rgb - soft
    if p["threshold"] > 0:                          # flat areas (small luma difference) stay as they are
        dl = np.abs(0.0722 * diff[..., 0] + 0.7152 * diff[..., 1] + 0.2126 * diff[..., 2])
        diff = diff * (dl >= p["threshold"])[..., None]
    return _premul(rgb + amt * diff, al)


def levels(a, p, k):
    out = _levels(a, p, k)
    for i, channel in enumerate(("blue", "green", "red")):
        params = {key: p.get(channel+"_"+key, default) for key,default in
                  zip(("in_black","in_white","gamma","out_black","out_white"), (0.,255.,1.,0.,255.))}
        adjusted = _levels(out, params, k)
        if adjusted is not out:
            if out is a:
                out = a.copy()
            out[...,i] = adjusted[...,i]
    return out


def _levels(a, p, k):
    ib, iw, g, ob, ow = p["in_black"], p["in_white"], max(0.01, p["gamma"]), p["out_black"], p["out_white"]
    if ib <= 0 and iw >= 255 and abs(g - 1) < 1e-4 and ob <= 0 and ow >= 255:
        return a
    x = np.arange(256, dtype=np.float32)
    t = np.clip((x - ib) / max(1e-3, iw - ib), 0, 1) ** (1.0 / g)
    lut = np.clip(ob + t * (ow - ob) + 0.5, 0, 255).astype(np.uint8)
    if _opaque(a):
        out = a.copy()
        out[..., :3] = cv2.LUT(np.ascontiguousarray(a[..., :3]), lut)
        return out
    rgb, al = _unpremul(a)
    out = cv2.LUT(np.clip(rgb + 0.5, 0, 255).astype(np.uint8), lut).astype(np.float32)
    return _premul(out, al)


def _matte_edges(matte: np.ndarray, thin: float, feather: float, k: float) -> np.ndarray:
    n = int(round(thin * max(0.25, k)))
    if n:
        el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(n) + 1, 2 * abs(n) + 1))
        matte = cv2.erode(matte, el) if n > 0 else cv2.dilate(matte, el)
    if feather > 0:
        matte = cv2.GaussianBlur(matte, (0, 0), max(0.3, feather * k))
    return matte


def color_key(a, p, k):
    kc = _bgr(p["key_color"])
    if _opaque(a) and p["edge_thin"] == 0 and p["edge_feather"] <= 0:
        diff = cv2.absdiff(np.ascontiguousarray(a[..., :3]), np.uint8(np.clip(np.round(kc), 0, 255)).reshape(1, 1, 3)
                           .repeat(a.shape[0], 0).repeat(a.shape[1], 1))
        dist = np.maximum(np.maximum(diff[..., 0], diff[..., 1]), diff[..., 2])
        keep = (dist > p["tolerance"])
        return a * keep[..., None].astype(np.uint8)
    rgb, al = _unpremul(a)
    dist = np.abs(rgb - kc[None, None, :]).max(axis=-1)          # largest channel difference
    matte = (dist > p["tolerance"]).astype(np.float32)
    matte = _matte_edges(matte, p["edge_thin"], p["edge_feather"], k)
    return _premul(rgb, al * matte[..., None])


def luma_key(a, p, k):
    th, soft = p["threshold"] / 100, p["cutoff"] / 100
    if th <= 0 and soft <= 0:
        return a
    if _opaque(a):
        y = cv2.transform(a[..., :3].astype(np.float32), np.float32([[0.0722, 0.7152, 0.2126]])) / 255.0
        if p["key_out"] == "bright":
            y = 1.0 - y
        m = np.clip((y - th) / soft, 0, 1) if soft > 1e-4 else (y > th).astype(np.float32)
        return _with_alpha(a, np.clip(m * 255 + 0.5, 0, 255).astype(np.uint8))
    rgb, al = _unpremul(a)
    y = (0.0722 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.2126 * rgb[..., 2]) / 255.0
    if p["key_out"] == "bright":
        y = 1.0 - y
    matte = np.clip((y - th) / soft, 0, 1) if soft > 1e-4 else (y > th).astype(np.float32)
    return _premul(rgb, al * matte[..., None])


def warp_stabilize(a, clip, e: dict, tk: float):
    """Needs the analysis (e["analysis"], see stabilize.py); without it the layer is unchanged."""
    data = e.get("analysis")
    if not data or not data.get("traj"):
        return a
    from .stabilize import frame_matrix
    p = resolved_params(clip, e, tk)
    src_t = clip.src_time(tk)
    h, w = a.shape[:2]
    m = frame_matrix(data, p["smoothness"], src_t, w, h, p["framing"] == "crop")
    return cv2.warpAffine(a, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def curve_lut(a, p, k):
    from .color import apply_lumetri, is_identity
    if is_identity(p):
        return a
    rgb, alpha = _unpremul(a)
    result = apply_lumetri((rgb + .5).astype(np.uint8), p)
    return _premul(result, alpha)


def channel_blur(a, p, k):
    border = cv2.BORDER_REPLICATE if p["repeat_edges"] else cv2.BORDER_CONSTANT
    out = a.copy()
    for i, ch in enumerate(("blue", "green", "red", "alpha")):
        radius = p[ch] * k / 2
        if radius >= .3:
            out[..., i] = _blur(a[..., i], radius, radius, border)
    np.minimum(out[..., :3], out[..., 3:4], out=out[..., :3])
    return out


def alpha_adjust(a, p, k):
    amount = np.clip(p["opacity"]/100., 0., 1.)
    if not p["invert"]:
        return a if amount == 1 else cv2.convertScaleAbs(a, alpha=float(amount))
    rgb, alpha = _unpremul(a)
    return _premul(rgb, (1.-alpha)*amount)


def asc_cdl(a, p, k):
    # Per-channel code-value lookups before saturation, keeping straight
    # colours in float until the final premultiplication.
    values = np.arange(256, dtype=np.float32)/255.
    curves = []
    for ch in ("blue", "green", "red"):
        v = values*p["slope_"+ch]+p["offset_"+ch]
        curves.append(np.clip(v, 0., 1.)**p["power_"+ch])
    table = np.stack(curves, axis=1).reshape(256, 1, 3)
    if p["saturation"] == 1. and cv2.minMaxLoc(cv2.extractChannel(a, 3))[0] == 255:
        # Opaque footage needs neither unpremultiplication nor a float frame.
        lut = np.empty((256, 1, 4), np.uint8)
        lut[:, :, :3] = (table * 255. + .5).astype(np.uint8)
        lut[:, :, 3] = 255
        return cv2.LUT(a, lut)
    rgb, alpha = _unpremul(a)
    graded = cv2.LUT((rgb+.5).astype(np.uint8), table)
    if p["saturation"] != 1.:
        y = (.0722*graded[..., 0]+.7152*graded[..., 1]+.2126*graded[..., 2])[..., None]
        graded = y+(graded-y)*p["saturation"]
    return _premul(np.clip(graded, 0., 1.)*255., alpha)


def fast_box_blur(a, p, k):
    size = 2*round(min(200, max(0, p["radius"]))*k)+1
    if size > 1:
        for _ in range(min(4, max(1, round(p["passes"])))):
            a = cv2.blur(a, (size, size), borderType=cv2.BORDER_REPLICATE)
    return a


def focus_blur(a, p, k):
    h, w = a.shape[:2]
    dist = np.abs((np.arange(h, dtype=np.float32)+.5)*(100/h)-p["center"])
    ramp = np.clip((dist-p["band"]*.5)/max(.001, p["falloff"]), 0., 1.)
    weights = np.broadcast_to(ramp[:, None], (h, w)).copy()
    blurred = fast_box_blur(a, {"radius": p["radius"], "passes": 2}, k)
    return cv2.blendLinear(a, blurred, 1-weights, weights)


def replicate(a, p, k):
    h, w = a.shape[:2]
    n = min(16, w, h, max(1, round(p["count"])))
    if n == 1:
        return a
    tile = cv2.resize(a, (w//n, h//n), interpolation=cv2.INTER_AREA)
    tiled = cv2.repeat(tile, n, n)
    return tiled if tiled.shape == a.shape else cv2.resize(tiled, (w, h))


def threshold(a, p, k):
    lum = cv2.cvtColor(a, cv2.COLOR_BGRA2GRAY)
    alpha = cv2.extractChannel(a, 3)
    mono = np.where(lum >= alpha*(p["level"]/255.), alpha, 0).astype(np.uint8)
    return cv2.merge((mono, mono, mono, alpha))


@lru_cache(maxsize=8)
def _alpha_tone(key):
    # Index = alpha * 256 + premultiplied channel. Keep the two float32
    # roundings of _unpremul -> LUT -> _premul, including alpha zero.
    table = np.frombuffer(key, np.uint8)
    alpha = (np.arange(256, dtype=np.float32) / 255.)[:, None]
    channel = np.arange(256, dtype=np.float32)[None, :] / np.maximum(alpha, 1e-6)
    straight = (np.clip(channel, 0, 255) + .5).astype(np.uint8)
    return (table[straight] * alpha + .5).astype(np.uint8).ravel()


def _tone(a, values):
    table = np.clip(values+.5, 0, 255).astype(np.uint8)
    alpha = cv2.extractChannel(a, 3)
    if alpha.min() == 255:
        result = cv2.LUT(a, table)
        if table[255] != 255:
            cv2.insertChannel(alpha, result, 3)
        return result
    # A constant-border blur of a video usually leaves only a thin
    # translucent rim. Check every interior byte before using the opaque LUT.
    h, w = alpha.shape
    edge = 24
    if min(h, w) >= 180 and alpha[edge:-edge, edge:-edge].min() == 255:
        result = cv2.LUT(a, table)
        if table[255] != 255:
            cv2.insertChannel(alpha, result, 3)
        for region in (np.s_[:edge], np.s_[-edge:], np.s_[edge:-edge, :edge], np.s_[edge:-edge, -edge:]):
            result[region] = _translucent_tone(a[region], alpha[region], table)
        return result
    return _translucent_tone(a, alpha, table)


def _translucent_tone(a, alpha, table):
    lookup = _alpha_tone(table.tobytes())
    colors = []
    for i in range(3):
        ids = cv2.addWeighted(alpha, 256., cv2.extractChannel(a, i), 1., 0., dtype=cv2.CV_16U)
        if _LUT16:
            colors.append(cv2.LUT(ids, lookup))
        else:
            colors.append(lookup[ids])
    return cv2.merge((*colors, alpha))


try:
    cv2.LUT(np.zeros((1, 1), np.uint16), np.zeros(65536, np.uint8))
    _LUT16 = True
except cv2.error:  # older supported OpenCV builds have only 8-bit LUT
    _LUT16 = False


def solarize(a, p, k):
    x = np.arange(256, dtype=np.float32)
    return _tone(a, np.where(x > p["level"], 255-x, x))


def exposure(a, p, k):
    x = np.arange(256, dtype=np.float32)/255
    light = x**2.2 * 2**min(8., max(-8., p["stops"])) + p["offset"]
    return _tone(a, 255*np.clip(light, 0, 1)**(1/2.2))


def gamma(a, p, k):
    x = np.arange(256, dtype=np.float32)/255
    return _tone(a, 255*x**(1/max(.1, p["gamma"])))


def rgb_split(a, p, k):
    h, w = a.shape[:2]
    dx, dy = p["x"]*k, p["y"]*k
    channels = list(cv2.split(a))
    for i, direction in ((0, -1), (2, 1)):
        matrix = np.array([[1., 0., dx*direction], [0., 1., dy*direction]], np.float32)
        shifted = cv2.warpAffine(channels[i], matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)
        channels[i] = cv2.min(shifted, channels[3])
    return cv2.merge(channels)


def channel_mixer(a, p, k):
    matrix = np.eye(4, dtype=np.float32)
    matrix[:3, :3] = [[p[o+i]/100 for i in "bgr"] for o in "bgr"]
    mixed = cv2.transform(a, matrix)
    if not _opaque(a):
        np.minimum(mixed[..., :3], a[..., 3:], out=mixed[..., :3])
    return mixed


def edge_feather(a, p, k):
    width = p["width"]*k
    if width <= 0:
        return a
    h, w = a.shape[:2]
    x, y = np.arange(w, dtype=np.float32)+.5, np.arange(h, dtype=np.float32)+.5
    dist = np.minimum(np.minimum(x, w-x), np.minimum(y, h-y)[:, None])
    return _with_alpha(a, np.minimum(255., dist*(255/width)+.5).astype(np.uint8))


def linear_wipe(a, p, k):
    t = p["completion"]/100
    if t <= 0 or t >= 1:
        return a if t <= 0 else np.zeros_like(a)
    h, w = a.shape[:2]
    angle = math.radians(p["angle"])
    dx, dy = math.sin(angle), -math.cos(angle)
    soft = max(1., p["feather"]*k)
    x = (np.arange(w, dtype=np.float32)+.5-w/2)*dx
    y = (np.arange(h, dtype=np.float32)+.5-h/2)*dy
    edge = (t-.5)*(w*abs(dx)+h*abs(dy)+soft)
    mask = np.clip((x+y[:, None]-edge)*(255/soft)+128, 0, 255).astype(np.uint8)
    return _with_alpha(a, mask)


def camera_shake(a, p, k, tk=0.):
    h, w = a.shape[:2]
    amount = p["amount"] / 100
    if not amount and p["scale"] == 100:
        return a
    # Band-limited motion sampled directly at timeline time, with no seek history.
    rng = np.random.default_rng(int(p["seed"]))
    def wave():
        return sum(weight*math.sin(phase + tk*p["speed"]*math.tau*freq)
                   for weight, phase, freq in zip((.56, .29, .15), rng.uniform(0, math.tau, 3),
                                                  rng.uniform(.28, 1.55, 3))) * amount
    scale = p["scale"]*.01 * max(.1, 1 + wave()*p["zoom"]*.01)
    mat = cv2.getRotationMatrix2D(((w-1)*.5, (h-1)*.5), wave()*p["roll"], scale)
    mat[0, 2] += wave()*w*p["x"]*.01
    mat[1, 2] += wave()*h*p["y"]*.01
    edge = {"mirror": cv2.BORDER_REFLECT_101, "repeat": cv2.BORDER_REPLICATE,
            "wrap": cv2.BORDER_WRAP, "transparent": cv2.BORDER_CONSTANT}
    return cv2.warpAffine(a, mat, (w,h), borderMode=edge[p["edge"]])

def glow(a, p, k):
    if not p["intensity"] or p["threshold"] >= 100:
        return a
    # A soft luminance key on premultiplied pixels limits energy from faint edges.
    threshold = p["threshold"] * 2.55
    ramp = np.clip((np.arange(256)-threshold)*255/(255-threshold), 0, 255).astype(np.uint8)
    key = cv2.LUT(cv2.cvtColor(a, cv2.COLOR_BGRA2GRAY), ramp)
    r = p["radius"]*k
    light = cv2.convertScaleAbs(_blur(key, r, r, cv2.BORDER_CONSTANT), alpha=p["intensity"]*.01)
    # Apply the same monotone function to alpha so colour never exceeds coverage.
    halo = cv2.merge([light]*4)
    if p["blend"] == "add":
        return cv2.add(a, halo)
    return cv2.add(a, cv2.multiply(cv2.bitwise_not(a), halo, scale=1/255))

def video_glitch(a, p, k, tk=0.):
    cycles = max(0.,tk) / max(.05,p["interval"]) + 1e-8
    index = math.floor(cycles)
    phase = cycles-index
    strength = p["amount"]*.01
    if not strength or phase >= p["duration"]*.01:
        return a
    step = int(phase*p["interval"]*p["rate"])
    rng = np.random.default_rng([int(p["seed"]), index, step])
    h, w = a.shape[:2]
    result = a.copy()
    for _ in range(round(p["bands"])):
        top = int(h*rng.random())
        bottom = min(h, top + max(1,round(h*rng.uniform(.008,.09))))
        offset = rng.uniform(-1.,1.)*strength
        band = np.roll(a[top:bottom], round(w*offset*p["shift"]*.01), axis=1)
        if p["split"]:
            band = rgb_split(band, {"x": p["split"]*offset, "y": 0}, k)
        result[top:bottom] = band
    return result

PROCESS = {"video_glitch": video_glitch,
           "glow": glow,
           "camera_shake": camera_shake,
           "fast_box_blur": fast_box_blur, "focus_blur": focus_blur, "replicate": replicate,
           "threshold": threshold, "solarize": solarize, "exposure": exposure,
           "gamma": gamma, "rgb_split": rgb_split, "channel_mixer": channel_mixer,
           "edge_feather": edge_feather, "linear_wipe": linear_wipe,
           "channel_blur": channel_blur, "alpha_adjust": alpha_adjust, "asc_cdl": asc_cdl,
           "curve_lut": curve_lut, "gaussian_blur": gaussian_blur, "sharpen": sharpen, "crop": crop, "mirror": mirror,
           "lens_distortion": lens_distortion, "black_white": black_white, "tint": tint,
           "transform": transform, "ultra_key": ultra_key, "warp_stabilizer": lambda a, p, k: a, "brightness_contrast": brightness_contrast, "invert": invert,
           "mosaic": mosaic, "posterize": posterize, "find_edges": find_edges, "noise": noise,
           "drop_shadow": drop_shadow, "horizontal_flip": horizontal_flip, "vertical_flip": vertical_flip,
           "corner_pin": corner_pin, "directional_blur": directional_blur, "radial_blur": radial_blur,
           "unsharp_mask": unsharp_mask, "levels": levels, "color_key": color_key, "luma_key": luma_key}
TIME_AWARE = {"noise", "video_glitch", "camera_shake"}          # processors that also take the clip time (tk)


_BYTE_TONES = frozenset(("exposure", "gamma", "invert", "solarize"))


@lru_cache(maxsize=128)
def _tone_lut(steps):
    """Use the actual processors on all 256 inputs to preserve rounding at each step."""
    ramp = np.repeat(np.arange(256, dtype=np.uint8), 4).reshape(1, 256, 4)
    ramp[:, :, 3] = 255
    for name, params, _ in steps:
        ramp = PROCESS[name](ramp, dict(params), 1.)
    table = ramp[0, :, 0].copy()
    table.flags.writeable = False
    return table


def opaque_lut(steps):
    """Only unmasked, independent byte curves. False denotes a deferred mask."""
    if len(steps) >= 2 and all(name in _BYTE_TONES and mask is None for name, _, mask in steps):
        return _tone_lut(steps)


def apply_stack(arr: np.ndarray, clip, tk: float, k: float, pad: int = 0) -> np.ndarray:
    """Run the clip's enabled effects, top to bottom, on a premultiplied BGRA array. An effect with its own
    mask is only seen inside it (``pad`` = transparent margin around the layer, outside the mask's frame)."""
    a = np.ascontiguousarray(arr)
    stack = active(clip)
    if len(stack) >= 2 and all(e["type"] in _BYTE_TONES and not e.get("mask") for e in stack):
        alpha = cv2.extractChannel(a, 3)
        if alpha.min() == 255:
            steps = tuple((e["type"], tuple(resolved_params(clip, e, tk).items()), None) for e in stack)
            table = _tone_lut(steps)
            result = cv2.LUT(a, table)
            if table[255] != 255:
                cv2.insertChannel(alpha, result, 3)
            return result
        del alpha
    if not a.flags.writeable:
        a = a.copy()
    for e in stack:
        before = a
        if e["type"] == "warp_stabilizer":
            a = np.ascontiguousarray(warp_stabilize(a, clip, e, tk))
        else:
            fn = PROCESS[e["type"]]
            p = resolved_params(clip, e, tk)
            time = tk - clip.start if e["type"] in ("video_glitch", "camera_shake") else tk
            a = np.ascontiguousarray(fn(a, p, k, time) if e["type"] in TIME_AWARE else fn(a, p, k))
        if e.get("mask"):
            a = _masked(before, a, clip.fx_mask_at(e, tk), pad)
    return a


def _masked(before: np.ndarray, after: np.ndarray, m: dict, pad: int) -> np.ndarray:
    """Blend an effect's result into the image through the effect's mask (premultiplied, so linear)."""
    from .render import mask_alpha
    h, w = before.shape[:2]
    if after.shape != before.shape:
        return after
    al = mask_alpha(max(1, w - 2 * pad), max(1, h - 2 * pad), m)
    if pad:
        full = np.full((h, w), int(255 * float(m.get("opacity", 1.0))) if m.get("invert") else 0, np.uint8)
        full[pad:pad + al.shape[0], pad:pad + al.shape[1]] = al
        al = full
    return blend_mask(before, after, al)


def blend_mask(before, after, alpha, *, in_place=False):
    """Round (a * (255-m) + b * m) / 255. No half ties, sum fits uint16."""
    x, y, w, h = cv2.boundingRect(alpha)
    result = before if in_place else before.copy()
    if not w or not h:
        return result
    from . import native_core
    if native_core.blend_mask(result, after, alpha, x, y, w, h):
        return result
    roi = np.s_[y:y+h, x:x+w]
    weight = cv2.merge([alpha[roi]]*4)
    a = cv2.multiply(before[roi], cv2.bitwise_not(weight), dtype=cv2.CV_16U)
    b = cv2.multiply(after[roi], weight, dtype=cv2.CV_16U)
    cv2.add(a, b, dst=a)
    cv2.convertScaleAbs(a, dst=result[roi], alpha=1/255.)
    return result
