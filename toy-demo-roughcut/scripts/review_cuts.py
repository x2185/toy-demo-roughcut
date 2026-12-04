"""Collect timecoded cut evidence from a local export and loop it at 1x."""

import argparse
from array import array
from bisect import bisect_left
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from render_edit import probe, select_frame_rate


THUMB_WIDTH, THUMB_HEIGHT = 128, 160
SCAN_SIZE = 56


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def decoded_frames(video, width, height, filters, stderr=None):
    cmd = [
        "ffmpeg", "-hide_banner", "-nostdin", "-v", "info" if stderr else "error",
        "-xerror", "-threads", "4", "-i", str(video), "-map", "0:v:0", "-an",
        "-vf", filters, "-pix_fmt", "rgb24", "-threads:v", "1",
        "-fps_mode", "passthrough", "-enc_time_base:v", "1/1000000", "-f", "rawvideo", "-",
    ]
    frame_bytes = width * height * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr) as proc:
        for frame in iter(lambda: proc.stdout.read(frame_bytes), b""):
            if len(frame) != frame_bytes:
                raise RuntimeError("FFmpeg produced an incomplete frame.")
            yield frame
        if proc.wait():
            raise RuntimeError("FFmpeg could not decode the video.")


def scan_video(video):
    """Read changes and actual presentation times, including on variable-rate footage."""
    from PIL import Image, ImageChops, ImageStat

    filters = f"scale={SCAN_SIZE}:{SCAN_SIZE}:flags=area,format=rgb24,showinfo=checksum=0"
    changes = []
    previous = None
    with tempfile.TemporaryFile() as log:
        for frame in decoded_frames(video, SCAN_SIZE, SCAN_SIZE, filters, stderr=log):
            current = Image.frombytes("RGB", (SCAN_SIZE, SCAN_SIZE), frame)
            change = 0 if previous is None else sum(ImageStat.Stat(ImageChops.difference(previous, current)).mean) / 3
            changes.append(round(change, 3))
            previous = current
        log.seek(0)
        times = []
        time_base = None
        for line in log:
            if b"Parsed_showinfo" not in line:
                continue
            scale = re.search(rb"config in time_base: (\d+/\d+)", line)
            if scale:
                time_base = Fraction(scale[1].decode("ascii"))
            frame = re.search(rb"\bn:\s*(\d+)\s+pts:\s*(-?\d+)", line)
            if frame:
                if time_base is None or int(frame[1]) != len(times):
                    raise RuntimeError("FFmpeg frame timestamps could not be matched to decoded frames.")
                times.append(float(time_base * int(frame[2])))
    if not times or len(times) != len(changes) or any(a > b for a, b in zip(times, times[1:])):
        raise RuntimeError("The video has no usable ordered presentation timestamps.")
    return times, changes


def cuts_from_edit(record, video, times):
    clips = record["clips"]
    frame_counts = [clip["frames"] for clip in clips]
    if not clips or any(type(count) is not int or count < 1 for count in frame_counts):
        raise ValueError("Pass the finished MP4's .edit.json with rendered frame counts.")
    if sum(frame_counts) != len(times):
        raise ValueError("The .edit.json frame count does not match this export. Check the version or scan the MP4 alone.")
    if record.get("output") and Path(record["output"]).resolve() != video:
        raise ValueError("The .edit.json names a different export. Check the path or scan the MP4 alone.")
    cuts = []
    cursor = 0
    for before, after in zip(clips, clips[1:]):
        cursor += before["frames"]
        cuts.append({
            "frame": cursor, "time": times[cursor],
            "source_before": {**before, "file": record["source"]},
            "source_after": {**after, "file": record["source"]},
        })
    return cuts


def cuts_from_draft(draft, times, duration, fps):
    tracks = [t for t in draft["tracks"] if t["type"] == "video" and t["segments"]]
    if len(tracks) != 1:
        raise ValueError("Draft review expects one populated video track. Scan the export for other layouts.")
    if abs(draft["duration"] / 1_000_000 - duration) > max(0.15, 2 / fps):
        raise ValueError("The draft duration does not match this export.")
    source_files = {m["id"]: m.get("path") for m in draft["materials"]["videos"]}
    segments = sorted(tracks[0]["segments"], key=lambda s: s["target_timerange"]["start"])
    cuts = []
    for before, after in zip(segments, segments[1:]):
        last = before["target_timerange"]
        end = last["start"] + last["duration"]
        start = after["target_timerange"]["start"]
        if abs(start - end) > 1:
            raise ValueError("The draft contains gaps or overlaps. Scan the export for those boundaries.")
        planned = start / 1_000_000
        # A timeline join can land between display frames or be slightly rounded by export.
        index = bisect_left(times, planned - 0.2 / fps)
        if not 0 < index < len(times):
            raise ValueError("A draft boundary falls outside the exported video.")
        cut = {"frame": index, "time": times[index], "draft_time": planned}
        for label, segment in (("source_before", before), ("source_after", after)):
            source = segment.get("source_timerange")
            if source:
                cut[label] = {
                    "file": source_files.get(segment["material_id"]),
                    "start": source["start"] / 1_000_000,
                    "end": (source["start"] + source["duration"]) / 1_000_000,
                    "speed": source["duration"] / segment["target_timerange"]["duration"],
                }
        cuts.append(cut)
    return cuts


