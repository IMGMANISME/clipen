"""Try on this Mac what a computer without macOS cannot show: that the browser of the npm version draws, in its own sandbox and with no
way out; that the system keeps Antigravity's program from the person's files; and that the tools under those rules get their pictures.

Usage: python scripts/try_sealed_drawing.py   (with Clipen's own Python and PYTHONPATH=src)

No AI is asked, no footage is touched. It works in a folder of its own, which it takes away again, and leaves one picture on the desktop.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["CLIPEN_PAINTER"] = ""  # As without the app, whichever is open.

CARDS = (
    '<div style="position:absolute;left:60px;top:70px;font:700 72px \'Clipen Iansui\',sans-serif;color:#fff;text-shadow:0 4px 14px #000">字卡 Clipen</div>',
    '<svg viewBox="0 0 640 360" width="640" height="360"><circle cx="190" cy="180" r="90" fill="#e9b44c"/><path d="M60 300C200 100 400 340 600 60" stroke="#fff" stroke-width="8" fill="none"/></svg>',
    '<canvas width="640" height="360"></canvas><script>const c=layer.querySelector("canvas").getContext("2d");frame((t)=>{for(let i=0;i<60;i++){c.fillStyle=`hsl(${i*6} 80% 60%)`;c.beginPath();c.arc(320+Math.cos(i/6+t)*i*4,180+Math.sin(i/6+t)*i*2.6,9,0,7);c.fill()}})</script>',
)
LEAK = """async (address) => {
  const f = document.createElement('iframe'); document.body.append(f);
  for (const C of [window.RTCPeerConnection, f.contentWindow?.RTCPeerConnection]) { if (!C) continue;
    const pc = new C({ iceServers: [{ urls: 'stun:' + address }] }); pc.createDataChannel('x');
    await pc.setLocalDescription(await pc.createOffer()); await new Promise((r) => setTimeout(r, 1500)); pc.close(); }
}"""
FAILED = []


def tell(good, said, why=""):
    if not good:
        FAILED.append(said)
    print(("✓ " if good else "✗ ") + said + (f"\n    {why}" if why and not good else ""), flush=True)
    return good


def film():
    from clipen.onefilm import elements

    layers = "".join(f'<layer name="l{n}">{html}</layer>' for n, html in enumerate(CARDS))
    return elements.read(f'<film size="640x360" fps="10"><shot name="s" clip="c1" seconds="1">{layers}</shot></film>')


def draw(folder):
    """The cards as pictures: [file]."""
    from clipen.onefilm import drawing

    made = film()
    sheets = drawing.Sheets(Path(folder) / "sheets", made, {}, 10, 1)
    places = [sheets.add(layer, (640, 360), 1.0) for layer in made.shots[0].layers]
    sheets.draw({n: [5] for n in range(len(places))})
    return [str(p / "00005.png") for p in places]


def heard(open_page):
    """How many packets a page of this browser gets to a socket of this very computer."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        try:
            line.connect(("192.0.2.1", 9))
            host = line.getsockname()[0]
        except OSError:
            return None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.bind((host, 0))
        line.settimeout(0.1)
        got, over = [], threading.Event()

        def listen():
            while not over.is_set():
                try:
                    got.append(line.recvfrom(4096))
                except OSError:
                    pass

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        try:
            open_page(f"{host}:{line.getsockname()[1]}")
        except Exception as error:  # noqa: BLE001 - a page that is ended for trying reaches nobody either
            if "crash" not in str(error).lower() and "closed" not in str(error).lower():
                raise
        time.sleep(0.3)
        over.set()
        thread.join()
    return len(got)


def the_browser(work, pictures):
    from playwright.sync_api import sync_playwright

    from clipen.onefilm import drawing
    from clipen.painting import browser

    began = time.monotonic()
    pictures.extend(draw(work / "own"))
    tell(all(Path(p).stat().st_size > 1000 for p in pictures), f"畫圖瀏覽器畫得出字卡（{time.monotonic() - began:.1f} 秒）")
    page_html = (drawing.PAGE / "index.html").read_text(encoding="utf-8").replace('<script src="page.js"></script>', "")
    with sync_playwright() as playwright:
        there = browser._browser(playwright, None)
        version = getattr(there, "version", "?")
        started = subprocess.run(["ps", "-axo", "args="], capture_output=True, text=True).stdout
        ours = [row for row in started.splitlines() if "chrome-headless-shell" in row and "ms-playwright" in row]
        tell(bool(ours) and not any("--no-sandbox" in row for row in ours), f"畫圖瀏覽器開著沙盒（Chromium {version}）", f"找到 {len(ours)} 個程式")

        def sealed(address):
            context = browser.sealed(there)
            context.route("**/*", lambda route: route.fulfill(status=200, body=page_html, headers={"content-type": "text/html", **browser.ALONE}))
            page = context.new_page()
            page.goto(f"{browser.ORIGIN}index.html")
            page.evaluate(LEAK, address)

        kept = heard(sealed)
        there.close()
        plain = playwright.chromium.launch(headless=True)
        loose = heard(lambda address: plain.new_context().new_page().evaluate(LEAK, address))
        plain.close()
    if not loose:
        tell(False, "畫圖時連不出去：這台現在測不出來", "沒有鎖的瀏覽器也沒連出去；請確認有連上網路，再試一次")
    else:
        tell(kept == 0, "畫圖時連不出去（沒有鎖的瀏覽器連得出去，這個連不出去）", f"收到 {kept} 個封包")


