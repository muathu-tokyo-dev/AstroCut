"""Stereo submix routing shared by the live mixer and the export graph.

Each return is linear and has zero latency, so the track contributions can be
transformed before summing. Row vectors hold left and right samples.
"""
import numpy as np

FX = {"Bypass": ((1, 0), (0, 1)), "Swap Channels": ((0, 1), (1, 0)),
      "Mono": ((.5, .5), (.5, .5)), "Invert Polarity": ((-1, 0), (0, -1))}
BUS_IDS = ("1", "2", "3")


def gain(db):
    return 0. if db <= -96 else 10 ** (db / 20)


def returns(layout, first_db):
    matrices = {"": np.eye(2)}
    def visit(key, path):
        if key in matrices:
            return matrices[key]
        if key in path or key not in BUS_IDS:
            raise ValueError("Invalid submix output or routing loop.")
        bus = layout.get(key, {})
        db = first_db if key == "1" else bus.get("db", 0.)
        matrix = np.array(FX[bus.get("fx", "Bypass")]) * gain(db)
        matrices[key] = matrix @ visit(bus.get("output", ""), path | {key})
        return matrices[key]
    for key in BUS_IDS:
        visit(key, set())
    return matrices


def routes(track, matrices):
    pre = np.zeros((2, 2))
    post = matrices[track.output_bus].copy()
    sends = dict(track.sends)
    sends["1"] = dict(sends.get("1", {}), db=track.send_db)
    for key, send in sends.items():
        dest = pre if send.get("pre") else post
        dest += matrices[key] * gain(send.get("db", -96.))
    return pre, post


def filter_for(matrix):
    a, b, c, d = matrix.flat
    if b == c == 0 and a == d:
        return f"volume={a:.10g}" if a != 1 else "anull"
    return (f"aeval='val(0)*({a:.10g})+val(1)*({c:.10g})|"
            f"val(0)*({b:.10g})+val(1)*({d:.10g})':c=stereo")
