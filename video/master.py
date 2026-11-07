"""Masters the mix: gain to -14 LUFS integrated, then a look-ahead peak limiter (true peak under -1 dBTP). Writes build/audio/master.wav."""

import math
import re
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.ndimage import minimum_filter1d, uniform_filter1d

BUILD = Path(__file__).parent / "build"
SRC, DST = BUILD / "audio/mix.wav", BUILD / "audio/master.wav"
TARGET, CEIL = -14.0, 10 ** (-2.2 / 20)


def measure(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    s = r[r.rfind("Summary:") :]
    return float(re.search(r"I:\s+(-?[\d.]+) LUFS", s).group(1)), float(re.search(r"LRA:\s+([\d.]+) LU", s).group(1)), float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", s).group(1))


before = measure(SRC)
x, sr = sf.read(SRC, dtype="float64")
y = x * 10 ** ((TARGET - before[0]) / 20)
need = np.minimum(1.0, CEIL / np.maximum(np.abs(y).max(axis=1), 1e-9))
gain = uniform_filter1d(minimum_filter1d(need, size=int(0.020 * sr), mode="nearest"), size=int(0.015 * sr), mode="nearest")
y *= gain[:, None]
sf.write(DST, np.clip(y, -1, 1), sr, subtype="PCM_24")
after = measure(DST)
print(
    f"before {before[0]:.1f} LUFS, LRA {before[1]:.1f}, peak {before[2]:.1f}; after {after[0]:.1f} LUFS, LRA {after[1]:.1f}, true peak {after[2]:.1f} dBTP; limiter max {20 * math.log10(gain.min()):.1f} dB"
)
