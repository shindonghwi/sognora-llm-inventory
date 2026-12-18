"""Analyze short local clips or check a placement-specific technical brief."""
import argparse
import array
import csv
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import sys


def run(*args):
    return subprocess.check_output(args)


def inspect(path):
    info = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_format",
                          "-of", "json", path))
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    fmt = info["format"]
    rate = video["avg_frame_rate"]
    facts = dict(width=video["width"], height=video["height"],
                 fps=float(Fraction(rate)) if rate != "0/0" else None,
                 duration=float(fmt["duration"]), bytes=int(fmt["size"]),
                 video=video["codec_name"], audio=audio.get("codec_name"),
                 pixel_format=video.get("pix_fmt"), format=fmt["format_name"])
    return facts, video, audio


def analyze(path, out, facts, video, audio):
    frames = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_frames", "-show_entries",
                            "frame=best_effort_timestamp_time,duration_time",
                            "-of", "json", path))["frames"]
    pts = [float(f["best_effort_timestamp_time"]) for f in frames]
    pts.append(pts[-1] + float(frames[-1].get("duration_time") or
                                1 / (facts["fps"] or 1)))
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", path]
    raw = run(*cmd, "-map", "0:v:0", "-vf", "scale=96:64,format=gray",
              "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    size = 96 * 64
    if len(raw) != size * len(frames):
        sys.exit("Decoded frames and timestamps differ")
    samples = array.array("h")
    if audio:
        samples.frombytes(run(*cmd, "-map", "0:a:0", "-ac", "1", "-ar", "24000",
                              "-f", "s16le", "-"))
        if sys.byteorder != "little":
            samples.byteswap()
    start = float(audio.get("start_time", pts[0]))
    out.mkdir(parents=True, exist_ok=False)
    with (out / "timeline.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["frame", "seconds", "mean_gray_delta", "mono_rms_dbfs"])
        prev = None
        for i, t in enumerate(pts[:-1]):
            current = raw[i*size:(i+1)*size]
            delta = "" if prev is None else round(sum(abs(x-y) for x, y in
                                                   zip(current, prev))/size, 3)
            lo, hi = (max(0, round((p-start)*24000)) for p in pts[i:i+2])
            window = samples[lo:hi]
            power = sum(x*x for x in window)
            db = round(10*math.log10(power/len(window)/32768**2), 2) if power else (
                "-inf" if window else "")
            writer.writerow([i, round(t-pts[0], 6), delta, db])
            prev = current
    run(*cmd, "-map", "0:v:0", "-vf",
        "setpts=PTS-STARTPTS,fps=2:round=up,scale=180:240:force_original_aspect_ratio=decrease,"
        "pad=180:240:(ow-iw)/2:(oh-ih)/2,tile=5x4", "-q:v", "2", out/"sheet-%03d.jpg")
    facts["frames"] = len(frames)
    (out/"facts.json").write_text(json.dumps(facts, indent=2))


def check(facts, profile):
    if not isinstance(profile, dict) or not profile:
        sys.exit("Expected nonempty JSON object")
    failed = []
    for key, target in profile.items():
        name = key[4:] if key.startswith(("min_", "max_")) else key
        if name not in facts:
            sys.exit("Unknown constraint: " + key)
        value = facts[name]
        if key != name:
            if type(target) not in (float, int) or not math.isfinite(target):
                sys.exit("Expected finite number: " + key)
            valid = type(value) in (float, int) and (
                value >= target if key.startswith("min_") else value <= target)
        else:
            valid = value in target if isinstance(target, list) else value == target
        if not valid:
            failed.append(key)
    print(json.dumps({"checked": profile, "failed": failed}))
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--analyze", type=Path)
    group.add_argument("--check", type=Path)
    args = parser.parse_args()
    path = args.clip.resolve(strict=True)
    facts, video, audio = inspect(path)
    if args.analyze:
        analyze(path, args.analyze, facts, video, audio)
    print(json.dumps(facts))
    if args.check:
        sys.exit(check(facts, json.loads(args.check.read_text())))
