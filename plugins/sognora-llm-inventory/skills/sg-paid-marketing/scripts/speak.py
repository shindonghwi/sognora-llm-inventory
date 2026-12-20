"""Audition a short line using local Supertonic 2 weights. No network downloads."""
import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
from supertonic import TTS

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("text")
parser.add_argument("output", type=Path)
parser.add_argument("--model-dir", type=Path, default=Path.home()/".cache/supertonic2")
parser.add_argument("--voice", default="F2")
parser.add_argument("--lang", default="ko")
parser.add_argument("--speed", type=float, default=1.12)
parser.add_argument("--seed", type=int, default=31)
args = parser.parse_args()
if args.output.exists() or args.output.suffix.lower() != ".wav":
    parser.error("Choose a new .wav path")
if not (args.model_dir/"onnx"/"tts.json").is_file():
    parser.error("Provide the local model directory with --model-dir")
model = TTS(model="supertonic-2", model_dir=args.model_dir, auto_download=False,
            intra_op_num_threads=4)
np.random.seed(args.seed)
style = model.get_voice_style(voice_name=args.voice)
samples, _ = model.synthesize(args.text, style, lang=args.lang, total_steps=12, speed=args.speed)
args.output.parent.mkdir(parents=True, exist_ok=True)
sf.write(args.output, samples.flatten(), model.sample_rate)
print(f"{args.output} {samples.size/model.sample_rate:.3f}s")
