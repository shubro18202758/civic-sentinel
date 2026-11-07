"""Narration: one take per line with Kokoro on the CPU, each checked by a speech recogniser, with word timings so that visual beats land on
the spoken word. Writes audio/lines/<id>.wav, words.json, lines_report.json. Usage: tts.py figures.json [line_id ...]"""

import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).parent))
import script  # noqa: E402

ROOT = Path(__file__).parent
BUILD = ROOT / "build"
MODELS = Path.home() / "argus-architect/work/video-tech/models"
figures = json.loads(Path(sys.argv[1]).read_text())
want = set(sys.argv[2:])
k = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
asr = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4)
out = BUILD / "audio/lines"
out.mkdir(parents=True, exist_ok=True)


def toks(s):
    return [w for w in re.sub(r"[^a-z0-9' ]+", " ", s.lower().replace("-", " ")).split() if w]


def wer(ref, hyp):
    r, h = toks(ref), toks(hyp)
    d = np.zeros((len(r) + 1, len(h) + 1), dtype=int)
    d[:, 0], d[0, :] = range(len(r) + 1), range(len(h) + 1)
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (r[i - 1] != h[j - 1]))
    return d[len(r), len(h)] / max(1, len(r))


words_path, report_path = BUILD / "words.json", BUILD / "lines_report.json"
words = json.loads(words_path.read_text()) if words_path.exists() else {}
report = {x["id"]: x for x in json.loads(report_path.read_text())} if report_path.exists() else {}
for line in script.lines(figures):
    if want and line["id"] not in want:
        continue
    audio, sr = k.create(line["say"], voice=script.VOICE, speed=script.SPEED, lang="en-us")
    audio = audio.astype(np.float32)
    idx = np.where(np.abs(audio) > 0.012)[0]  # trims the model's own silence, so the timeline controls every pause
    if len(idx):
        audio = audio[max(0, idx[0] - int(0.04 * sr)) : min(len(audio), idx[-1] + int(0.08 * sr))]
    sf.write(out / f"{line['id']}.wav", audio, sr, subtype="FLOAT")
    pcm = resample_poly(audio, 2, 3).astype(np.float32)  # 24 kHz to 16 kHz
    segs, _ = asr.transcribe(pcm, beam_size=5, language="en", word_timestamps=True, condition_on_previous_text=False)
    wl, heard = [], []
    for s in segs:
        heard.append(s.text.strip())
        wl += [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)} for w in s.words]
    words[line["id"]] = wl
    report[line["id"]] = {"id": line["id"], "dur": round(len(audio) / sr, 3), "wer": round(wer(line["caption"], " ".join(heard)), 3), "heard": " ".join(heard)}
    print(f"{line['id']:4s} {report[line['id']]['dur']:6.2f}s wer {report[line['id']]['wer']:.2f} | {' '.join(heard)[:150]}", flush=True)
words_path.write_text(json.dumps(words, ensure_ascii=False))
report_path.write_text(json.dumps(list(report.values()), indent=1, ensure_ascii=False))
print("speech", round(sum(x["dur"] for x in report.values()), 1), "s,", len(report), "lines")
