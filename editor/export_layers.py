"""Clip lookup for one frozen export job. Never reuse on the live timeline."""
from bisect import bisect_right
from itertools import accumulate


class ExportLayers:
    def __init__(self, project):
        from . import track_matte

        self.project = project
        self.matte_ids = track_matte.sources(project)
        self.rows = {}
        for track in project.visual_tracks_bottom_up():
            if track.hidden:
                continue
            clips = project.clips_on(track.id)
            margin = max((c.trans_in.get("dur", 0.) for c in clips if c.trans_in), default=0.)
            find = project.neighbor_finder(track.id) if margin else None
            # Preserve the renderer's exact half-open comparisons, including
            # floating point rounding. Ends need not be sorted on overlapping tracks.
            starts = [c.start - margin for c in clips]
            ends = list(accumulate((c.end + margin for c in clips), max))
            self.rows[track.id] = clips, starts, ends, margin, find

    def candidates(self, track_id, t):
        clips, starts, ends, margin, find = self.rows[track_id]
        at = t + 1e-9
        lo = bisect_right(ends, at)
        hi = bisect_right(starts, at)
        return clips[lo:hi], margin, find
