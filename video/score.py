"""The film's sound: narration on the timeline, an original score synthesised here (nothing sampled, nothing downloaded), interface sounds on the clicks
the shoot recorded, and a mix in which the music ducks under the voice. Writes build/audio/mix.wav at 48 kHz."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt

ROOT = Path(__file__).parent
BUILD = ROOT / "build"
SR = 48000
TL = json.loads((BUILD / "timeline.json").read_text())
EVENTS_PATH = BUILD / "film.events.json"
EVENTS = json.loads(EVENTS_PATH.read_text()) if EVENTS_PATH.exists() else []
DUR = TL["duration"]
N = int(math.ceil((DUR + 0.6) * SR))
R = np.random.default_rng(158)
SCENES = {s["id"]: s for s in TL["scenes"]}
LINES = {x["id"]: x for x in TL["lines"]}
music = np.zeros((N, 2))
send = np.zeros((N, 2))
sfx = np.zeros((N, 2))
vo = np.zeros(N)


def mtof(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def stereo(sig: np.ndarray, pan: float) -> np.ndarray:
    a = (pan + 1) * math.pi / 4
    return np.stack([sig * math.cos(a), sig * math.sin(a)], axis=1)


def place(bus: np.ndarray, sig: np.ndarray, t0: float, rev: float = 0.0) -> None:
    i0 = int(t0 * SR)
    a, b = max(i0, 0), min(i0 + len(sig), N)
    if b <= a:
        return
    seg = sig[a - i0 : b - i0]
    bus[a:b] += seg
    if rev and bus is music:
        send[a:b] += seg * rev


def envelope(n: int, attack: float, hold: float, release: float) -> np.ndarray:
    t = np.arange(n) / SR
    e = np.minimum(1.0, t / max(attack, 1e-4)) ** 1.5
    tail = t - hold
    return e * np.where(tail > 0, np.clip(1 - tail / max(release, 1e-4), 0, 1) ** 2, 1.0)


TABLE_N = 4096
_ph = np.arange(TABLE_N) / TABLE_N
WARM = sum(np.sin(2 * math.pi * k * _ph) / k**1.6 for k in range(1, 12))
WARM /= np.abs(WARM).max()


def voice(freq: float, n: int, rate: float) -> np.ndarray:
    t = np.arange(n) / SR
    drift = 1 + 0.0012 * np.sin(2 * math.pi * rate * t + R.random() * 6.28)
    ph = R.random() + np.cumsum(np.full(n, freq / SR) * drift)
    idx = (ph % 1.0) * TABLE_N
    i0 = idx.astype(np.int64)
    fr = idx - i0
    return WARM[i0 % TABLE_N] * (1 - fr) + WARM[(i0 + 1) % TABLE_N] * fr


def pad(notes: list[int], t0: float, dur: float, amp: float, *, cutoff: float = 1500.0, attack: float = 1.4, release: float = 1.8) -> None:
    n = int((dur + release) * SR)
    out = np.zeros((n, 2))
    for j, m in enumerate(notes):
        for v, cents in enumerate((-7, 0, 7)):
            sig = voice(mtof(m) * 2 ** (cents / 1200), n, 0.09 + 0.05 * v + 0.013 * j)
            out += stereo(sig, (v - 1) * 0.55 + (j / max(1, len(notes) - 1) - 0.5) * 0.3)
    out = sosfilt(butter(2, cutoff, fs=SR, output="sos"), out, axis=0)
    out *= envelope(n, attack, dur, release)[:, None] * amp / math.sqrt(len(notes) * 3)
    place(music, out, t0, rev=0.3)


def pluck(m: int, t0: float, amp: float, pan: float = 0.0, decay: float = 1.0, bright: float = 1.0) -> None:
    f = mtof(m)
    n = int(2.0 * SR)
    t = np.arange(n) / SR
    s = np.zeros(n)
    for k in range(1, 9):
        fk = f * k * (1 + 0.0004 * k * k)
        if fk > 12000:
            break
        s += (1 / k ** (1.6 / bright)) * np.exp(-t * (2.3 + 2.1 * (k - 1)) / decay) * np.sin(2 * math.pi * fk * t + R.random() * 6.28)
    s *= 1 - np.exp(-t * 700)
    place(music, stereo(s * amp * 0.5, pan), t0, rev=0.4)


def bass(m: int, t0: float, dur: float, amp: float) -> None:
    f = mtof(m)
    n = int((dur + 0.2) * SR)
    t = np.arange(n) / SR
    s = np.sin(2 * math.pi * f * t) + 0.22 * np.sin(2 * math.pi * 2 * f * t)
    e = (1 - np.exp(-t * 180)) * np.exp(-t * 1.1) * np.clip((dur + 0.2 - t) / 0.2, 0, 1)
    place(music, stereo(np.tanh(1.3 * s) * e * amp, 0.0), t0)


def shaker(t0: float, amp: float) -> None:
    n = int(0.09 * SR)
    t = np.arange(n) / SR
    s = R.standard_normal(n) * np.exp(-t * 62)
    s = sosfilt(butter(2, [5500, 12000], btype="band", fs=SR, output="sos"), s)
    place(music, stereo(s * amp, 0.25), t0)


def swell(t0: float, dur: float, amp: float) -> None:
    n = int(dur * SR)
    s = sosfilt(butter(2, [300, 5000], btype="band", fs=SR, output="sos"), R.standard_normal(n))
    u = np.arange(n) / n
    place(sfx, stereo(s * amp * u**2.2 * np.clip((1 - u) / 0.12, 0, 1), 0.0), t0)


def impact(t0: float, amp: float) -> None:
    n = int(2.8 * SR)
    t = np.arange(n) / SR
    low = np.sin(2 * math.pi * (46 + 42 * np.exp(-t * 16)) * t) * np.exp(-t * 2.6)
    shimmer = sosfilt(butter(2, 4200, btype="high", fs=SR, output="sos"), R.standard_normal(n)) * np.exp(-t * 4.0) * 0.1
    place(music, stereo((low + shimmer) * amp, 0.0), t0, rev=0.5)


# ------------------------------------------------------------------------------------------ the score: D major, 88 bpm
BPM = 88
BEAT = 60 / BPM
BAR = 4 * BEAT
CHORDS = [
    ([50, 57, 62, 66, 69], 38, [62, 66, 69, 74, 69, 66, 69, 74]),  # D
    ([49, 57, 61, 64, 69], 37, [61, 64, 69, 73, 69, 64, 69, 73]),  # A/C#
    ([47, 54, 59, 62, 66], 35, [59, 62, 66, 71, 66, 62, 66, 71]),  # Bm
    ([43, 55, 59, 62, 67], 31, [59, 62, 67, 71, 67, 62, 67, 71]),  # G
]
title_hit = LINES["o3"]["start"] + 0.1
body_start = SCENES["overview"]["start"]
evidence_start = SCENES["evidence"]["start"]
close_start = SCENES["close"]["start"]
end_hit = LINES["c2"]["start"] - 0.1
t = 0.0
bar = 0
while t < end_hit - 0.01:
    notes, root, arp = CHORDS[(bar // 2) % 4]
    stage = 0 if t < title_hit else 1 if t < body_start else 2 if t < evidence_start else 1 if t < close_start else 0
    amp = (0.17, 0.2, 0.2)[stage]
    pad(notes, t, BAR * 2, amp, cutoff=(950, 1500, 1800)[stage], attack=1.1)
    bass_on = stage >= 1
    if bass_on:
        bass(root + 12 if root < 36 else root, t, BAR * 2 - 0.1, 0.13)
    for b2 in range(2):
        for i, m in enumerate(arp):
            at = t + b2 * BAR + i * BEAT / 2
            if at >= end_hit:
                break
            if stage == 0 and i % 2:
                continue
            pluck(m + 12, at, (0.055, 0.075, 0.085)[stage] * (1.0 if i % 4 == 0 else 0.72), pan=0.35 * math.sin(i * 1.3), bright=0.9)
            if stage == 2 and i % 2 == 1:
                shaker(at, 0.022)
    t += BAR * 2
    bar += 2
impact(title_hit, 0.26)
swell(title_hit - 1.5, 1.6, 0.05)
# the resolution under the last line, ringing out
pad([38, 50, 57, 62, 66, 69, 76], end_hit, DUR - end_hit - 1.0, 0.24, cutoff=1900, attack=0.6, release=3.0)
impact(end_hit, 0.2)
for i, m in enumerate([74, 78, 81, 86, 88]):
    pluck(m, end_hit + 0.2 + i * BEAT / 2, 0.085, pan=(i - 2) * 0.2, decay=1.6, bright=1.1)
rev_n = int(2.6 * SR)
ir_t = np.arange(rev_n) / SR
ir = np.stack([R.standard_normal(rev_n), R.standard_normal(rev_n)], axis=1) * np.exp(-ir_t * 2.4)[:, None]
ir = sosfilt(butter(2, [250, 5200], btype="band", fs=SR, output="sos"), ir, axis=0)
wet = np.stack([fftconvolve(send[:, c], ir[:, c])[:N] for c in range(2)], axis=1)
music += wet * 0.05
music = sosfilt(butter(2, 42, btype="high", fs=SR, output="sos"), music, axis=0)


# ------------------------------------------------------------------------------------------ interface sounds
def click(t0: float, amp: float) -> None:
    n = int(0.05 * SR)
    tt = np.arange(n) / SR
    s = np.sin(2 * math.pi * 1900 * tt) * np.exp(-tt * 300) + 0.5 * np.sin(2 * math.pi * 900 * tt) * np.exp(-tt * 180) + 0.35 * R.standard_normal(n) * np.exp(-tt * 600)
    place(sfx, stereo(s * amp, 0.08), t0)


for e in EVENTS:
    if e["kind"] == "click":
        click(e["t"], 0.055)
    elif e["kind"] == "key":
        click(e["t"], 0.012)
    elif e["kind"] == "whoosh" and e["t"] > 1:
        swell(e["t"] - 0.45, 0.62, 0.016)

# ------------------------------------------------------------------------------------------ narration
for x in TL["lines"]:
    audio, sr = sf.read(BUILD / f"audio/lines/{x['id']}.wav", dtype="float64")
    audio = resample_poly(audio, SR, sr)
    a = int(x["start"] * SR)
    b = min(a + len(audio), N)
    vo[a:b] += audio[: b - a]
# a gentle voice chain: rumble filter, a little presence, slow compression
vo = sosfilt(butter(2, 85, btype="high", fs=SR, output="sos"), vo)
presence = sosfilt(butter(1, [2500, 6000], btype="band", fs=SR, output="sos"), vo)
vo = vo + 0.22 * presence
level = np.sqrt(uniform_filter1d(vo**2, size=int(0.03 * SR)) + 1e-9)
gain = np.minimum(1.0, (0.07 / np.maximum(level, 0.07)) ** 0.62)  # a steady, close voice, so that the limiter has little left to do
vo = vo * uniform_filter1d(gain, size=int(0.012 * SR))
vo = vo / max(np.abs(vo).max(), 1e-6) * 0.72
# ducking: the music sits under the voice, with look-ahead so it dips before the word
speech = np.zeros(N)
for x in TL["lines"]:
    a, b = int((x["start"] - 0.28) * SR), int((x["end"] + 0.18) * SR)
    speech[max(a, 0) : min(b, N)] = 1.0
duck = uniform_filter1d(uniform_filter1d(speech, size=int(0.30 * SR)), size=int(0.30 * SR))
music_gain = 10 ** (-(5.0 + 13.0 * duck) / 20)
bed = music * music_gain[:, None] * 0.55
mix = bed + sfx * 0.9 + np.stack([vo, vo], axis=1)
on = speech > 0.5
print("voice over music while speaking:", round(20 * math.log10(np.sqrt(np.mean(vo[on] ** 2)) / max(np.sqrt(np.mean(bed[on] ** 2)), 1e-9)), 1), "dB")
# nothing at the very end but silence
fade = np.clip((DUR + 0.5 - np.arange(N) / SR) / 1.2, 0, 1)
mix *= fade[:, None]
(BUILD / "audio").mkdir(parents=True, exist_ok=True)
sf.write(BUILD / "audio/mix.wav", np.clip(mix, -1, 1), SR, subtype="FLOAT")
print("peak", round(float(np.abs(mix).max()), 3), "duration", round(N / SR, 2))
