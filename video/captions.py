"""Captions from the script's written text, timed from the narration's word timings: at most two lines of 46 characters, a sentence at a time.
Writes build/captions.srt and build/captions.ass (burned into the main copy)."""

import json
import re
from pathlib import Path

BUILD = Path(__file__).parent / "build"
TL = json.loads((BUILD / "timeline.json").read_text())
WD = json.loads((BUILD / "words.json").read_text())
MAXL, MAXC = 46, 92


def two_lines(s):
    if len(s) <= MAXL:
        return s
    mid, best = len(s) / 2, None
    for m in re.finditer(" ", s):
        if m.start() <= MAXL and len(s) - m.start() - 1 <= MAXL and (best is None or abs(m.start() - mid) < abs(best - mid)):
            best = m.start()
    return None if best is None else s[:best] + "\n" + s[best + 1 :]


def cues(text):
    out = []
    for sent in re.split(r"(?<=[.!?:])\s+", text.strip()):
        words, cur = sent.split(), []
        for w in words:
            if len(" ".join(cur + [w])) > MAXC or (two_lines(" ".join(cur + [w])) is None):
                out.append(" ".join(cur))
                cur = []
            cur.append(w)
        if cur:
            out.append(" ".join(cur))
    merged = []
    for c in out:
        if merged and len(merged[-1]) + len(c) + 1 <= 60 and two_lines(merged[-1] + " " + c):
            merged[-1] += " " + c
        else:
            merged.append(c)
    return merged


def nz(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def stamp(t, sep):
    h, m = int(t // 3600), int(t % 3600 // 60)
    s = t % 60
    return f"{h:02d}:{m:02d}:{int(s):02d}{sep}{int(s % 1 * 1000):03d}" if sep == "," else f"{h}:{m:02d}:{s:05.2f}"


all_cues = []
for line in TL["lines"]:
    parts = cues(line["caption"])
    total = sum(len(p) for p in parts)
    ws = WD[line["id"]]
    span = line["end"] - line["start"]
    pos = 0
    for i, p in enumerate(parts):
        # the cue's share of the line by characters, snapped to the nearest recognised word start
        a = line["start"] + span * pos / total
        pos += len(p)
        b = line["start"] + span * pos / total
        if ws and i:
            a = line["start"] + min((w["s"] for w in ws), key=lambda s: abs(line["start"] + s - a))
        all_cues.append([a, b, two_lines(p) or p])
for i in range(len(all_cues)):
    if i + 1 < len(all_cues):
        gap = all_cues[i + 1][0] - all_cues[i][1]
        all_cues[i][1] = min(all_cues[i + 1][0] - 0.04, all_cues[i][1] + max(gap, 0) * 0.6 + 0.12)
    else:
        all_cues[i][1] += 0.5

srt = []
head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter,40,&H00FFFFFF,&H00FFFFFF,&H00141414,&H00141414,-1,0,0,0,100,100,0,0,3,10,0,2,120,120,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ass = [head]
for i, (a, b, text) in enumerate(all_cues, 1):
    srt.append(f"{i}\n{stamp(a, ',')} --> {stamp(b, ',')}\n{text}\n")
    ass.append(f"Dialogue: 0,{stamp(a, '.')},{stamp(b, '.')},Cap,,0,0,0,,{{\\fad(90,90)}}{text.replace(chr(10), chr(92) + 'N')}\n")
(BUILD / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
(BUILD / "captions.ass").write_text("".join(ass), encoding="utf-8")
print(len(all_cues), "cues")
