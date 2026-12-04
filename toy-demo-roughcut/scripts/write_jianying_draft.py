"""Build an editable Jianying Pro draft from a reviewed single-source edit plan."""

import argparse
import json
import ntpath
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PureWindowsPath

from render_edit import (
    display_dimensions, probe, require_short_clip_review, select_frame_rate,
    short_clip_warnings, validate_clips,
)

DRAFT_VERSION = "0.3.1"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def project_name(value):
    is_reserved = getattr(ntpath, "isreserved", lambda name: PureWindowsPath(name).is_reserved())
    if (not value or value != value.strip() or value.endswith(".")
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in value)
            or is_reserved(value)):
        raise ValueError("Choose a single new draft name without path separators or reserved characters.")
    return value


def load_edit(plan_path):
    plan = read_json(plan_path)
    source = (plan_path.resolve().parent / plan["source"]).resolve(strict=True)
    if not source.is_file():
        raise ValueError("The source must be a local video file.")
    info = probe(source)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if video is None:
        raise ValueError("The source has no video track.")
    duration = float(video.get("duration") or info["format"]["duration"])
    fps = float(select_frame_rate(video, plan.get("fps")))
    clips = validate_clips(plan["clips"], duration, fps, plan.get("allow_reorder", False))
    lengths = ((min(clip["end"], duration) - clip["start"]) / clip["speed"] for clip in clips)
    warnings = short_clip_warnings(clips, lengths)
    audio = plan.get("audio", "keep")
    if audio not in {"keep", "mute"}:
        raise ValueError("Unsupported audio mode. Choose keep or mute.")
    return dict(plan, source=str(source), clips=clips, fps=fps, audio=audio,
                short_clip_warnings=warnings,
                dimensions=list(display_dimensions(video)), source_duration=duration,
                source_transfer=video.get("color_transfer"),
                source_has_audio=any(s["codec_type"] == "audio" for s in info["streams"]))


def build_timeline(draft, script, material, edit):
    track = "粗剪主轨"
    script.append_track(draft.TrackSpec(draft.TrackType.video, track))
    cursor = 0
    expected = []
    volume = 1.0 if edit["audio"] == "keep" else 0.0
    for clip in edit["clips"]:
        source_start = round(clip["start"] * draft.SEC)
        source_end = min(round(clip["end"] * draft.SEC), material.duration)
        source_range = draft.Timerange(source_start, source_end - source_start)
        target_duration = round(source_range.duration / clip["speed"])
        target_range = draft.Timerange(cursor, target_duration)
        segment = draft.VideoSegment(
            material, target_range, source_timerange=source_range,
            speed=clip["speed"], volume=volume, change_pitch=False,
        )
        script.add_segment(segment, track)
        expected.append((source_start, source_range.duration, cursor, target_duration, clip["speed"], volume))
        cursor += target_duration
    return expected, cursor


def verify_content(content, edit, material_path, expected, duration):
    canvas = content["canvas_config"]
    if ([canvas["width"], canvas["height"]] != edit["dimensions"]
            or content["fps"] != edit["fps"] or content["duration"] != duration):
        raise RuntimeError("Draft canvas, frame rate or duration differs from the edit plan.")
    tracks = content["tracks"]
    materials = content["materials"]["videos"]
    if (len(tracks) != 1 or tracks[0]["type"] != "video" or len(materials) != 1
            or Path(materials[0]["path"]) != material_path):
        raise RuntimeError("Draft must contain one video track linked to the complete source.")
    segments = tracks[0]["segments"]
    if len(segments) != len(expected):
        raise RuntimeError("Draft segment count differs from the edit plan.")
    # Read the persisted values, including speed, which the library stores as a material.
    speeds = {item["id"]: item["speed"] for item in content["materials"]["speeds"]}
    for index, (segment, check) in enumerate(zip(segments, expected), 1):
        src, dest = segment["source_timerange"], segment["target_timerange"]
        refs = [speeds[ref] for ref in segment["extra_material_refs"] if ref in speeds]
        actual = (src["start"], src["duration"], dest["start"], dest["duration"],
                  refs[0] if len(refs) == 1 else None, segment["volume"])
        if actual != check or segment["material_id"] != materials[0]["id"]:
            raise RuntimeError(f"Draft segment {index} differs from the edit plan.")


