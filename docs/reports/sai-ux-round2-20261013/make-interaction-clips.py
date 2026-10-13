"""Trim actual Playwright recordings; never generate synthetic interaction footage."""
import json
import shutil
import subprocess
from pathlib import Path

base = Path(__file__).resolve().parent
ffmpeg = shutil.which("ffmpeg")
ffprobe = shutil.which("ffprobe")
if not ffmpeg or not ffprobe:
    raise SystemExit("ffmpeg/ffprobe unavailable; retain original browser WebM")
records = []
for stage in ("002-final", "005-final"):
    evidence = base / "evidence" / stage
    source = evidence / "qa-results.json"
    if not source.is_file():
        continue
    result = json.loads(source.read_text(encoding="utf-8"))
    output = evidence / "clips"
    output.mkdir(exist_ok=True)
    for scenario in result.get("scenarios", []):
        if not scenario.get("video"):
            continue
        video = (base / scenario["video"]).resolve()
        assert video.is_relative_to(evidence.resolve()), "Unexpected recording path"
        clip = output / f"{scenario['name']}-interaction-5s.mp4"
        input_probe = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)], check=True, capture_output=True, text=True).stdout)
        duration = float(input_probe["format"]["duration"])
        # Ensure the requested real segment fits; never synthesize or loop footage.
        seek = max(0, min(float(scenario.get("clipStartSeconds", 0)), duration - 5.1))
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", str(seek), "-i", str(video), "-t", "5", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(clip)], check=True)
        probe = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_name", "-of", "json", str(clip)], check=True, capture_output=True, text=True).stdout)
        records.append({"stage": stage, "scenario": scenario["name"], "source": scenario["video"], "trim_start_seconds": seek, "label": "Actual browser interaction; MOCK synthetic QA data; mobile emulation if mobile", "clip": clip.relative_to(base).as_posix(), "probe": probe})
(base / "evidence/interaction-clips.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
print(f"Verified {len(records)} clips from actual browser recordings")
