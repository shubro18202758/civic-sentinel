#!/usr/bin/env bash
# Final encodes from the filmed mezzanine and the mastered mix: the main 1080p copy with burned-in captions, a clean copy with a soft subtitle track,
# and a compact 720p copy for sharing. ffmpeg runs niced and is paused while the hottest thermal zone is at or above 88.5 C, resumed at 86 C.
set -euo pipefail
cd "$(dirname "$0")/build"
out=deliver; mkdir -p "$out"
name=Civic_Sentinel_Product_Video
tags=(-colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv)
meta=(-metadata title="Civic Sentinel: product video" -metadata comment="PS000158, Rajkot Municipal Corporation")
hottest() { cat /sys/class/thermal/thermal_zone*/temp | sort -n | tail -1; }
guarded() {
  "$@" & local pid=$! state=run
  while kill -0 "$pid" 2>/dev/null; do
    local h; h=$(hottest)
    if [ "$state" = run ] && [ "$h" -ge 88500 ]; then kill -STOP "$pid"; state=stop; echo "[guard] paused at $((h / 1000)) C";
    elif [ "$state" = stop ] && [ "$h" -le 86000 ]; then kill -CONT "$pid"; state=run; echo "[guard] resumed at $((h / 1000)) C"; fi
    read -r -t 2 < /dev/zero || true
  done
  wait "$pid"
}
x264=(-c:v libx264 -preset slow -x264-params "aq-mode=3:aq-strength=0.9" -threads 6 "${tags[@]}" -pix_fmt yuv420p)
only=${1:-all}
run() { [ "$only" = all ] || [ "$only" = "$1" ]; }
if run main; then
  guarded nice -n 15 ffmpeg -y -hide_banner -loglevel warning -nostats -i film.mp4 -i audio/master.wav -map 0:v -map 1:a \
    -vf "ass=captions.ass:fontsdir=../fonts" "${x264[@]}" -crf 20 -c:a aac -b:a 192k -ar 48000 -shortest -movflags +faststart "${meta[@]}" "$out/$name.mp4"
fi
if run clean; then
  guarded nice -n 15 ffmpeg -y -hide_banner -loglevel warning -nostats -i film.mp4 -i audio/master.wav -i captions.srt -map 0:v -map 1:a -map 2:s \
    "${x264[@]}" -crf 20 -c:a aac -b:a 192k -ar 48000 -c:s mov_text -metadata:s:s:0 language=eng -t "$(ffprobe -v error -show_entries format=duration -of csv=p=0 film.mp4)" -movflags +faststart "${meta[@]}" "$out/${name}_clean.mp4"
fi
if run compact; then
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 film.mp4)
  kbps=$(python3 -c "print(int(45 * 8192 / $dur - 96))")
  vf="ass=captions.ass:fontsdir=../fonts,scale=1280:720:flags=lanczos"
  guarded nice -n 15 ffmpeg -y -hide_banner -loglevel warning -nostats -i film.mp4 -i audio/master.wav -map 0:v -vf "$vf" "${x264[@]}" -b:v "${kbps}k" -pass 1 -passlogfile compact -an -f null /dev/null
  guarded nice -n 15 ffmpeg -y -hide_banner -loglevel warning -nostats -i film.mp4 -i audio/master.wav -map 0:v -map 1:a -vf "$vf" "${x264[@]}" -b:v "${kbps}k" -pass 2 -passlogfile compact -c:a aac -b:a 96k -ar 48000 -shortest -movflags +faststart "${meta[@]}" "$out/${name}_compact_720p.mp4"
  rm -f compact-0.log compact-0.log.mbtree
fi
cp captions.srt "$out/$name.srt"
ls -la "$out"