@contextmanager
def staging_directory(root):
    # Use inherited directory permissions so the Windows workspace sandbox can write it.
    scratch = root / f".roughcut-draft-{uuid.uuid4().hex}"
    scratch.mkdir()
    try:
        yield scratch
    finally:
        if scratch.resolve(strict=True).parent != root:
            raise RuntimeError(f"Staging moved outside the draft root: {scratch}")
        shutil.rmtree(scratch)


def build_draft(edit, root, name, copy_source, content_file):
    require_short_clip_review(edit, edit["short_clip_warnings"])
    if version("pyJianYingDraft") != DRAFT_VERSION:
        raise ValueError(f"Use pyJianYingDraft=={DRAFT_VERSION} for this draft writer.")
    import pyJianYingDraft as draft

    target = root / project_name(name)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Draft already exists: {target}. Choose another name.")

    source = Path(edit["source"])
    material = draft.VideoMaterial(str(source))
    # Reuse the same probed source length as the edit validator.
    material.duration = round(edit["source_duration"] * draft.SEC)
    material.local_material_id = material.material_id
    linked_source = target / "materials" / source.name if copy_source else source
    material.path = linked_source.as_posix()

    with staging_directory(root) as scratch:
        stage = scratch / name
        script = draft.DraftFolder(str(scratch)).create_draft(
            name, *edit["dimensions"], fps=edit["fps"], allow_replace=False,
        )
        if copy_source:
            (stage / "materials").mkdir()
            shutil.copy2(source, stage / "materials" / source.name)
        expected, duration = build_timeline(draft, script, material, edit)
        content_path = stage / content_file
        script.dump(str(content_path))
        content = read_json(content_path)
        verify_content(content, edit, linked_source, expected, duration)
        project_id = content.get("id") or str(uuid.uuid4()).upper()
        content["id"] = project_id
        write_json(content_path, content)

        meta_path = stage / "draft_meta_info.json"
        meta = read_json(meta_path)
        now = time.time_ns() // 1000
        meta.update(draft_id=project_id, draft_name=name, draft_fold_path=target.as_posix(),
                    draft_root_path=root.as_posix(), tm_duration=duration,
                    tm_draft_create=now, tm_draft_modified=now, draft_is_invisible=False)
        write_json(meta_path, meta)
        summary = dict(edit, draft_path=str(target), draft_source=str(linked_source),
                       draft_file=content_file, draft_duration=duration / draft.SEC)
        write_json(stage / "roughcut.edit.json", summary)
        # Windows rename rejects an existing directory. On POSIX, reserve the name
        # before replacing the empty directory that this invocation owns.
        if os.name != "nt":
            target.mkdir()
        try:
            if stage.resolve(strict=True).parent != scratch:
                raise RuntimeError(f"Staged draft moved outside its staging directory: {stage}")
            stage.rename(target)
        except (OSError, RuntimeError):
            if os.name != "nt":
                target.rmdir()
            raise
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="Edit plan or .edit.json")
    parser.add_argument("--check-only", action="store_true", help="Print the plan and continuity warnings")
    parser.add_argument("--drafts-root", type=Path, help="Existing destination folder")
    parser.add_argument("--name", help="New project name")
    parser.add_argument("--copy-source", action="store_true", help="Copy the complete source once into the draft")
    parser.add_argument("--content-file", choices=("draft_info.json", "draft_content.json"),
                        default="draft_info.json", help="Use the filename expected by the target Jianying version")
    args = parser.parse_args()
    if not args.check_only and (args.drafts_root is None or args.name is None):
        parser.error("--drafts-root and --name are required to write a draft")
    try:
        summary = load_edit(args.plan)
        if not args.check_only:
            root = args.drafts_root.resolve(strict=True)
            if not root.is_dir():
                raise ValueError("The draft root must be an existing directory.")
            summary = build_draft(summary, root, args.name, args.copy_source, args.content_file)
    except (ImportError, PackageNotFoundError) as exc:
        raise SystemExit(f"Install pyJianYingDraft=={DRAFT_VERSION} in this Python. {exc}") from exc
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise SystemExit(f"Draft creation failed: {exc}") from exc
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
