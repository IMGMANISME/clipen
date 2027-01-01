"""Whether usage data slows a film down (V5), on the computer it is run on: the same kind of film again and again by a stand-in for the AI's
program, with usage data off and on in turn, sent to this computer alone. No AI, no quota, and nothing of the Clipen that is installed here is
changed: it works in a new folder of its own, which is removed afterwards.

    python tests/preflight/usage_speed.py <the program folder> [films each way]"""

import json
import os
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GIVEN, EACH = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 10
HERE, WORK = Path(__file__).resolve().parent, Path(tempfile.mkdtemp(prefix="clipen-speed-"))
sys.path[:0] = [str(GIVEN / "src"), str(HERE)]
sys.argv = [sys.argv[0], str(GIVEN), str(WORK / "x")]
import start_to_finish as film  # noqa: E402

from clipen import own_ffmpeg  # noqa: E402

# With the Python of an installed Clipen, that Clipen's own ffmpeg.
os.environ.update(own_ffmpeg.on_path(Path(sys.prefix).parents[1], os.environ))

# The stand-in may be anywhere, and there is no footage of anybody's to guard from it.
SERVE = "from clipen.providers import footage_guard\nfootage_guard.holds, footage_guard.around = lambda *_: None, lambda _, command: tuple(command)\n" + film.SERVE
got, slow = [], threading.Event()


