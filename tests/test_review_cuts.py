"""Verify that MP4 review retains adjacent changes and uses the actual timeline."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "toy-demo-roughcut" / "scripts" / "review_cuts.py"


class ReviewCutsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.video = cls.root / "flash.mp4"
        ordinary = bytes((24, 42, 61)) * (48 * 64)
        flash = bytes((240, 190, 130)) * (48 * 64)
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "48x64",
            "-framerate", "30", "-i", "-", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-c:a", "aac", "-shortest", str(cls.video),
        ], input=ordinary * 30 + flash * 2 + ordinary * 30, check=True)

    def audit(self, name, *arguments):
        output = self.root / name
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "audit", str(self.video), str(output), *map(str, arguments)],
            check=True, capture_output=True, encoding="utf-8",
        )
        self.assertIn("review.json", result.stdout)
        return json.loads((output / "review.json").read_text(encoding="utf-8"))

    def test_mp4_alone_keeps_both_edits_around_a_two_frame_flash(self):
        report = self.audit("scan")
        self.assertTrue(report["has_audio"])
        self.assertEqual(report["frames"], 62)
        window, = report["windows"]
        self.assertEqual([cut["frame"] for cut in window["cuts"]], [30, 32])
        self.assertAlmostEqual(window["cuts"][0]["next_change_after"], 2 / 30, places=5)
        self.assertTrue(set(range(29, 34)).issubset(window["detail"]))
        with Image.open(self.root / "scan" / window["sheet"]) as sheet:
            sheet.verify()

    def test_export_record_uses_cumulative_output_frames(self):
        record = self.root / "flash.edit.json"
        record.write_text(json.dumps({
            "source": "source.mp4", "output": str(self.video),
            "clips": [
                {"start": 0, "end": 2, "speed": 2, "frames": 30},
                {"start": 3, "end": 3 + 32 / 30, "speed": 1, "frames": 32},
            ],
        }), encoding="utf-8")
        report = self.audit("edit", "--edit-record", record)
        window, = report["windows"]
        cut, = window["cuts"]
        self.assertEqual(cut["frame"], 30)
        self.assertEqual(cut["time"], 1)
        self.assertEqual(cut["source_before"]["speed"], 2)
        self.assertEqual(cut["source_after"]["start"], 3)

    def test_draft_review_uses_target_time_after_a_speed_change(self):
        draft = self.root / "draft_content.json"
        segments = [
            {"material_id": "toy", "source_timerange": {"start": 0, "duration": 2_000_000},
             "target_timerange": {"start": 0, "duration": 1_000_000}},
            {"material_id": "toy", "source_timerange": {"start": 2_100_000, "duration": 1_066_667},
             "target_timerange": {"start": 1_000_000, "duration": 1_066_667}},
        ]
        draft.write_text(json.dumps({
            "duration": 2_066_667,
            "tracks": [{"type": "video", "segments": segments}],
            "materials": {"videos": [{"id": "toy", "path": "source.mp4"}]},
        }), encoding="utf-8")
        report = self.audit("draft", "--draft-content", draft)
        window, = report["windows"]
        cut, = window["cuts"]
        self.assertEqual(cut["frame"], 30)
        self.assertEqual(cut["source_before"]["end"], 2)
        self.assertEqual(cut["source_after"]["start"], 2.1)


if __name__ == "__main__":
    unittest.main()
