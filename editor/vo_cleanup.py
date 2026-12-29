"""Conservative VO editing. Plan in 10 ms bins, splice the original stereo samples."""
from __future__ import annotations

import re
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import ffmpeg_utils as fu

RATE = 48000
BIN = 480
FADE = 384  # 8 ms, entirely inside retained room tone


@dataclass(frozen=True)
class Word:
    start: int
    end: int
    text: str
    probability: float


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    reason: str


def levels(samples):
    # Bound scratch memory independently of recording length. Never average away
    # opposite-polarity speech or miss a syllable on only one channel.
    rms, peaks = [], []
    for i in range(0, len(samples), RATE * 30):
        x = samples[i:i + RATE * 30]
        x = x[:len(x) // BIN * BIN].reshape(-1, BIN, 2)
        rms.append(np.sqrt(np.mean(x*x, axis=1)).max(axis=1))
        peaks.append(np.abs(x).max(axis=(1, 2)))
    rms, peaks = np.concatenate(rms), np.concatenate(peaks)
    if len(rms) < 10 or not np.isfinite(rms).all() or max(peaks) < 1e-6:
        raise ValueError("No usable audio on this track.")
    return 20 * np.log10(np.maximum(rms, 1e-8)), peaks


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def normalized(text):
    return tuple(re.findall(r"[+−-]?\d+(?:[.,:]\d+)*%?|[^\W_]+", text.casefold()))


def pitch(mono, a, b):
    """Median voiced pitch in a short interval, ignoring unvoiced frames."""
    estimates = []
    for x in range(max(0, a)*160, min(len(mono), b*160)-639, 320):
        frame = mono[x:x+640]
        frame = frame - frame.mean()
        corr = np.correlate(frame, frame, mode="full")[639:]
        if corr[0] < 1e-6:
            continue
        lag = int(np.argmax(corr[40:247]))+40
        if corr[lag] > .5*corr[0]:
            estimates.append(16000/lag)
    return np.median(estimates) if estimates else None


def quality(db, peaks, words, rate, mono=None, context=()):
    """Prefer clear, confident takes near the speaker's typical pace."""
    a, b = words[0].start, words[-1].end
    duration = max(1, b - a)
    confidence = np.mean([w.probability for w in words])
    clipping = np.mean(peaks[a:b] >= .999)
    pace = abs(np.log(duration / len(words) / rate))
    dynamics = np.percentile(db[a:b], 85) - np.percentile(db[a:b], 20)
    score = confidence - 2 * clipping - .12 * pace + .001 * min(30, dynamics)
    # Prosody breaks close ties only, never authorizes a deletion.
    for edge, neighbor in zip(((a, min(b, a+45)), (max(a, b-45), b)), context):
        if neighbor is None:
            continue
        own = pitch(mono, *edge)
        if own:
            score -= .025 * min(1., abs(np.log2(own/neighbor)))
    return score


def speech_edits(db, peaks, quiet, words, verify, signal, mono):
    # Only discard whole, acoustically isolated utterances. Word timestamps
    # alone (often rounded by ASR) are never splice points.
    if not words:
        return []
    rate = max(10, np.median([w.end - w.start for w in words]))
    breaks = [(a, b) for a, b in runs(quiet) if a and b < len(db) and b-a >= 24]
    edges = [0] + [(a+b)//2 for a, b in breaks] + [len(db)]
    phrases = []
    cursor = 0
    for left, right in zip(edges, edges[1:]):
        first = cursor
        while cursor < len(words) and words[cursor].start + words[cursor].end < 2*right:
            cursor += 1
        group = words[first:cursor]
        tokens = normalized(" ".join(w.text for w in group))
        if not group or not tokens or right-left < 12:
            phrases.append(None)
            continue
        lo, hi = group[0].start, group[-1].end
        # Reject unexplained signal, overlap, weak alignment or uncertain words.
        covered = np.zeros(right-left, bool)
        for w in group:
            covered[max(0, w.start-left-12):max(0, w.end-left+12)] = True
        unexplained = runs(~covered & signal[left:right])
        if (lo < left or hi > right or hi-lo > 1800
                or any(w.end <= w.start or not 0 <= w.probability <= 1 for w in group)
                or np.mean([w.probability for w in group]) < .80
                or any(w.probability < .60 for w in group[1:])
                or any(b-a >= 6 for a, b in unexplained)
                or not np.any(signal[left:right])):
            phrases.append(None)
            continue
        phrases.append((lo, hi, group, tokens))

    removed = {}
    confirmed = {}

    def safe(i):
        if i not in confirmed:
            lo, hi, _, tokens = phrases[i]
            confirmed[i] = verify(max(edges[i], lo-20), min(edges[i+1], hi+20), tokens)
        return confirmed[i]

    previous = None
    for i, phrase in enumerate(phrases):
        if phrase is None:
            previous = None
            continue
        lo, hi, group, tokens = phrase
        if tokens in {("ừm",), ("ờm",), ("umm",), ("uhm",), ("um",)} and hi-lo < 90:
            if 0 < i < len(phrases)-1 and safe(i):
                removed[i] = "Filler"
                continue
        if previous is not None:
            a, b, old, prefix = phrases[previous]
            same = prefix == tokens and len(prefix) >= 3
            restart = (tokens[:len(prefix)] == prefix and len(tokens) > len(prefix)
                       and (len(prefix) >= 2 or prefix in {("mình",), ("tôi",), ("i",)})
                       and not any(any(ch.isdigit() for ch in t) or t in {"không", "chưa", "not", "no"} for t in prefix)
                       and not old[-1].text.rstrip().endswith((".", "!", "?", "。")))
            if (same or restart) and 15 <= lo-b <= 600 and safe(previous) and safe(i):
                context = ()
                if same and mono is not None:
                    context = (pitch(mono, a-100, a-12), pitch(mono, hi+12, hi+100))
                if same and quality(db, peaks, old, rate, mono, context) > quality(
                        db, peaks, group, rate, mono, context):
                    removed[i] = "Retake"
                    continue
                removed[previous] = "Retake" if same else "Restart"
        previous = i

    edits = []
    for a, b in runs(np.array([i in removed for i in range(len(phrases))], bool)):
        left, right = edges[a], edges[b]
        # Keep natural room tone around the surviving phrases.
        if a:
            left = min(left, breaks[a-1][0] + (24 if b == len(phrases) else 20))
        if b < len(phrases):
            right = max(right, breaks[b-1][1] - 18)
        edits.append(Edit(left*BIN, right*BIN, " + ".join(dict.fromkeys(removed[j] for j in range(a, b)))))
    return edits


def plan(db, peaks, vad, words=(), verify=lambda *_: False, mono=None):
    floor, voice = np.percentile(db, [15, 95])
    voice = max(voice, np.max(db)-12)
    threshold = min(-48, voice-23, max(-74, floor+6))
    quiet = (db < threshold) & (peaks < 10**((threshold+12)/20))
    signal = ~quiet
    for a, b in vad:
        quiet[max(0, a):b] = False
    # ASR may extend the last word across an entire digital pause. Keep
    # uncertain low-level speech protected, but do not label zeros as speech.
    aligned = []
    for w in words:
        a, b = max(0, w.start), min(len(db), w.end)
        audible = np.flatnonzero(peaks[a:b] > 1e-6)
        if audible.size:
            a, b = int(a+audible[0]), int(a+audible[-1]+1)
        quiet[a:b] = False
        aligned.append(Word(a, b, w.text, w.probability))
    words = aligned
    edits = speech_edits(db, peaks, quiet, words, verify, signal, mono)
    if not np.any(~quiet):
        return []
    gaps = runs(quiet)
    typical = [b-a for a, b in gaps if 16 <= b-a <= 65]
    pause = int(np.clip(np.median(typical) if typical else 36, 30, 52))
    speech = edits.copy()
    pos = 0
    for a, b in gaps:
        if b-a < 78:
            continue
        while pos < len(words) and words[pos].end <= a:
            pos += 1
        stop = pos and words[pos-1].text.rstrip().endswith((".", "!", "?"))
        keep = max(pause, 48 if stop else 0, 64 if b-a >= 200 else 0)
        left, right = a + keep//2, b - (keep+1)//2
        if not a:
            left, right = 0, b-18
        elif b == len(db):
            left, right = a+24, b
        if any(left*BIN <= e.end + FADE and right*BIN >= e.start - FADE for e in speech):
            continue
        edits.append(Edit(left*BIN, right*BIN, "Pause"))
    return sorted(edits, key=lambda e: e.start)


def write_wav(samples, edits, path, gain, check):
    """Write PCM24 in bounded blocks, with complementary cosine ramps."""
    fade = (.5 - .5*np.cos(np.linspace(0, np.pi, FADE, dtype=np.float32)))[:, None]
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 3, RATE, 0, "NONE", ""))
        def emit(x):
            for i in range(0, len(x), RATE*8):
                check()
                y = np.rint(x[i:i+RATE*8] * (gain*8388607)).astype("<i4")
                out.writeframesraw(y.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())

        pos = 0
        for edit in edits:
            a, b = edit.start, edit.end
            if not pos <= a < b <= len(samples):
                raise ValueError("Invalid cleanup range.")
            if not a:
                pos = b
            elif b >= len(samples)-BIN+1:
                emit(samples[pos:a])
                pos = len(samples)
            else:
                if a-pos < FADE or b+FADE > len(samples):
                    raise ValueError("Insufficient audio for a smooth join.")
                emit(samples[pos:a-FADE])
                emit(samples[a-FADE:a]*(1-fade) + samples[b:b+FADE]*fade)
                pos = b+FADE
        emit(samples[pos:])
        count = out.tell()
    with wave.open(str(path), "rb") as result:
        if not count or result.getnframes() != count or Path(path).stat().st_size != 44+count*6:
            raise ValueError("Incomplete WAV output.")
    return count


