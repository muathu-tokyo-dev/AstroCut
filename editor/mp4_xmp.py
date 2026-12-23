"""Bounded MP4 XMP lookup for Source Monitor labels only."""
import os
import re
from xml.etree import ElementTree as ET

from .timecode import DF, NDF, FrameClock, exact_rate

_XMP = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")
_DM = "{http://ns.adobe.com/xmp/1.0/DynamicMedia/}"
_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_FORMATS = {
    "23976Timecode": (23.976, NDF), "24Timecode": (24, NDF), "25Timecode": (25, NDF),
    "2997DropTimecode": (29.97, DF), "2997NonDropTimecode": (29.97, NDF),
    "30Timecode": (30, NDF), "50Timecode": (50, NDF),
    "5994DropTimecode": (59.94, DF), "5994NonDropTimecode": (59.94, NDF),
    "60Timecode": (60, NDF),
}


def _packets(file):
    # Skip media payloads by offset. Bound the total work across all boxes,
    # including duplicates. Only descend through moov and its udta.
    remaining = 256 * 1024
    boxes = 256
    regions = [(0, file.seek(0, os.SEEK_END), b"moov")]
    while regions:
        pos, end, container = regions.pop()
        while pos < end:
            boxes -= 1
            if boxes < 0 or end - pos < 8:
                raise ValueError
            file.seek(pos)
            size = int.from_bytes(file.read(4), "big")
            kind = file.read(4)
            if size == 1:
                size = int.from_bytes(file.read(8), "big")
            elif size == 0:
                size = end - pos
            pos += size
            if pos > end or pos < file.tell():
                raise ValueError
            if kind == container:
                regions.append((file.tell(), pos, b"udta" if kind == b"moov" else None))
            elif kind == b"uuid" or (kind == b"XMP_" and container is None):
                if kind == b"uuid" and (pos - file.tell() < 16 or file.read(16) != _XMP):
                    continue
                length = pos - file.tell()
                remaining -= length
                if remaining < 0:
                    raise ValueError
                yield file.read(length)


def _labels(packet, fps):
    # Decode before checking declarations so alternate XML encodings cannot
    # bypass the DTD restriction. Never resolve external resources or XInclude.
    text = packet.decode("utf-8-sig")
    if "<!DOCTYPE" in text or "\x00" in text:
        raise ValueError
    root = ET.fromstring(text)
    for start in root.iter(_DM + "startTimecode"):
        node = start.find(_RDF + "Description")
        if node is None:
            node = start

        def field(name):
            key = _DM + name
            values = {v.strip() for v in [node.get(key), *(e.text for e in node.findall(key))] if v}
            if len(values) != 1:
                raise ValueError
            return values.pop()

        rate, mode = _FORMATS[field("timeFormat")]
        label = field("timeValue")
        if exact_rate(rate) != exact_rate(fps) or not re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}[:;][0-9]{2}", label):
            raise ValueError
        if int(label[:2]) >= 24 or (";" in label) != (mode == DF):
            raise ValueError
        FrameClock(rate, mode).parse_label(label)
        yield label


def mp4_start_timecode(path, fps):
    """Ignore missing, malformed, over-budget or conflicting metadata."""
    try:
        with open(path, "rb") as file:
            labels = {label for packet in _packets(file) for label in _labels(packet, fps)}
        return labels.pop() if len(labels) == 1 else ""
    except (OSError, ValueError, KeyError, ET.ParseError):
        return ""
