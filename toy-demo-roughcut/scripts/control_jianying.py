"""Open or export a named Jianying draft through its Windows UI Automation controller."""

import argparse
import math
import multiprocessing
import sys
import time
import uuid
from pathlib import Path

from render_edit import publish_new
from write_jianying_draft import project_name


def open_named_draft(controller, name):
    from pyJianYingDraft.jianying_controller import AutomationError, ControlFinder

    controller.switch_to_home()
    title = controller.app.TextControl(
        searchDepth=2,
        Compare=ControlFinder.desc_matcher(f"HomePageDraftTitle:{name}", exact=True),
    )
    if not title.Exists(2):
        raise RuntimeError(f"Draft not found on the Jianying home page: {name}")
    card = title.GetParentControl()
    if card is None:
        raise RuntimeError(f"Unable to open draft: {name}")
    card.Click(simulateMove=False)
    until = time.monotonic() + 20
    while time.monotonic() < until:
        try:
            controller.get_window()
        except AutomationError:
            time.sleep(0.5)
            continue
        if controller.app_status == "edit":
            return
        time.sleep(0.5)
    raise TimeoutError(f"Jianying did not enter its editor for: {name}")


def use_controller(action, name, target, resolution, fps, timeout):
    from pyJianYingDraft import ExportFramerate, ExportResolution, JianyingController

    controller = JianyingController()
    try:
        if action == "open":
            open_named_draft(controller, name)
        else:
            controller.export_draft(
                name,
                str(target),
                resolution=ExportResolution(resolution) if resolution else None,
                framerate=ExportFramerate(f"{fps}fps") if fps else None,
                timeout=timeout,
            )
    finally:
        if controller.app.Exists(0):
            controller.app.SetTopmost(False)


def run_controller(action, name, target, resolution, fps, timeout):
    worker = multiprocessing.get_context("spawn").Process(
        target=use_controller, args=(action, name, target, resolution, fps, timeout)
    )
    worker.start()
    try:
        worker.join(timeout)
        if worker.exitcode is None:
            raise TimeoutError(f"Jianying {action} timed out after {timeout:g}s.")
        if worker.exitcode:
            raise RuntimeError(f"Jianying {action} failed. Check the controller error above.")
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    for action in ("open", "export"):
        command = subcommands.add_parser(action)
        command.add_argument("--name", required=True, help="Exact draft title on the home page")
        command.add_argument("--timeout", type=float)
        if action == "export":
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--res", choices=("480P", "720P", "1080P", "2K", "4K", "8K"))
            command.add_argument("--fps", type=int, choices=(24, 25, 30, 50, 60))
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Jianying UI Automation requires Windows.")
    try:
        name = project_name(args.name)
        timeout = args.timeout
        if timeout is None:
            timeout = 35 if args.action == "open" else 1200
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be a finite positive number.")

        if args.action == "open":
            run_controller("open", name, None, None, None, timeout)
            print(f"Opened draft: {name}")
            return

        target = args.output.absolute()
        if target.suffix.lower() != ".mp4":
            raise ValueError("The output path must end in .mp4.")
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Choose a new output filename: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f".roughcut-{uuid.uuid4().hex}.mp4")
        try:
            run_controller("export", name, staged, args.res, args.fps, timeout)
            if not staged.is_file() or staged.stat().st_size == 0:
                raise RuntimeError("Jianying did not produce the requested export.")
            publish_new(staged, target)
        finally:
            staged.unlink(missing_ok=True)
        print(f"Exported video: {target}")
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(f"{exc} Draft: {args.name}") from exc


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
