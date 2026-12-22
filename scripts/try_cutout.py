"""Try local cutout on this computer: prepare the model, lift the middle of one frame out, then follow it.

Usage: python scripts/try_cutout.py <video> <seconds> <output folder> [--frames N] [--box x0,y0,x1,y1]

Run with Clipen's own Python and PYTHONPATH=src. It installs the cutout model into Clipen's data folder as
Clipen would (or reuses it), writes the frames and cutouts into the output folder and prints how long each
step took and whether the graphics card or the processor did the work. Nothing is uploaded.
"""

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("video")
    parser.add_argument("seconds", type=float)
    parser.add_argument("output")
    parser.add_argument("--frames", type=int, default=30)
    parser.add_argument("--box", default="0.3,0.15,0.7,0.95")
    args = parser.parse_args()

    from clipen import places
    from clipen.editing import cutout
    from clipen.editing.cutout_setup import install_runtime, root_for, verified_runtime

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    data_root = places.data_root()
    print(f"model build: {cutout.backend()}; installs into {root_for(data_root)}")

    started = time.monotonic()
    last = [0.0]

    def progress(value):
        if time.monotonic() - last[0] > 5:
            last[0] = time.monotonic()
            print(f"  setup: {json.dumps(value)}")

    result = install_runtime(data_root, threading.Event(), progress)
    print(f"setup: {result} in {time.monotonic() - started:.1f} s")
    python, model = verified_runtime(root_for(data_root))

    frames = output / "frames"
    frames.mkdir(exist_ok=True)
    started = time.monotonic()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(args.seconds), "-i", args.video, "-frames:v", str(args.frames),
         str(frames / "%03d.png")],
        check=True,
    )
    pictures = sorted(frames.glob("*.png"))
    print(f"frames: {len(pictures)} in {time.monotonic() - started:.1f} s, size {_size(pictures[0])}")
    box = [float(value) for value in args.box.split(",")]

    worker = Path(cutout.__file__).with_name("cutout_worker.py")
    for name, files in (
        ("one frame", {"picture": str(pictures[0]), "output": str(output / "single.png")}),
        (
            f"follow {len(pictures)} frames",
            {"pictures": [str(p) for p in pictures], "outputs": [str(output / f"follow-{p.stem}.webp") for p in pictures]},
        ),
    ):
        request = output / "request.json"
        report = output / "report.json"
        request.write_text(
            json.dumps({"model": str(model), "backend": cutout.backend(), **files, "box": box, "report": str(report)}),
            encoding="utf-8",
        )
        started = time.monotonic()
        run = subprocess.run([str(python), "-X", "utf8", str(worker), str(request)], capture_output=True, text=True)
        took = time.monotonic() - started
        print(f"{name}: exit {run.returncode} in {took:.1f} s")
        for line in (run.stderr or "").strip().splitlines()[-8:]:
            print(f"  {line}")
        if run.returncode == 0:
            found = json.loads(report.read_text(encoding="utf-8"))
            found = found if isinstance(found, list) else [found]
            lost = sum(1 for frame in found if not frame.get("bbox"))
            print(f"  score {found[0].get('score')}, coverage {found[0].get('coverage')}, frames lost {lost}")
            if len(found) > 1:
                # Each frame, to compare with the same run on a Mac: how sure the model was and how much it kept.
                for number, frame in enumerate(found, 1):
                    print(f"  frame {number:3d}: score {frame.get('score')}, coverage {frame.get('coverage')}, bbox {frame.get('bbox')}")
    print(f"cutouts written to {output}")
    return 0


def _size(path: Path) -> str:
    from PIL import Image

    with Image.open(path) as picture:
        return f"{picture.size[0]}x{picture.size[1]}"


if __name__ == "__main__":
    sys.exit(main())
