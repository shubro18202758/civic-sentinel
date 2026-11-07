#!/usr/bin/env bash
# Contact sheet of a clip for review: sheet.sh clip.mp4 out.jpg [seconds between frames] [columns]
in=$1; out=$2; step=${3:-2.4}; cols=${4:-4}
d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$in")
n=$(python3 -c "import math;print(math.ceil($d/$step))")
rows=$(python3 -c "import math;print(math.ceil($n/$cols))")
ffmpeg -y -hide_banner -loglevel error -i "$in" -vf "fps=1/$step,scale=640:-1,tile=${cols}x${rows}:padding=4:color=white" -frames:v 1 -q:v 3 "$out"
