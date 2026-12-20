"""Run with Python, FFmpeg and ffprobe. Install Pillow for edit coverage."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = (Path(__file__).resolve().parents[1] / "plugins" / "sognora-llm-inventory"
           / "skills" / "sg-paid-marketing" / "scripts")


class PaidMediaTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, script, *args, status=0):
        proc = subprocess.run([sys.executable, SCRIPTS / script, *args],
                              cwd=self.root, capture_output=True, text=True)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout

    def test_live_webm(self):
        # Non-seekable output simulates a browser recording without a duration header.
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25",
            "-frames:v", "20", "-c:v", "libvpx", "-f", "webm", "pipe:1"])
        (self.root / "capture.webm").write_bytes(raw)
        facts = json.loads(self.cli("media.py", "capture.webm", "--analyze", "scan"))
        self.assertEqual(facts["duration_source"], "video_timestamps")
        self.assertAlmostEqual(facts["duration"], 0.8, places=3)
        self.assertEqual(facts["frames"], 20)
        self.assertIsNone(facts["audio"])
        (self.root / "limit.json").write_text(json.dumps({"max_duration": 0.7}))
        out = self.cli("media.py", "capture.webm", "--check", "limit.json", status=1)
        self.assertEqual(json.loads(out.splitlines()[-1])["failed"], ["max_duration"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "edit.py requires Pillow")
    def test_project_inputs(self):
        from PIL import Image
        for w, h, fps in ((180, 320, 30), (320, 180, 24), (240, 240, 50)):
            with self.subTest(size=(w, h), fps=fps):
                folder = self.root / f"sample {fps}"
                folder.mkdir()
                Image.new("RGB", (w, h), "navy").save(folder / "frame.png")
                spec = dict(size=[w, h], fps=fps,
                            shots=[dict(kind="still", file="frame.png", frames=fps//2)])
                plan = folder / "plan.json"
                plan.write_text(json.dumps(spec))
                dest = self.root / f"{fps}.mp4"
                self.cli("edit.py", plan, dest)
                facts = json.loads(self.cli("media.py", dest, "--analyze", f"scan{fps}"))
                self.assertNotIn("duration_source", facts)
                for key, value in dict(width=w, height=h, fps=fps, duration=0.5,
                                       frames=fps//2).items():
                    self.assertEqual(facts[key], value, key)


if __name__ == "__main__":
    unittest.main()
