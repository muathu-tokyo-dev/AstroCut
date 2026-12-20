"""Process-wide byte budget for decoded preview frames. No media or disk ownership."""
import threading
import weakref
from collections import OrderedDict


class FrameBudget:
    def __init__(self, limit=256 << 20):
        self.limit = max(0, limit)
        self.lock = threading.RLock()
        self.lru = OrderedDict()
        self.total = 0
        self.evicted = 0

    def register(self, reader):
        return weakref.ref(reader, self.release)

    def release(self, owner):
        with self.lock:
            for key in [key for key in self.lru if key[0] is owner]:
                self.total -= self.lru.pop(key)

    def put(self, reader, index, frame):
        with self.lock:
            key = reader.owner, index
            self.total -= self.lru.pop(key, 0)
            reader.cache[index] = frame
            reader.cache.move_to_end(index)
            self.lru[key] = frame.nbytes
            self.total += frame.nbytes
            if len(reader.cache) > reader.CACHE:
                old, _ = reader.cache.popitem(last=False)
                self.total -= self.lru.pop((reader.owner, old))
            while self.total > self.limit:
                (owner, old), size = self.lru.popitem(last=False)
                self.total -= size
                other = owner()
                if other is not None:
                    # Drop only the cache reference. last, live images and workers
                    # keep their own references even under a zero-byte limit.
                    other.cache.pop(old, None)
                self.evicted += 1

    def get(self, reader, index):
        with self.lock:
            frame = reader.cache.get(index)
            if frame is not None:
                self.lru.move_to_end((reader.owner, index))
                reader.cache.move_to_end(index)
            return frame

    def snapshot(self, readers):
        with self.lock:
            frames = {}
            live = {}
            for r in readers:
                if getattr(r, "budget", None) is self:
                    frames.update((id(f), f.nbytes) for f in r.cache.values())
                last = getattr(r, "last", None)
                if hasattr(last, "nbytes"):
                    live[id(last)] = last.nbytes
                if isinstance(getattr(r, "frames", None), list):
                    live.update((id(f), f.nbytes) for f in r.frames)
            return dict(in_use=sum(live.values()), reclaimable=sum(v for k, v in frames.items() if k not in live),
                        budgeted=self.total, limit=self.limit, evicted=self.evicted)


shared = FrameBudget()