def review_windows(cuts, times, duration, context, group_changes):
    groups = []
    for cut in cuts:
        if group_changes and groups and cut["time"] - groups[-1][0]["time"] < 0.25:
            groups[-1].append(cut)
        else:
            groups.append([cut])

    windows = []
    for number, group in enumerate(groups, 1):
        first, last = group[0], group[-1]
        start, end = max(0, first["time"] - context), min(duration, last["time"] + context)
        overview = sorted({
            min(bisect_left(times, start + (end - start) * slot / 7), len(times) - 1)
            for slot in range(8)
        })
        detail = list(range(max(0, first["frame"] - 4), min(len(times), last["frame"] + 5)))
        windows.append(dict(id=number, start=start, end=end, cuts=group, overview=overview, detail=detail))

    for before, after in zip(cuts, cuts[1:]):
        span = after["time"] - before["time"]
        if span < 0.25:
            before["next_change_after"] = round(span, 6)
    return windows


def retrieve_thumbnails(video, wanted, frame_count):
    from PIL import Image

    filters = (
        f"scale={THUMB_WIDTH}:{THUMB_HEIGHT}:force_original_aspect_ratio=decrease:flags=area,"
        f"pad={THUMB_WIDTH}:{THUMB_HEIGHT}:(ow-iw)/2:(oh-ih)/2"
    )
    thumbnails = {}
    count = 0
    for index, frame in enumerate(decoded_frames(video, THUMB_WIDTH, THUMB_HEIGHT, filters)):
        if index in wanted:
            thumbnails[index] = Image.frombytes("RGB", (THUMB_WIDTH, THUMB_HEIGHT), frame)
        count = index + 1
    if count != frame_count:
        raise RuntimeError("The video changed between the scan and evidence extraction.")
    return thumbnails


def audio_samples(video, start, end):
    data = subprocess.check_output([
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.6f}", "-i", str(video),
        "-t", f"{end - start:.6f}", "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "8000",
        "-f", "s16le", "-",
    ])
    samples = array("h", data)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def write_sheet(path, window, frames, times, samples):
    from PIL import Image, ImageDraw

    columns = 8
    tile_width, tile_height = THUMB_WIDTH + 4, THUMB_HEIGHT + 22
    width = columns * tile_width
    details = window["detail"]
    detail_rows = math.ceil(len(details) / columns)
    sheet = Image.new("RGB", (width, 132 + tile_height * (1 + detail_rows)), "#202327")
    draw = ImageDraw.Draw(sheet)
    ids = {cut["frame"] for cut in window["cuts"]}
    time_label = ", ".join(f'{cut["time"]:.3f}s' for cut in window["cuts"])
    draw.text((6, 6), f'#{window["id"]}  Review at {time_label}', fill="white")
    for top, indices in ((26, window["overview"]), (52 + tile_height, details)):
        for slot, index in enumerate(indices):
            x = slot % columns * tile_width
            y = top + slot // columns * tile_height
            sheet.paste(frames[index], (x, y))
            if index in ids:
                draw.rectangle((x, y, x + THUMB_WIDTH - 1, y + THUMB_HEIGHT - 1), outline="#ffbe56", width=2)
            draw.text((x + 4, y + THUMB_HEIGHT + 3), f"{times[index]:.3f}s  #{index}", fill="white")
    draw.text((6, 30 + tile_height), "Consecutive frames", fill="white")

    audio_y = 59 + tile_height * (1 + detail_rows)
    draw.text((6, audio_y), "Audio waveform" if samples is not None else "No audio track", fill="white")
    middle = audio_y + 42
    if samples:
        length = round((window["end"] - window["start"]) * 8000)
        for x in range(width):
            a, b = x * length // width, (x + 1) * length // width
            peak = max((abs(value) for value in samples[a:b]), default=0) / 32768
            height = round(23 * peak)
            draw.line((x, middle - height, x, middle + height), fill="#76b9f8")
    for cut in window["cuts"]:
        position = (cut["time"] - window["start"]) / (window["end"] - window["start"])
        x = min(width - 1, round(position * width))
        draw.line((x, middle - 23, x, middle + 23), fill="#ffbe56")
    sheet.save(path)


