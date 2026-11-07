"""Intelligibility of the final mix: recognises the mastered audio and compares each narrated line with the script. Usage: asr_check.py [wav]"""

import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from scipy.signal import resample_poly

BUILD = Path(__file__).parent / "build"
TL = json.loads((BUILD / "timeline.json").read_text())
x, sr = sf.read(sys.argv[1] if len(sys.argv) > 1 else BUILD / "audio/master.wav", dtype="float32")
x = resample_poly(x.mean(axis=1), 1, 3).astype(np.float32)
model = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4)


def toks(s):
    return [w for w in re.sub(r"[^a-z0-9' ]", " ", s.lower().replace("-", " ").replace("’", "'")).split() if w]


def wer(ref, hyp):
    r, h = toks(ref), toks(hyp)
    d = np.zeros((len(r) + 1, len(h) + 1), dtype=int)
    d[:, 0], d[0, :] = range(len(r) + 1), range(len(h) + 1)
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (r[i - 1] != h[j - 1]))
    return d[-1, -1] / max(1, len(r))


total = []
for ln in TL["lines"]:
    a, b = int((ln["start"] - 0.15) * 16000), int((ln["end"] + 0.25) * 16000)
    segs, _ = model.transcribe(x[max(0, a) : b], language="en", beam_size=5, condition_on_previous_text=False)
    heard = " ".join(s.text.strip() for s in segs)
    w = wer(ln["caption"], heard)
    total.append(w)
    if w > 0.08:
        print(f"{ln['id']:4s} wer {w:4.2f}  {heard[:130]}")
print(f"mean word error against the script: {np.mean(total):.3f} over {len(total)} lines")