class Other(BaseHTTPRequestHandler):
    """The other side: says it has all it is sent. While `slow` is set it takes its time."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if slow.is_set():
            time.sleep(20)
        got.extend(body.get("records", ()))
        said = json.dumps({"received": [one["id"] for one in body.get("records", ())], "refused": []}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        try:
            self.wfile.write(said)
        except OSError:
            pass

    def log_message(self, *_):
        pass


def written(n):
    """A film no two of which are alike, so that nothing made before is used again, and as much work each."""
    shots = "".join(f'<shot name="s{k}" clip="c{k % 3 + 1}" from="{0.2 + n * 0.0334 + k * 0.7:.4f}" seconds="1.2" camera="zoom: 1 -> 1.1" sound="1"/>' for k in range(4))
    text = f'<film size="1920x1080" fps="30">{shots}</film>'
    return [["see_footage", {}], ["write_film", {"film": text, "look": False}], ["hand_over", {"says": "ok", "missing": []}]]


def main():
    other = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    program, programs, script = WORK / "program", WORK / "programs", WORK / "script.json"
    for part in ("src", "apps/web/dist", "requirements"):
        shutil.copytree(GIVEN / part, program / part, ignore=shutil.ignore_patterns("__pycache__"))
    (program / "src/clipen/usage_destination.json").write_text(json.dumps({"url": f"http://127.0.0.1:{other.server_port}/x", "notice": 1, "name": "this computer", "contact": ""}), encoding="utf-8")
    (WORK / "workspace").mkdir()
    programs.mkdir()
    film.footage(WORK / "footage")
    project = film.project(WORK)
    environment = {**os.environ, "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}", "PYTHONPATH": str(program / "src")}
    kept = {"PYTHONPATH": environment["PYTHONPATH"], "CLIPEN_FILM_SCRIPT": str(script), **{k: v for k, v in os.environ.items() if k in ("DISPLAY", "LD_LIBRARY_PATH") or k == "CLIPEN_FILM_PAINTER"}}
    (programs / "agy").write_text("#!/bin/sh\n" + "".join(f"export {k}={shlex.quote(v)}\n" for k, v in kept.items()) + f'exec {shlex.quote(sys.executable)} {shlex.quote(str(HERE / "fake_film_ai.py"))} "$@"\n', encoding="utf-8")
    (programs / "agy").chmod(0o755)
    log = WORK / "server.log"
    with log.open("w") as out:
        server = subprocess.Popen([sys.executable, "-c", SERVE, str(program), str(WORK)], env=environment, stdout=out, stderr=out, stdin=subprocess.PIPE)
    try:
        for _ in range(600):
            time.sleep(0.1)
            if url := next((line.split()[1] for line in log.read_text().splitlines() if line.startswith("URL ")), None):
                break
        else:
            raise SystemExit("Clipen 沒有打開。\n" + log.read_text()[-1500:])
        page = film.Page(url)
        usage = lambda on: page.send("POST", "/api/system/commands/usage-data", {"on": on})
        if not usage(True).get("on"):
            raise SystemExit("這台電腦的地區或時區不在 6 個地方裡，或看不出來，所以不會收，沒得比。")
        run = lambda: page.send("GET", f"/api/projects/{project}/edit-agent")["latest_run"]

        def once(n, on):
            usage(on)
            script.write_text(json.dumps(written(n)), encoding="utf-8")
            # Being switched is no part of a film: what that starts is over before the clock does.
            time.sleep(2)
            before, seen = (run() or {}).get("run_id"), len(got)
            began = time.perf_counter()
            page.send("POST", f"/api/projects/{project}/production/commands/start", {"request_id": str(uuid.uuid4()), "consent": True, "skill_id": "clipen-basic", "intent": "x", "target_duration_seconds": 15, "no_music": True})
            while time.perf_counter() - began < 300:
                now = run()
                if now and now["run_id"] != before and now["state"] not in ("queued", "running"):
                    if now["state"] != "succeeded":
                        break
                    took = time.perf_counter() - began
                    if on and not slow.is_set():
                        # Turning it off throws away what has not gone yet, so that waits here, after the film's own time.
                        usage(True)
                        for _ in range(100):
                            if any(one["kind"] == "film_round" for one in got[seen:]):
                                break
                            time.sleep(0.1)
                    return took
                time.sleep(0.01)
            raise SystemExit("替身剪的片沒有剪完。\n" + log.read_text()[-1500:])

        times, n = {False: [], True: [], "slow": []}, 2
        print("先熱身兩支，不算。", flush=True)
        for k in range(2):
            once(k, bool(k))

        def both(rounds):
            nonlocal n
            for k in range(rounds):
                for on in ((False, True) if k % 2 else (True, False)):
                    times[on].append(once(n, on))
                    n += 1
                print(f"第 {len(times[True])} 組：關 {times[False][-1]:.2f} 秒，開 {times[True][-1]:.2f} 秒", flush=True)

        middle = statistics.median
        apart = lambda: (middle(times[True]) / middle(times[False]) - 1) * 100
        # How far apart two halves of the same thing are: less than that nobody can tell from this computer's own ups and downs.
        own = lambda: abs(middle(times[False][::2]) / middle(times[False][1::2]) - 1) * 100
        both(EACH)
        if apart() >= 1:
            print("差超過 1%，再多跑一輪確定。", flush=True)
            both(EACH)
        slow.set()
        for _ in range(3):
            times["slow"].append(once(n, True))
            n += 1
        late = (middle(times["slow"]) / middle(times[False]) - 1) * 100
        rounds = sum(one["kind"] == "film_round" for one in got)
        print(f"\n關著：中間值 {middle(times[False]):.2f} 秒（{len(times[False])} 支）\n開著：中間值 {middle(times[True]):.2f} 秒（{len(times[True])} 支），差 {apart():+.1f}%\n收件很慢時：中間值 {middle(times['slow']):.2f} 秒（3 支），差 {late:+.1f}%\n同樣關著，自己跟自己就差 {own():.1f}%\n這段時間真的記到又送出的輪數：{rounds}")
        if rounds < len(times[True]):
            print("結果：不算數，開著的時候沒有每支都記到又送出。")
            return 1
        if apart() < 1:
            print("結果：過。" + ("開著沒有變慢。" if own() < 1 else f"不過這台電腦自己的起伏就有 {own():.1f}%，比這小的差看不出來。"))
            return 0
        print("結果：量不準，電腦自己的起伏就超過 1%。關掉其他程式再跑一次。" if own() >= 1 else "結果：沒過。開著慢了超過 1%。")
        return 1
    finally:
        server.send_signal(signal.SIGINT)
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
