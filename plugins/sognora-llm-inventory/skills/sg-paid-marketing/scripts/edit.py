"""Render a local frame-based ad brief. Sources are silent unless listed under audio."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont


def caption(cue, font_path, width, path):
    size = cue["size"]
    font = ImageFont.truetype(str(font_path), size)
    stroke = cue.get("stroke", max(2, size // 12))
    draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    options = dict(font=font, stroke_width=stroke, spacing=8, align="center")
    l, t, r, b = draw.multiline_textbbox((0, 0), cue["text"], **options)
    if r-l > width - 20:
        raise ValueError("Caption too wide: " + cue["text"])
    im = Image.new("RGBA", (width, b-t+24))
    ImageDraw.Draw(im).multiline_text(((width-r-l)//2, 12-t), cue["text"],
        fill=cue.get("color", "white"), stroke_fill=cue.get("outline", "#331e17"), **options)
    im.save(path)
    return im.height


def render(plan, dest, work):
    fps = plan["fps"]
    w, h = plan["size"]
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-filter_complex_threads", "4"]
    filters = []
    count = 0
    for i, shot in enumerate(plan["shots"]):
        n = shot["frames"]
        if not isinstance(n, int) or n < 1:
            raise ValueError("Invalid frame count")
        count += n
        src = shot["file"]
        kind = shot["kind"]
        start = shot.get("start", 0)
        if kind == "sequence":
            if any(not Path(src % j).is_file() for j in range(start, start+n)):
                raise ValueError("Missing frame in " + src)
            cmd += ["-framerate", str(fps), "-start_number", str(start)]
        elif kind == "still":
            cmd += ["-loop", "1", "-framerate", str(fps)]
        elif kind == "video":
            cmd += ["-ss", str(start/fps)]
        else:
            raise ValueError(kind)
        cmd += ["-t", str(n/fps), "-i", str(Path(src).resolve(strict=False))]
        filters.append(f"[{i}:v]fps={fps},trim=end_frame={n},setpts=PTS-STARTPTS,"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:out_range=tv,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,setparams=range=limited[s{i}]")
    idx = len(plan["shots"])
    filters.append("".join(f"[s{i}]" for i in range(idx)) + f"concat=n={idx}:v=1:a=0[v0]")
    last = "v0"
    for i, cue in enumerate(plan.get("captions", [])):
        path = work / f"{i}.png"
        height = caption(cue, plan["font"], w, path)
        start, end, y = cue["in"], cue["out"], cue["y"]
        if not (0 <= start < end <= count and 0 <= y <= h-height):
            raise ValueError(f"Caption outside canvas or timeline: {cue}")
        cmd += ["-i", str(path)]
        filters.append(f"[{last}][{idx}:v]overlay=0:{y}:enable='between(n,{start},{end-1})'[v{i+1}]")
        last = f"v{i+1}"
        idx += 1
    duration = count/fps
    filters.append(f"anullsrc=r=48000:cl=stereo:d={duration}[bed]")
    tracks = "[bed]"
    for i, cue in enumerate(plan.get("audio", [])):
        start = cue["at"]/fps
        length = cue.get("frames", count-cue["at"])/fps
        if not 0 <= start < duration or length <= 0 or start+length > duration + 1e-6:
            raise ValueError(f"Invalid audio timing: {cue}")
        cmd += ["-ss", str(cue.get("skip", 0)/fps), "-t", str(length),
                "-i", str(Path(cue["file"]).resolve(strict=True))]
        fade = min(cue.get("fade", 0)/fps, length)
        delay = round(48000*start)
        fx = f"afade=t=out:st={length-fade}:d={fade}," if fade else ""
        filters.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"volume={float(cue['db'])}dB,{fx}adelay={delay}S:all=1[a{i}]")
        idx += 1
        tracks += f"[a{i}]"
    filters.append(tracks+f"amix=inputs={len(plan.get('audio', []))+1}:duration=first:normalize=0,"
                   "alimiter=limit=0.85:level=false:latency=1[aout]")
    result = work/"render.mp4"
    subprocess.run(cmd+["-filter_complex", ";".join(filters), "-map", f"[{last}]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
        "-r", str(fps), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(result)], check=True)
    actual = int(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=nb_frames", "-of", "csv=p=0", result]))
    if actual != count:
        raise ValueError(f"Expected {count} frames, got {actual}. Check clip lengths.")
    os.link(result, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.absolute()
    if out.exists() or out.suffix.lower() != ".mp4":
        parser.error("Choose a new .mp4 path")
    out.parent.mkdir(parents=True, exist_ok=True)
    spec = json.loads(args.brief.read_text())
    os.chdir(args.brief.absolute().parent)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        render(spec, out, Path(folder))