def isolate(project, tid):
    """Bake direct clip and track processing once, leaving Mix for playback."""
    from .model import Project
    p = Project.from_dict(project.to_dict())
    if "surround" in p.settings:
        raise ValueError("Clean a stereo voice track before routing to 5.1.")
    track = p.track(tid)
    if not track or track.kind != "audio" or track.locked:
        raise ValueError("Select an unlocked voice track.")
    track.muted, track.solo = False, True
    track.send_db, track.sends, track.output_bus = -96., {}, ""
    p.master_volume, p.mix_keys = 0., []
    p.clips = [c for c in p.clips if c.track_id == tid and c.enabled and not c.muted]
    if not p.clips:
        raise ValueError("This track has no enabled audio clips.")
    if any(c.kind != "audio" or c.seq_ref or c.follow_track for c in p.clips):
        raise ValueError("Render nested audio to a WAV before cleaning it.")
    if len(fu.audible_clips(p)) != len(p.clips):
        raise ValueError("Relink missing media or check silent clips before cleaning.")
    return p, min(c.start for c in p.clips), max(c.end for c in p.clips)


def recognize(mono, language, size, progress, check):
    from faster_whisper import WhisperModel
    from faster_whisper.vad import get_speech_timestamps

    progress("Detecting speech…")
    speech = get_speech_timestamps(mono, threshold=.32, min_silence_duration_ms=180, speech_pad_ms=50)
    vad = [(s["start"]//160, (s["end"]+159)//160) for s in speech]
    check()
    if not vad:
        return [], [], lambda *_: False
    progress("Loading Whisper…")
    try:
        model = WhisperModel(size, device="cpu", compute_type="int8", local_files_only=True)
    except (OSError, ValueError):
        progress("Downloading Whisper model for local use…")
        model = WhisperModel(size, device="cpu", compute_type="int8")
    check()
    progress("Recognizing words…")
    segments, info = model.transcribe(mono, language=language, beam_size=5, temperature=0.,
                                      word_timestamps=True, condition_on_previous_text=False,
                                      vad_filter=True, vad_parameters=dict(min_silence_duration_ms=450))
    words = []
    for segment in segments:
        check()
        progress(f"Recognizing words · {min(100, round(segment.end*1600000/len(mono)))}%")
        for w in segment.words or []:
            words.append(Word(round(w.start*100), round(w.end*100), w.word, w.probability))

    # A continuous decode can collapse adjacent takes. Recover missing speech
    # without prompting the recognizer with the text of any neighboring take.
    occupied = np.zeros(len(mono)//160+1, bool)
    suspect = np.zeros_like(occupied)
    for w in words:
        occupied[w.start:w.end] = True
        if w.end-w.start > 150:
            suspect[max(0, w.start-15):w.end+15] = True
    recovered = []
    replaced = np.zeros_like(occupied)
    for a, b in vad:
        if b-a < 32 or (occupied[a:b].any() and not suspect[a:b].any()):
            continue
        check()
        progress("Checking skipped voice regions…")
        replaced[a:b] = True
        offset = max(0, a-14)
        parts, _ = model.transcribe(mono[offset*160:(b+14)*160], language=info.language,
                                    beam_size=5, temperature=0., word_timestamps=True,
                                    condition_on_previous_text=False)
        for part in parts:
            check()
            for w in part.words or []:
                recovered.append(Word(offset+round(w.start*100), offset+round(w.end*100),
                                      w.word, w.probability))
    words = [w for w in words if not replaced[w.start:w.end].any()] + recovered
    words.sort(key=lambda w: w.start)

    def verify(a, b, tokens):
        check()
        progress("Checking repeated speech…")
        parts, _ = model.transcribe(mono[a*160:b*160], language=info.language, temperature=0.,
                                    beam_size=3, condition_on_previous_text=False, word_timestamps=True)
        repeated = [w for s in parts for w in (s.words or [])]
        return (normalized(" ".join(w.word for w in repeated)) == tokens
                and all(w.probability >= .60 for w in repeated)
                and np.mean([w.probability for w in repeated]) >= .86)

    return vad, words, verify


def analyze(source, work, language, size, progress, check):
    p, start, end = source
    progress("Rendering isolated voice track…")
    raw = work / "voice.f32"
    args = fu.build_audio_mix_command(p, str(raw), str(work), start=start, end=end)
    args[args.index("pcm_s16le")] = "pcm_f32le"
    args[-1:] = ["-f", "f32le", str(raw)]
    fu.run(args, check=True)
    check()
    if raw.stat().st_size != (round(end*RATE)-round(start*RATE))*8:
        raise ValueError("Incomplete voice track render.")
    samples = np.memmap(raw, dtype="<f4", mode="r").reshape(-1, 2)
    db, peaks = levels(samples)
    peak = max(float(peaks.max()), float(np.abs(samples[-BIN:]).max()))
    gain = min(1., .99/peak)
    mono = None
    vad, words, verify = [], [], lambda *_: False
    if size:
        # Use one channel for speech recognition, both for acoustic protection.
        channel = int(np.argmax(np.sum(np.abs(samples[::48]), axis=0)))
        mono_path = work / "speech.raw"
        fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "f32le", "-ar", "48000", "-ac", "2",
                "-i", str(raw), "-af", f"pan=mono|c0=c{channel}", "-ar", "16000",
                "-f", "f32le", str(mono_path)], check=True)
        mono = np.memmap(mono_path, mode="r", dtype="<f4")
        vad, words, verify = recognize(mono, language, size, progress, check)
        # A second independent stereo voice may carry unique words missing
        # from the recognized channel. Restrict such recordings to pauses.
        inner_verify = verify

        def verify(a, b, tokens):
            pair = samples[a*BIN:b*BIN:3].astype(np.float64)
            energy = np.sum(pair*pair, axis=0)
            if min(energy) > max(energy)*.001:
                similarity = abs(np.sum(pair[:, 0]*pair[:, 1])) / np.sqrt(np.prod(energy))
                if similarity < .96:
                    return False
            return inner_verify(a, b, tokens)
    check()
    edits = plan(db, peaks, vad, words, verify, mono)
    progress("Checking audio and writing previews…")
    before = write_wav(samples, [], work/"Original.wav", gain, check)
    after = write_wav(samples, edits, work/"Cleaned.wav", gain, check)
    return edits, before, after, len(words)


def apply_track(session, tid, start, path):
    from .model import Clip
    track = session.project.track(tid)
    if not track or track.locked:
        raise ValueError("The source track is unavailable.")
    media = fu.probe(str(path))
    if not media.has_audio or media.duration <= 0 or media.sample_rate != RATE:
        raise ValueError("Invalid cleaned WAV.")
    if not session.ensure_media(str(path), media):
        raise ValueError("Could not import the cleaned WAV.")
    new = session.add_track("audio")
    new.name, new.solo = "VO Cleaned", track.solo
    new.output_bus, new.sends, new.send_db = track.output_bus, (track.sends or {}).copy(), track.send_db
    track.muted, track.solo = True, False
    roles = {c.role for c in session.project.clips_on(tid) if c.enabled and not c.muted}
    role = roles.pop() if len(roles) == 1 else ""
    session.project.clips.append(Clip("audio", new.id, start, media.duration, path=str(path), role=role))
    session.commit(label="Voice Over Cleanup")
    return new