INSIDE = """
import json, os, sys
sys.path.insert(0, {scripts!r})
import try_sealed_drawing as t
from clipen.onefilm import drawing
from clipen.painting import browser
drawing.ROOM = {room!r}
told = {{"confined": browser._confined()}}
for name, path in {paths!r}.items():
    try: told[name] = "read" if (os.listdir(path) if os.path.isdir(path) else open(path, "rb").read(9)) is not None else ""
    except OSError as error: told[name] = type(error).__name__
try: told["pictures"] = t.draw({film!r})
except Exception as error: told["why"] = str(error)
open({answer!r}, "w").write(json.dumps(told))
"""


def the_guard(work, own):
    from clipen import errorlog, originals
    from clipen.onefilm.outside import Room
    from clipen.providers import footage_guard

    said = []
    errorlog.note = lambda what, error: said.append(f"{what}: {error}")
    footage, private, room_of = work / "footage", work / "private", work / "clipen" / "film"
    for folder in (footage, private, room_of):
        folder.mkdir(parents=True)
    (footage / "a.txt").write_text("footage")
    (private / "b.txt").write_text("private")
    originals.protect(footage)
    originals.own(work / "clipen")
    program = shutil.which("agy") or shutil.which("agy", path=str(Path.home() / ".local/bin"))
    name = "Antigravity" if program else "（這台沒裝 Antigravity，用別的程式代替）"
    command = footage_guard.around("antigravity", (os.path.realpath(program or sys.executable),))
    if not tell("file-read-data" in " ".join(command), f"系統的鎖鎖上了，{name} 開得起來，也找得到登入", "；".join(said)):
        return
    with Room(room_of) as room:
        script, answer = work / "clipen" / "inside.py", work / "clipen" / "answer.json"
        paths = {"footage": str(footage / "a.txt"), "private": str(private / "b.txt"), "home": str(Path.home())}
        script.write_text(INSIDE.format(scripts=str(work / "clipen"), room=room.where, paths=paths, film=str(room_of), answer=str(answer)), encoding="utf-8")
        shutil.copy(__file__, work / "clipen" / "try_sealed_drawing.py")
        done = subprocess.run([*command[:-1], sys.executable, "-X", "utf8", str(script)], capture_output=True, text=True, timeout=200)
        told = json.loads(answer.read_text(encoding="utf-8")) if answer.is_file() else {"why": done.stderr[-400:]}
        tell(told.get("private") not in (None, "read") and told.get("home") not in (None, "read"), "鎖裡面讀不到個人資料夾", str(told))
        tell(told.get("footage") == "read", "鎖裡面讀得到毛片", str(told))
        tell(bool(told.get("confined")), "確定是在鎖裡面試的", str(told))
        if tell(bool(told.get("pictures")), "鎖裡面的預覽圖由外面代畫，畫得出來", told.get("why", "")):
            tell([Path(p).read_bytes() for p in told["pictures"]] == [Path(p).read_bytes() for p in own], "代畫的跟直接畫的一模一樣")


def main():
    import cv2
    import numpy as np

    from clipen import __version__

    print(f"Clipen {__version__}，大約一分鐘。不會用到 AI 額度，也不會碰你的毛片。\n")
    # In the home folder, since that is what the rules are about.
    work = Path(tempfile.mkdtemp(prefix=".clipen-try-", dir=Path.home()))
    pictures = []
    try:
        for part in (lambda: the_browser(work, pictures), lambda: the_guard(work, pictures)):
            try:
                part()
            except Exception as error:  # noqa: BLE001 - the other part is tried all the same
                tell(False, "這一段沒有跑完", re.sub(r"\s+", " ", f"{type(error).__name__}: {error}")[:400])
        if pictures:
            shown = [cv2.imread(p, cv2.IMREAD_UNCHANGED).astype(float) for p in pictures]
            flat = [(p[..., :3] * p[..., 3:] / 255 + 60 * (1 - p[..., 3:] / 255)).astype(np.uint8) for p in shown]
            target = Path.home() / "Desktop" / "Clipen 試畫.png"
            cv2.imencode(".png", np.hstack(flat))[1].tofile(str(target))
            print(f"\n字卡在桌面：{target.name}。請看一下字和圖形有沒有怪怪的。")
            if sys.platform == "darwin":
                subprocess.run(["/usr/bin/open", str(target)])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("\n" + (f"有 {len(FAILED)} 項沒過，請把上面整段貼給 Claude。" if FAILED else "全部通過，請跟 Claude 說「都過了」。"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
