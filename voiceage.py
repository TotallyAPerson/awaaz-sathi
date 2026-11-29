"""Rough child / adult estimate from the pitch of a caller's voice.

This is NOT a DetectifAI feature and it is NOT reliable proof of age. It looks at the
caller's typical voice pitch (fundamental frequency, F0):

    adult men      roughly  85 - 180 Hz
    adult women    roughly 165 - 255 Hz
    young children roughly 250 - 400 Hz

A caller whose median pitch is above CHILD_F0_HZ is flagged "possible child" so staff
know not to take instructions from them. Teenagers and some adult voices overlap, so
the result is shown as a hint, never as a decision.
"""
import wave

import numpy as np

SR = 16000
CHILD_F0_HZ = 255.0        # median pitch above this -> possible child
MIN_VOICED_S = 2.5         # need this much voiced speech before saying anything
FRAME = 640                # 40 ms at 16 kHz
HOP = 320                  # 20 ms
F0_MIN, F0_MAX = 70.0, 500.0


def _frame_f0(frame):
    """Pitch of one frame by normalised autocorrelation, or None when unvoiced."""
    x = frame - frame.mean()
    energy = float(np.dot(x, x))
    if energy <= 1e-9:
        return None
    n = len(x)
    spec = np.fft.rfft(x * np.hanning(n), 2 * n)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:n]
    ac /= ac[0]
    lo, hi = int(SR / F0_MAX), int(SR / F0_MIN)
    seg = ac[lo:hi]
    if len(seg) == 0:
        return None
    k = int(np.argmax(seg))
    if seg[k] < 0.45:          # weak periodicity: noise or unvoiced sound
        return None
    lag = lo + k
    # parabolic interpolation for a finer lag estimate
    if 0 < k < len(seg) - 1:
        a, b, c = seg[k - 1], seg[k], seg[k + 1]
        denom = a - 2 * b + c
        if denom != 0:
            lag = lag + 0.5 * (a - c) / denom
    f0 = SR / lag
    # an octave error (picking 2x the period) shows up as a strong peak at half the lag
    half = int(round(lag / 2))
    if half >= lo and ac[half] > 0.85 * seg[k]:
        f0 = SR / half
    return f0


class PitchTracker:
    """Feed 16 kHz mono int16 audio in any chunk size; ask for an estimate at any time."""

    def __init__(self):
        self.buf = np.zeros(0, dtype=np.float32)
        self.f0s = []
        self.peak = 1e-4

    def feed(self, pcm_bytes):
        x = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
        if x.size == 0:
            return
        self.peak = max(self.peak, float(np.max(np.abs(x))))
        self.buf = np.concatenate([self.buf, x])
        gate = max(0.02, 0.08 * self.peak)
        while len(self.buf) >= FRAME:
            fr = self.buf[:FRAME]
            self.buf = self.buf[HOP:]
            if np.sqrt(np.mean(fr * fr)) < gate:
                continue
            f0 = _frame_f0(fr)
            if f0 is not None:
                self.f0s.append(f0)

    def estimate(self):
        voiced_s = len(self.f0s) * HOP / SR
        if voiced_s < MIN_VOICED_S:
            return {"group": "unclear", "median_f0": None, "voiced_seconds": round(voiced_s, 1)}
        med = float(np.median(self.f0s))
        group = "possible_child" if med >= CHILD_F0_HZ else "adult"
        return {"group": group, "median_f0": round(med), "voiced_seconds": round(voiced_s, 1)}


def read_pcm16k(path):
    """16 kHz mono int16 bytes from a WAV file (any rate / channels), or None for other formats."""
    try:
        with wave.open(path, "rb") as w:
            ch, rate, width = w.getnchannels(), w.getframerate(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
    except Exception:
        return None
    if width != 2:
        return None
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if rate != SR and len(x):
        n = int(len(x) * SR / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return np.clip(x, -32768, 32767).astype("<i2").tobytes()


def estimate_file(path):
    pcm = read_pcm16k(path)
    if pcm is None:
        return {"group": "unclear", "median_f0": None, "voiced_seconds": 0}
    t = PitchTracker()
    t.feed(pcm)
    return t.estimate()
