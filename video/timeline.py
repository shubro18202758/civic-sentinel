"""The film's clock, from the measured length of every narrated line. Writes build/timeline.json. Usage: timeline.py figures.json"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import script  # noqa: E402

BUILD = Path(__file__).parent / "build"
figures = json.loads(Path(sys.argv[1]).read_text())
durations = {x["id"]: x["dur"] for x in json.loads((BUILD / "lines_report.json").read_text())}
all_lines = script.lines(figures)
t, scenes, lines = 0.0, [], []
for sid, kind, lead, tail in script.SCENES:
    start = t
    t += lead
    mine = [x for x in all_lines if x["scene"] == sid]
    for i, line in enumerate(mine):
        end = t + durations[line["id"]]
        lines.append({"id": line["id"], "scene": sid, "start": round(t, 3), "end": round(end, 3), "say": line["say"], "caption": line["caption"]})
        t = end + (line["gap"] if i < len(mine) - 1 else 0.0)
    t += tail
    scenes.append({"id": sid, "kind": kind, "start": round(start, 3), "end": round(t, 3)})
(BUILD / "timeline.json").write_text(json.dumps({"duration": round(t, 3), "scenes": scenes, "lines": lines}, indent=1, ensure_ascii=False))
print(f"duration {t:.1f} s = {int(t // 60)}:{t % 60:04.1f}")
for s in scenes:
    print(f"  {s['id']:12s} {s['start']:7.2f} {s['end'] - s['start']:6.2f}")
