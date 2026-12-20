"""Render a single-speaker script with Google's Gemini TTS using the project key."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request


def credential(path):
    key = os.environ.get("GEMINI_API_KEY")
    if not key and path and path.is_file():
        for line in path.read_text().splitlines():
            match = re.match(r"^\s*(?:export\s+)?GEMINI_API_KEY\s*=\s*([^#\s]+)", line)
            if match:
                key = match[1].strip("\"'")
                break
    if not key or not re.fullmatch(r"[\w.\-]+", key):
        raise SystemExit("Set GEMINI_API_KEY or supply the current project's --env-file")
    return key


def generate(args):
    if args.output.exists() or args.output.suffix != ".wav":
        raise SystemExit("Choose a new .wav path")
    script = json.loads(args.script.read_text())
    turns = []
    for line in script["lines"]:
        turns.append({"type": "text", "text": line["text"],
                      "annotations": [{"type": "speech_metadata", "style": line["style"]}]})
    body = {"model": args.model, "store": False,
            "input": [{"type": "user_input", "content": turns}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": args.voice}]}}
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/interactions",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
        "x-goog-api-key": credential(args.env_file)})
    try:
        with urllib.request.urlopen(req, timeout=100) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Gemini HTTP {exc.code}. Check model, key permissions, region and quota.")
    blocks = payload.get("outputs", []) + payload.get("steps", [])
    audio = next((part for block in blocks for part in [block]+(
        block["content"] if isinstance(block.get("content"), list) else [])
        if part.get("type") == "audio" and part.get("data")), None)
    if not audio:
        print("Response fields", list(payload), "block fields", [list(b) for b in blocks])
        raise SystemExit("No audio returned")
    data = base64.b64decode(audio["data"], validate=True)
    if not data.startswith(b"RIFF") or data[8:12] != b"WAVE":
        raise SystemExit("Expected unary WAV audio")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as output:
        output.write(data)
    print(args.model, args.voice, len(data), "bytes", payload.get("usage", {}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--voice", default="Leda")
    parser.add_argument("--model", default="gemini-3.8-flash-tts")
    parser.add_argument("--env-file", type=Path)
    generate(parser.parse_args())
