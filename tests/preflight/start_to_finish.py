"""Before a version is packed or handed over: press Start as the page does, on a real server with real footage and a
stand-in for the AI's program, and follow it until the film is made; then hand the film back for a change.

    python tests/preflight/start_to_finish.py <the program folder> [a new folder to work in]

It uses the program folder it is given (src and apps/web/dist), so an unpacked app is tried as it will run."""

import http.client
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from clipen.trial import TRIAL  # noqa: E402 - of the program under test

SERVE = """
import sys
from pathlib import Path
from clipen.controller import LocalSessionAuthority, ProviderState, ProviderStatus
from clipen.controller.server import ServerPaths, run_server
from clipen.workspace import prepare_workspace
root, work = Path(sys.argv[1]), Path(sys.argv[2])
data = work / "data"
(data / "provider-attempts").mkdir(parents=True, exist_ok=True)
run_server(
    ServerPaths(static_root=root / "apps/web/dist", attempt_root=data / "provider-attempts",
                projects_root=prepare_workspace(work / "workspace").projects_root, instance_root=data,
                asr_requirements=root / "requirements/asr-runtime.txt"),
    ProviderStatus("Antigravity", ProviderState.READY, "ok", "antigravity"),
    LocalSessionAuthority(), browser_open=lambda url: print("URL", url, flush=True) or True)
"""


FILM = """<film size="1920x1080" fps="30">
<style>.t{position:absolute;left:10%;top:35%;font:900 220px "Noto Sans TC";color:#fff;animation:in .4s both}
@keyframes in{from{transform:translateY(80px);opacity:0}}</style>
<shot name="a" clip="c1" from="1" seconds="2" camera="zoom: 1 -> 1.1" sound="1"><layer name="word"><div class="t">出發</div></layer></shot>
<shot name="b" clip="c2" from="2" seconds="1.5"/>
</film>"""
SCRIPT = {
    "new": [
        ["see_footage", {}],
        ["look_closer", {"places": [{"clip": "c1", "from": 1, "to": 3}]}],
        ["write_film", {"film": FILM, "look": False}],
        ["change_film", {"changes": [{"find": "出發", "replace": "出發囉"}]}],
        ["hand_over", {"says": "先出發，再到下一站。", "missing": []}],
    ],
    "change": [
        ["change_film", {"changes": []}],
        ["change_film", {"changes": [{"find": 'seconds="2"', "replace": 'seconds="1.5"'}]}],
        ["hand_over", {"says": "第一顆短了半秒。", "missing": []}],
    ],
}


def watched(page, project_id, file, seconds):
    """The film as the page plays it: whether it is there, as long as it should be, in full size and with its sound."""
    end, preview = time.monotonic() + 240, None
    while time.monotonic() < end:
        preview = (page.send("GET", f"/api/projects/{project_id}/edit-agent")["production"] or {}).get("preview")
        if preview and not preview.get("stale") and preview["state"] in {"succeeded", "failed"}:
            break
        time.sleep(0.5)
    if not preview or preview["state"] != "succeeded":
        return [f"no preview: {preview}"]
    file.write_bytes(page.bytes(preview["media_url"]))
    told = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(file)], capture_output=True, check=True
        ).stdout
    )
    video = next(s for s in told["streams"] if s["codec_type"] == "video")
    print("film:", video["width"], video["height"], told["format"]["duration"], [s["codec_type"] for s in told["streams"]])
    good = (video["width"], video["height"]) == (1920, 1080) and abs(float(told["format"]["duration"]) - seconds) < 0.1
    return [] if good and len(told["streams"]) == 2 else ["the film that plays"]


def footage(folder):
    folder.mkdir()
    for n in range(3):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d=8,hue=h={n * 90}"]
            + ["-f", "lavfi", "-i", f"sine=frequency={220 + n * 60}:duration=8", "-c:v", "libx264", "-g", "30"]
            + ["-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(folder / f"clip{n}.mp4")],
            check=True,
        )


def project(work):
    """A project whose footage was checked, as the pages before Start leave it."""
    from clipen.media import InventoryCoordinator, InventoryRepository
    from clipen.projects import DirectoryReference, DirectoryRole, ProjectRepository
    from clipen.workspace import prepare_workspace

    projects = ProjectRepository(prepare_workspace(work / "workspace").projects_root)
    folder = work / "footage"
    info = folder.stat()
    made = projects.create_project(str(uuid.uuid4()), "開始到完成")
    made = projects.set_directory(
        made.project_id,
        str(uuid.uuid4()),
        "a" * 64,
        made.revision,
        DirectoryReference(
            DirectoryRole.SOURCE,
            str(folder),
            str(folder),
            folder.name,
            info.st_dev,
            info.st_ino,
            "2026-01-01T00:00:00+00:00",
        ),
    )
    inventories = InventoryRepository(projects)
    coordinator = InventoryCoordinator(inventories)
    run = coordinator.start(made.project_id, str(uuid.uuid4()), made.revision)
    while inventories.get_run(made.project_id, run.run_id).state.value not in ("succeeded", "failed"):
        time.sleep(0.1)
    coordinator.close()
    heard(projects, made.project_id)
    return made.project_id


