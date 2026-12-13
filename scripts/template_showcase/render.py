"""Render the built-in templates' previews and 8-second samples from showcase.html.

    python scripts/template_showcase/render.py                 # every template, into the skill's assets
    python scripts/template_showcase/render.py --stills <dir>   # a sheet of stills per template, to review

Each template is drawn in headless Chrome at 1920x1080, one frame at a time, then scaled to the
960x540 the gallery shows. The preview is the frame where every part of the design is on screen.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parents[1] / "src" / "clipen" / "skills" / "builtin" / "assets"
TEMPLATES = (
    "travel-vlog",
    "product-unboxing",
    "travel-highlight",
    "food-review",
    "daily-vlog",
    "product-demo",
    "product-review",
    "event-recap",
    "shorts-highlight",
    "travel-program",
    "travel-vfx-reels",
)
FPS, SECONDS, PREVIEW_AT = 30, 8, 6.9


def main():
    stills = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "--stills" else None
    only = [a for a in sys.argv[1:] if a in TEMPLATES] or TEMPLATES
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        for template in only:
            page.goto(f"{(HERE / 'showcase.html').as_uri()}?id={template}")
            page.evaluate("document.fonts.ready.then(() => true)")
            if stills:
                stills.mkdir(parents=True, exist_ok=True)
                for t in (1.2, 3.2, 5.2, PREVIEW_AT):
                    page.evaluate(f"seek({t})")
                    page.screenshot(path=str(stills / f"{template}-{t:.1f}.jpg"), type="jpeg", quality=80)
                continue
            with tempfile.TemporaryDirectory() as folder:
                for n in range(FPS * SECONDS):
                    page.evaluate(f"seek({n / FPS})")
                    page.screenshot(path=f"{folder}/{n:04d}.png")
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{folder}/%04d.png",
                     "-vf", "scale=960:540:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "slow",
                     "-crf", "20", "-movflags", "+faststart", "-t", str(SECONDS), str(ASSETS / f"sample-{template}.mp4")],
                    check=True,
                )
                page.evaluate(f"seek({PREVIEW_AT})")
                page.screenshot(path=f"{folder}/preview.png")
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-i", f"{folder}/preview.png", "-vf", "scale=960:540:flags=lanczos",
                     str(ASSETS / f"style-tpl-{template}.png")],
                    check=True,
                )
            print(template, "done")
        browser.close()


if __name__ == "__main__":
    main()
