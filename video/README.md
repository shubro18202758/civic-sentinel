# Product video

The film is generated from the running product, so it can be re-made whenever the product changes. Every product shot is the real dashboard on real pilot data, driven in a real browser. The numbers it states are read from `eval/latest.json`, `eval/ui_check.json` and the database at build time, not typed in.

| File | What it does |
|---|---|
| `script.py` | The narration, line by line, and the scene list |
| `prepare.py` | Reads the demo record, headline figures, evaluation and test counts from the product |
| `tts.py` | Speaks each line with Kokoro on the CPU, checks it with a speech recogniser, records word timings |
| `timeline.py` | Builds the film's clock from the measured length of every line |
| `engine.py` | The virtual camera: plates, cursor, spotlight, labels, scene dissolves |
| `shoot.py` | The product scenes, as actions lined up on spoken words |
| `graphics/index.html` | The opening, the pipeline, the evidence and the close, rendered frame by frame |
| `score.py`, `master.py` | Original synthesised score, interface sounds, ducking, -14 LUFS master |
| `captions.py`, `encode.sh` | Captions and the final encodes |

## Re-making it

The labels and graphics use the Inter typeface (SIL Open Font License), which is not stored here: put `Inter.ttf` from Google Fonts in `video/fonts/`.

The shoot must run against a throwaway copy of the database, because it submits a review, acknowledges an alert, draws an annotation set and generates a report.

```bash
# 1. A copy of the live database, and an API on it with the scheduler off (see RUNBOOK for pg_dump)
CIVIC_DSN=postgresql://civic:...@127.0.0.1:55433/civic_video CIVIC_API_PORT=8902 CIVIC_SCHEDULER=0 .venv/bin/python -m civic serve

# 2. Facts, voice and clock (needs kokoro-onnx and faster-whisper; see MODELS in tts.py)
.venv/bin/python video/prepare.py --dsn postgresql://civic:...@127.0.0.1:55433/civic_video --tests 204
python video/tts.py video/build/figures.json
python video/timeline.py video/build/figures.json

# 3. Picture, sound, delivery (engine needs numpy, pillow, opencv-python-headless, playwright)
python video/shoot.py
python video/score.py && python video/master.py && python video/captions.py
video/encode.sh
```

`shoot.py --only explorer,alerts --out preview.mp4` renders single scenes with their timings intact.