def audit(args):
    video = args.video.resolve(strict=True)
    if not video.is_file():
        raise ValueError("Choose a local video file.")
    if args.folder.exists() or args.folder.is_symlink():
        raise FileExistsError("Choose a new evidence directory.")
    meta = probe(video)
    stream = next((s for s in meta["streams"] if s["codec_type"] == "video"), None)
    if stream is None:
        raise ValueError("The source has no video track.")
    fps = float(select_frame_rate(stream))
    times, changes = scan_video(video)
    duration = max(float(meta["format"].get("duration", 0)), times[-1] + 1 / fps)
    audio = any(s["codec_type"] == "audio" for s in meta["streams"])
    if args.edit_record:
        cuts, method = cuts_from_edit(read_json(args.edit_record), video, times), "edit_record"
    elif args.draft_content:
        cuts, method = cuts_from_draft(read_json(args.draft_content), times, duration, fps), "draft"
    else:
        cuts = [{"frame": i, "time": times[i], "change": value}
                for i, value in enumerate(changes) if i and value >= args.threshold]
        method = "adjacent_frame_changes"
    windows = review_windows(cuts, times, duration, args.context, group_changes=method == "adjacent_frame_changes")
    wanted = {n for window in windows for key in ("overview", "detail") for n in window[key]}
    frames = retrieve_thumbnails(video, wanted, len(times)) if wanted else {}
    args.folder.mkdir(parents=True, exist_ok=False)
    report = {
        "video": str(video), "method": method, "fps": fps, "frames": len(times), "duration": duration,
        "has_audio": audio, "threshold": args.threshold if method == "adjacent_frame_changes" else None,
        "windows": windows,
    }
    for window in windows:
        filename = f'cut-{window["id"]:03}.png'
        samples = audio_samples(video, window["start"], window["end"]) if audio else None
        write_sheet(args.folder / filename, window, frames, times, samples)
        window["sheet"] = filename
    path = args.folder / "review.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(f"{len(cuts)} locations, {len(windows)} review windows. Report: {path.resolve()}")


def player_command(video, start, end):
    if mpv := shutil.which("mpv"):
        return [mpv, "--no-config", "--speed=1", f"--start={start:.6f}",
                f"--ab-loop-a={start:.6f}", f"--ab-loop-b={end:.6f}", "--", str(video)]
    if ffplay := shutil.which("ffplay"):
        return [ffplay, "-loglevel", "error", "-ss", f"{start:.6f}", "-t", f"{end-start:.6f}",
                "-loop", "0", "-i", str(video)]
    raise FileNotFoundError("Use the report's start and end in Jianying, or install mpv or ffplay.")


def loop(args):
    report = read_json(args.report)
    window = next((w for w in report["windows"] if w["id"] == args.window), None)
    if window is None:
        raise ValueError("The report has no window with that ID.")
    video = Path(report["video"]).resolve(strict=True)
    start, end = float(window["start"]), float(window["end"])
    if not video.is_file() or not (0 <= start < end <= float(report["duration"])):
        raise ValueError("The report contains an invalid video or playback range.")
    subprocess.run(player_command(video, start, end), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    collect = commands.add_parser("audit", help="Collect evidence from an exported video")
    collect.add_argument("video", type=Path)
    collect.add_argument("folder", type=Path, help="New evidence output folder")
    timeline = collect.add_mutually_exclusive_group()
    timeline.add_argument("--edit-record", type=Path, help="The MP4 export's .edit.json")
    timeline.add_argument("--draft-content", type=Path, help="The exported Jianying draft's timeline JSON")
    collect.add_argument("--context", type=float, default=1.5, help="Seconds before and after each cut")
    collect.add_argument("--threshold", type=float, default=24, help="Mean RGB change (0–255) for MP4-only candidates")
    play = commands.add_parser("loop", help="Loop one collected window in a local player")
    play.add_argument("report", type=Path)
    play.add_argument("window", type=int)
    args = parser.parse_args()
    try:
        if args.action == "loop":
            loop(args)
        else:
            if not (math.isfinite(args.context) and args.context > 0 and 0 < args.threshold <= 255):
                parser.error("Context must be positive and threshold must be between 0 and 255.")
            audit(args)
    except ImportError as exc:
        raise SystemExit("Use the Python environment with Pillow, as for inspect_video.py.") from exc
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Review failed: {exc}") from exc


if __name__ == "__main__":
    main()
