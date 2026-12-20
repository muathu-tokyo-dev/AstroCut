"""Bounded audio correction against the monotonic transport clock."""
from collections import deque


class AudioSync:
    def __init__(self):
        self.records = deque(maxlen=256)
        self.reset()

    def reset(self):
        self.last = float("-inf")
        self.sign = self.streak = 0

    def observe(self, now, target, heard, fps, mode):
        """Return an audio seek target only for sustained drift, never change clip offsets."""
        adjustment = None
        error = None if heard is None else target-heard
        if error is None or abs(error) <= 1/max(fps, 1):
            self.sign = self.streak = 0
        else:
            sign = 1 if error > 0 else -1
            self.streak = self.streak+1 if self.sign == sign else 1
            self.sign = sign
            if self.streak >= 3 and now-self.last >= .5:
                adjustment = max(0., heard+max(-.35, min(error, .35)))
                self.last, self.streak = now, 0
        self.records.append(dict(monotonic=now, target=target, mode=mode,
                                 pcm48=None if heard is None else round(heard*48000),
                                 error=error, seek=adjustment))
        return adjustment