def heard(projects, project_id):
    """What listening in the background leaves beside each clip; the speech model itself is not on this computer."""
    from clipen.editing import source_cards

    with projects.connect(project_id) as db:
        streams = db.execute("SELECT version_id, stream_index FROM media_streams WHERE kind='video'").fetchall()
    folder = source_cards.folder(projects, project_id)
    folder.mkdir(parents=True, exist_ok=True)
    for n, row in enumerate(streams):
        card = folder / (source_cards.name(row["version_id"], row["stream_index"]) + ".speech-auto.json")
        line = [2, 4, ["いただきます", "電車來了", "We made it"][n % 3], n == 1, ["ja", "zh", "en"][n % 3]]
        card.write_text(json.dumps({"segments": [line]}, ensure_ascii=False), encoding="utf-8")


class Page:
    """What the page in the browser sends."""

    def __init__(self, url):
        self.host = url.split("//")[1].strip("/")
        self.origin, self.cookie, self.csrf = f"http://{self.host}", None, None
        self.send("POST", "/api/session/connect", {})
        self.csrf = self.send("GET", "/api/status")["session"]["csrf_token"]

    def bytes(self, path):
        connection = http.client.HTTPConnection(self.host, timeout=60)
        connection.request("GET", path, None, {"Sec-Fetch-Site": "same-origin", "Cookie": self.cookie})
        return connection.getresponse().read()

    def send(self, method, path, body=None, tries=40, refused=False):
        connection = http.client.HTTPConnection(self.host, timeout=60)
        headers = {"Origin": self.origin, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
        headers |= {"Cookie": self.cookie} if self.cookie else {}
        headers |= {"X-Clipen-CSRF": self.csrf} if self.csrf else {}
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        answer = connection.getresponse()
        if cookie := answer.getheader("Set-Cookie"):
            self.cookie = cookie.split(";")[0]
        value = json.loads(answer.read() or b"{}")
        if (value.get("error") or {}).get("code") == "edit_agent_busy" and tries:
            time.sleep(0.5)  # The film is done a moment before the AI's program has closed.
            return self.send(method, path, body, tries - 1, refused)
        if answer.status >= 400 and not refused:
            raise SystemExit(f"{method} {path}: {answer.status} {json.dumps(value, ensure_ascii=False)}")
        return value


def followed(page, project_id, log, turn, seconds=480):
    """The run once the AI's program was started for this turn and is no longer at work."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        run = page.send("GET", f"/api/projects/{project_id}/edit-agent")["latest_run"]
        begun = log.read_text().count("started ") if log.is_file() else 0
        if run and run["state"] not in {"queued", "running"} and (begun >= turn or run["state"] != "succeeded"):
            return run
        time.sleep(0.5)
    raise SystemExit("the run never ended")


def renewed_skills():
    """A Skill update as the person hands it over: the one named in CLIPEN_PREFLIGHT_SKILLS, or one made here."""
    from clipen.skills import updates

    if given := os.environ.get("CLIPEN_PREFLIGHT_SKILLS"):
        return Path(given).read_text(encoding="utf-8")
    path = "editing-skills/place-words/SKILL.md"
    text = updates.built_in()[path] + "\n出廠前試一次更新檔。\n"
    version = updates.built_in_version() + ".1"
    return updates.build({path: text}, name="出廠測試", version=version, notes="試一次")


def film_skills(work, run_id):
    """The Skills one film holds, as its AI reads them."""
    import sqlite3

    for path in (work / "workspace").rglob("project.sqlite3"):
        with sqlite3.connect(path) as db:
            if row := db.execute("SELECT skill_json FROM production_sessions WHERE run_id=?", (run_id,)).fetchone():
                return json.loads(row[0])
    raise SystemExit("the film's Skills were not found")


def main():
    work = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp(prefix="clipen-preflight-"))
    work.mkdir(parents=True, exist_ok=True)
    (work / "workspace").mkdir()
    footage(work / "footage")
    project_id = project(work)
    programs, log = work / "programs", work / "ai.log"
    programs.mkdir()
    others = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and not Path(p, "clipen").is_dir()]
    environment = {
        **os.environ,
        "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
        # Only the Clipen under test; whatever else the caller needs stays.
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), *others]),
    }
    # Clipen gives an AI's program little of its own surroundings, and an installed Clipen needs none of them.
    kept = {k: v for k, v in environment.items() if k in {"PYTHONPATH", "DISPLAY", "LD_LIBRARY_PATH"} or k.startswith("CLIPEN_")}
    kept["CLIPEN_PREFLIGHT_LOG"] = str(log)
    kept["CLIPEN_FILM_SCRIPT"] = str(work / "script.json")
    (work / "script.json").write_text(json.dumps(SCRIPT, ensure_ascii=False), encoding="utf-8")
    exports = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in kept.items())
    agy = programs / "agy"
    agy.write_text(
        f'#!/bin/sh\n{exports}exec {shlex.quote(sys.executable)} {shlex.quote(str(HERE / "fake_film_ai.py"))} "$@"\n'
    )
    agy.chmod(0o755)
    said = (work / "server.log").open("w+")
    # The app's own server stops when the app that started it closes this pipe.
    server = subprocess.Popen(
        [sys.executable, "-c", SERVE, str(ROOT), str(work)],
        env=environment,
        stdout=said,
        stderr=said,
        stdin=subprocess.PIPE,
    )
    bad = []
    try:
        for _ in range(200):
            time.sleep(0.1)
            url = next(
                (l.split()[1] for l in (work / "server.log").read_text().splitlines() if l.startswith("URL ")), None
            )
            if url:
                break
        else:
            raise SystemExit("the server never opened its page:\n" + (work / "server.log").read_text())
        page = Page(url)
        # A small file renews the built-in Skills; the film keeps them although they are taken off while it is made.
        update = renewed_skills()
        renewed = json.loads(update)["files"]
        applied = page.send("POST", "/api/production/skill-version", json.loads(update), refused=not TRIAL)
        if TRIAL:
            bad += [] if applied["using"] == "update" else ["skill update"]
        else:  # A Clipen that is out takes none.
            bad += [] if (applied.get("error") or {}).get("code") == "only_in_a_trial" else ["skill update taken"]
        page.send(
            "POST",
            f"/api/projects/{project_id}/production/commands/start",
            {
                "request_id": str(uuid.uuid4()),
                "consent": True,
                "skill_id": "clipen-basic",
                "intent": "剪一支測試片",
                "target_duration_seconds": 15,
                "no_music": True,
            },
        )
        if TRIAL:
            back = page.send("POST", "/api/production/skill-version/commands/use", {"which": "built_in"})
            bad += [] if back["using"] == "built_in" else ["skill update taken off"]
        made = followed(page, project_id, log, 1)
        print("start:", made["state"], made["error_code"])
        bad += ["start"] if made["state"] != "succeeded" else []
        # Who looks at the bare cut is a second start of the AI's program, by Clipen's own hand.
        bad += [] if "looked at the bare cut" in log.read_text() else ["second look"]
        bad += watched(page, project_id, work / "film.mp4", 3.5)
        if not bad:
            current = page.send("GET", f"/api/projects/{project_id}/production/{made['run_id']}/workbench")
            print("Skills of the film:", current["skills"])
            bad += [] if (current["skills"] or {}).get("update") == (applied["update"]["name"] if TRIAL else None) else ["film's skills"]
            page.send(
                "POST",
                f"/api/projects/{project_id}/production/{made['run_id']}/workbench/refine",
                {
                    "request_id": str(uuid.uuid4()),
                    "expected_revision_id": current["revision"]["revision_id"],
                    "instruction": "第一顆鏡頭短一點",
                    "consent": True,
                },
            )
            changed = followed(page, project_id, log, 2)
            print("change:", changed["state"], changed["error_code"])
            bad += ["change"] if changed["state"] != "succeeded" else []
            bad += watched(page, project_id, work / "changed.mp4", 3)
            held = film_skills(work, made["run_id"])["resources"]
            bad += (
                [] if all((held[path] == text) is TRIAL for path, text in renewed.items()) else ["film's skills after the change"]
            )
    finally:
        server.terminate()
        server.wait(20)
    errors = work / "data" / "logs" / "server-errors.log"
    if errors.is_file() and errors.read_text().strip():
        print("Clipen's own errors:\n" + errors.read_text()[-4000:])
        bad.append("errors")
    print((log.read_text() if log.is_file() else "the AI's program was never started")[-6000:])
    print("FAILED: " + ", ".join(bad) if bad else "PASSED: start and change both went through", "|", work)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
