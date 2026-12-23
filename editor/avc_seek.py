"""Exact CPU seeks for indexed, progressive, constant-rate AVC previews.

Never used by export. Keep the decoder positioned immediately after the
requested frame. Unsupported metadata and timestamps take the OpenCV path.
"""
from __future__ import annotations

import os
from concurrent.futures import CancelledError


def eligible(media, path, *, scrub_proxy=None):
    if not media:
        return False
    proxy = bool(path and path != media.path and path in (getattr(media, "proxy", ""), scrub_proxy))
    if not proxy and (path != media.path or getattr(media, "vcodec", "") != "h264"):
        return False
    fmt = media.video_format
    return (os.getenv("ASTROCUT_AVC_SEEK", "1") != "0"
            and os.path.splitext(path)[1].lower() in (".mp4", ".mov", ".m4v")
            and (proxy or 960 < media.width and media.width*media.height <= 2560*1440)
            and fmt.get("field_order") == "progressive" and not media.native_fps
            and not (fmt.get("rate_mismatch") or fmt.get("vfr")))


def disposable(data):
    # AVC with four-byte lengths. One complete non-IDR slice, nal_ref_idc
    # zero. Never drop a packet carrying extra NALs (e.g. SPS/PPS or SEI).
    return len(data) > 5 and data[4] == 1 and int.from_bytes(data[:4], "big") == len(data)-4


def has_idr(data):
    """Reject open GOP recovery points when seeking without earlier references."""
    offset = 0
    while offset + 4 < len(data):
        size = int.from_bytes(data[offset:offset+4], "big")
        offset += 4
        if not size or offset+size > len(data):
            return False
        if data[offset] & 31 == 5:
            return True
        offset += size
    return False


class AvcSeek:
    """Subset of the capture operations used by CvReader, owned by one reader."""

    def __init__(self, path, fps):
        import av

        self.frames = None
        self.cancel = None
        self.inset = None
        self.native = None
        self.allow_native = False
        self.native_failed = False
        self.skipped = self.seeks = 0
        # MP4 has an index. Avoid decoding a throwaway picture while FFmpeg
        # probes the tracks. The actual decoder must still decode every
        # requested picture, including non-reference frames.
        self.container = av.open(path, format="mov", options={
            "skip_frame": "all",
            "threads": "1", "probesize": "8192", "analyzeduration": "1",
            "protocol_whitelist": "file", "enable_drefs": "0",
        })
        try:
            stream, = self.container.streams.video
            context = stream.codec_context
            config = context.extradata
            rate = stream.average_rate
            if (context.name != "h264" or context.codec_tag != "avc1"
                    or not config or len(config) < 7 or config[0] != 1 or config[4] & 3 != 3
                    # A header-only probe can leave pix_fmt unknown. Check
                    # the actual decoded format in _next before using it.
                    or context.skip_frame != "DEFAULT"
                    or context.pix_fmt not in (None, "yuv420p")
                    or (not context.has_b_frames and context.width > 960)
                    or context.width*context.height > 2560*1440
                    or not rate or rate != stream.base_rate or abs(float(rate)-fps) > .001
                    or stream.start_time != 0 or not stream.frames or not stream.duration):
                raise ValueError("Unsupported seek source")
            step = 1 / (rate * stream.time_base)
            if step.denominator != 1 or step <= 0 or step*stream.frames != stream.duration:
                raise ValueError("Not a uniform timestamp grid")
            self.step = int(step)
            self.fps = float(rate)
            self.stream = stream
            context.thread_type = "FRAME"
            # A short proxy GOP without reordering needs no frame queue.
            self.low_delay = not context.has_b_frames
            context.thread_count = 1 if self.low_delay else min(8, os.cpu_count() or 1)
            self.index = 0
        except Exception:
            self.release()
            raise

    def isOpened(self):
        return self.container is not None

    def release(self):
        self.frames = None
        if self.native is not None:
            self.native.close()
            self.native = None
        if self.container is not None:
            self.container.close()
            self.container = None
            self.stream = None

    def seek(self, index):
        self.frames = None
        if self.native is not None:
            self.native.reset()
        self.container.seek(index*self.step, stream=self.stream, backward=True, any_frame=False)
        self.seeks += 1
        self.index = index

    def _decode(self, target):
        if (self.allow_native and self.native is None and not self.native_failed and self.cancel is not None
                and target >= 64*self.step and self.stream.codec_context.width > 960
                and not self.low_delay and self.inset is None):
            from .avc_native import open_decoder
            self.native = open_decoder(self.stream.codec_context)
        try:
            yield from self._packets(target)
        except CancelledError:
            raise
        except Exception:
            if self.native is None:
                raise
            self.native.close()
            self.native = None
            self.native_failed = True
            # Retry at the next requested PTS using the unmodified PyAV path.
            target = self.index*self.step
            self.container.seek(target, stream=self.stream, backward=True, any_frame=False)
            yield from self._packets(target)

    def reverse_frames(self, first, stride):
        """A private backfill decoder never resumes forward playback."""
        target = first * self.step
        for frame in self._packets(target, stride=stride):
            if (frame.pts-target) % (stride * self.step):
                continue
            if (frame.pts != target or frame.rotation or frame.interlaced_frame
                    or frame.format.name != "yuv420p"):
                raise ValueError("Unexpected reverse picture")
            yield frame
            target += stride * self.step

    def _packets(self, target, stride=1):
        first = True
        for packet in self.container.demux(self.stream):
            if self.cancel is not None and self.cancel.is_set():
                raise CancelledError
            if packet.size:
                if (packet.is_corrupt or packet.is_discard or packet.pts is None
                        or packet.pts % self.step or packet.duration != self.step):
                    raise ValueError("Unexpected AVC timestamp or packet")
                if first:
                    if not packet.is_keyframe or packet.pts > target or not has_idr(memoryview(packet)):
                        raise ValueError("Missing random access point")
                    first = False
                off_grid = stride > 1 and (packet.pts-target) % (stride * self.step)
                if ((packet.pts < target or off_grid) and not packet.is_keyframe
                        and disposable(memoryview(packet))
                        and not any(packet.iter_sidedata())):
                    self.skipped += 1
                    continue
            if self.native is not None:
                yield from self.native.decode(packet, target)
                continue
            for frame in packet.decode():
                if frame.pts is None or frame.is_corrupt:
                    raise ValueError("Missing or damaged AVC picture")
                if frame.pts >= target:
                    yield frame

    def _next(self):
        if self.frames is None:
            self.frames = self._decode(self.index*self.step)
        frame = next(self.frames)
        if (frame.pts != self.index*self.step or frame.rotation or frame.interlaced_frame
                or frame.format.name != "yuv420p"):
            raise ValueError("Unexpected AVC picture")
        self.index += 1
        return frame

    def grab(self):
        self._next()
        return True

    def read(self):
        frame = self._next()
        if self.inset:
            w, h = self.inset
            # The scaled AVFrame may carry padded rows that Qt cannot wrap.
            return True, frame.to_ndarray(format="bgr24", width=w, height=h, interpolation="BICUBIC").copy()
        # A single HD still does not need a second full-size thread pool
        # for the colour conversion while frame decoding is still in flight.
        if self.cancel is not None and frame.width > 960:
            return True, frame.to_ndarray(format="bgr24", threads=min(4, os.cpu_count() or 1))
        return True, frame.to_ndarray(format="bgr24")
