"""Frame size presets and frame rates shared by the New Item dialogs (the sequence dialogs: new_sequence.py)."""
from __future__ import annotations

FRAME_PRESETS = [("1080p HD (1920×1080)", 1920, 1080), ("720p HD (1280×720)", 1280, 720),
                 ("4K UHD (3840×2160)", 3840, 2160), ("Vertical 9:16 (1080×1920)", 1080, 1920),
                 ("Square (1080×1080)", 1080, 1080), ("Vertical 4:5 (1080×1350)", 1080, 1350),
                 ("Cinema 2.39:1 (1920×804)", 1920, 804)]
FRAME_RATES = (24, 25, 30, 50, 60)
CUSTOM = "Custom"
