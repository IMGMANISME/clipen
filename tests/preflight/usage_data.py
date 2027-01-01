"""Before a version is packed: usage data from Start to the charts, against V1 to V14 of its written rules. Real servers, real films from a
stand-in for the AI's program, and the program that receives the records, all on this computer. No AI, no quota, nothing leaves it.

    python tests/preflight/usage_data.py <the program folder> [a new folder to work in]

The program is copied first, because the copy is given an address to send to; the one handed in is left as it is. Several computers are
played at once. What was found is printed, and kept as results.json in the working folder. It needs Node 22 or later for the receiving end."""

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

GIVEN = Path(sys.argv[1]).resolve()
WORK = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(tempfile.mkdtemp(prefix="clipen-usage-"))
PROGRAM, HERE, ZONE = WORK / "program", Path(__file__).resolve().parent, "Asia/Taipei"
# Nobody else has these words: found anywhere in what was sent, they got out.
PLANTED = {
    "request": "暗語甲要求", "change": "暗語乙修改", "note": "暗語丙注記", "caption": "暗語丁字幕", "layer": "暗語戊片名", "says": "暗語己回覆", "missing": "暗語庚沒做", "file": "暗語辛檔名",
    "project": "暗語壬作品", "error": "暗語癸錯誤", "folder": "SECRETFOLDER", "mail": "secret.person@example.com", "style": "secretclassname",
}  # fmt: skip
results, _printing = {}, threading.Lock()


def found(rule, what, good, **evidence):
    with _printing:
        results.setdefault(rule, []).append({"what": what, "good": bool(good), **evidence})
        print("ok  " if good else "BAD ", rule, what, json.dumps(evidence, ensure_ascii=False) if evidence else "", flush=True)
    return good


def copied():
    for part in ("src", "apps/web/dist", "requirements"):
        shutil.copytree(GIVEN / part, PROGRAM / part, ignore=shutil.ignore_patterns("__pycache__"))
    sys.argv = [sys.argv[0], str(PROGRAM), str(WORK / "x")]
    sys.path.insert(0, str(HERE))
    global film
    import start_to_finish as film


class Relay:
    """The real receiving end on a database of its own, and what can be made to go wrong with it."""

    def __init__(self, name, **more):
        self.file = WORK / f"{name}.sqlite3"
        self.process = subprocess.Popen(["node", "--no-warnings", str(GIVEN / "relay/tests/serve.mjs"), str(self.file), json.dumps({"MOST_EACH": 100_000, "MOST_A_DAY": 100_000, **more})], stdout=subprocess.PIPE, text=True)
        self.address = self.process.stdout.readline().strip()
        self.destination = {"url": self.address, "notice": 1, "name": "this computer", "contact": ""}

    def ask(self, what):
        with urlopen(self.address.rsplit("/", 1)[0] + "/" + what, timeout=30) as answer:
            return answer.read().decode()

    def rows(self, sql, *values):
        with sqlite3.connect(f"{self.file.as_uri()}?mode=ro", uri=True, timeout=10) as db:
            return db.execute(sql, values).fetchall()

    def records(self, install=None):
        return [{"install": i, "id": d, "seq": s, "kind": k, "day": y, **json.loads(b)} for i, d, s, k, y, b in self.rows("SELECT install,id,seq,kind,day,body FROM records ORDER BY n") if install in (None, i)]

    def bodies(self):
        return json.loads(self.ask("bodies"))

    def close(self):
        self.process.kill()
        self.process.wait()


class Computer:
    """A Clipen of its own with a project, a page open on it, and a stand-in for the AI's program that does as it is told."""

    def __init__(self, name, relay):
        self.name, self.relay, self.work, self.turn = name, relay, WORK / f"{name}-{PLANTED['folder']}", 0
        self.program = self.work / "program"
        self.work.mkdir()
        # The same program for all but where it sends to.
        shutil.copytree(PROGRAM / "src", self.program / "src")
        (self.program / "src/clipen/usage_destination.json").write_text(json.dumps(relay.destination), encoding="utf-8")
        for part in ("apps", "requirements"):
            (self.program / part).symlink_to(PROGRAM / part)
        (self.work / "workspace").mkdir()
        shutil.copytree(WORK / "footage", self.work / "footage")
        self.project = film.project(self.work)
        self.log, self.times, self.script, programs = self.work / "ai.log", self.work / "ai-times.jsonl", self.work / "script.json", self.work / "programs"
        programs.mkdir()
        others = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and not Path(p, "clipen").is_dir()]
        self.environment = {**os.environ, "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}", "PYTHONPATH": os.pathsep.join([str(self.program / "src"), *others])}
        kept = {k: v for k, v in self.environment.items() if k in {"PYTHONPATH", "DISPLAY", "LD_LIBRARY_PATH"} or k.startswith("CLIPEN_")}
        kept |= {"CLIPEN_PREFLIGHT_LOG": str(self.log), "CLIPEN_FILM_SCRIPT": str(self.script), "CLIPEN_FILM_TIMES": str(self.times)}
        exports = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in kept.items())
        (programs / "agy").write_text(f'#!/bin/sh\n{exports}exec {shlex.quote(sys.executable)} {shlex.quote(str(HERE / "fake_film_ai.py"))} "$@"\n')
        (programs / "agy").chmod(0o755)
        self.server, self.place = None, ("zh_TW", ZONE)

    def open(self):
        said = self.work / "server.log"
        said.unlink(missing_ok=True)
        with said.open("w") as out:
            self.server = subprocess.Popen([sys.executable, "-c", film.SERVE, str(self.program), str(self.work)], env={**self.environment, "LC_ALL": f"{self.place[0]}.UTF-8", "TZ": self.place[1]}, stdout=out, stderr=out, stdin=subprocess.PIPE)
        for _ in range(600):
            time.sleep(0.1)
            if url := next((line.split()[1] for line in said.read_text().splitlines() if line.startswith("URL ")), None):
                self.page = film.Page(url)
                return self
        raise SystemExit(f"{self.name} never opened:\n{said.read_text()[-3000:]}")

    def close(self, hard=False):
        if self.server is not None:
            self.server.send_signal(signal.SIGKILL if hard else signal.SIGINT)  # Ctrl+C, as a person closes it.
            self.server.wait(30)
            self.server = None

    @property
    def usage(self):
        return self.page.send("GET", f"/api/system/usage-data?zone={self.place[1]}")

    def choose(self, on=True):
        return self.page.send("POST", "/api/system/commands/usage-data", {"on": on})

    def sent(self, seconds=20):
        """Everything that waits is on the other side: said to be on once more, it goes at once."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.choose()
            time.sleep(0.4)
            if not self.usage["waiting"]:
                return True
        return False

    def kept(self, sql):
        with sqlite3.connect(f"{(self.work / 'data/usage-data/usage.sqlite3').as_uri()}?mode=ro", uri=True, timeout=10) as db:
            return db.execute(sql).fetchall()

    def mine(self):
        return self.relay.records(self.usage["code"])

    def run(self):
        return self.page.send("GET", f"/api/projects/{self.project}/edit-agent")["latest_run"]

    def workbench(self, what="", body=None):
        path = f"/api/projects/{self.project}/production/{self.run()['run_id']}/workbench"
        return self.page.send("GET", path) if body is None else self.page.send("POST", f"{path}/{what}", body)

    def press(self, calls, anew=False):
        """Start, Send or Go on, whichever it is time for. When it was pressed. anew: a film that cannot be gone on with is begun again."""
        self.script.write_text(json.dumps(calls, ensure_ascii=False), encoding="utf-8")
        self.turn += 1
        run, at = self.run(), time.time()
        if run is None or anew:
            asked = {"skill_id": "clipen-basic", "intent": PLANTED["request"], "target_duration_seconds": 15, "no_music": True}
            self.page.send("POST", f"/api/projects/{self.project}/production/commands/start", {"request_id": str(uuid.uuid4()), "consent": True, **asked})
        elif run["state"] == "succeeded":
            now = self.workbench()["revision"]["revision_id"]
            at = time.time()
            self.workbench("refine", {"request_id": str(uuid.uuid4()), "expected_revision_id": now, "instruction": PLANTED["change"], "consent": True})
        else:
            self.page.send("POST", f"/api/projects/{self.project}/production/commands/resume/{run['run_id']}", {"consent": True})
        return at

    def done(self, seconds=150):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            run = self.run()
            if run and run["state"] not in {"queued", "running"}:
                return run
            time.sleep(0.1)
        raise SystemExit(f"{self.name}: the round never ended\n{self.log.read_text()[-1500:]}")

    def at_work(self, seconds=60):
        """The AI's program was started for this turn and has nothing more to do for a while."""
        end, before = time.monotonic() + seconds, self.begun
        while time.monotonic() < end:
            if self.begun > before or self.begun >= self.turn:
                return
            time.sleep(0.05)
        raise SystemExit(f"{self.name}: the AI's program was never started")

    @property
    def begun(self):
        return self.log.read_text().count("started ") if self.log.is_file() else 0

    def calls(self):
        """What the stand-in did in each turn, by its own clock."""
        turns = []
        for line in self.times.read_text().splitlines():
            one = json.loads(line)
            if one["what"] == "began":
                turns.append({"calls": [], "seconds": None, "at": one["at"]})
            elif one["what"] == "ended":
                turns[-1]["seconds"] = one["seconds"]
            else:
                turns[-1]["calls"].append(one)
        return turns


FILM = f"""<film size="1920x1080" fps="30">
<style>.{PLANTED["style"]}{{position:absolute;left:10%;top:35%;font:900 180px "Noto Sans TC";color:#fff}}</style>
<shot name="a" clip="c1" from="1" seconds="0.6" camera="zoom: 1 -> 1.1" sound="1"><layer name="word"><div class="{PLANTED["style"]}">{PLANTED["layer"]}</div></layer></shot>
<join seconds=".2" open="fade"/>
<shot name="b" clip="c2" from="2" seconds="0.5"/>
</film>"""
LOOK, HAND = ["see_footage", {}], ["hand_over", {"says": PLANTED["says"], "missing": [PLANTED["missing"]]}]
longer = lambda n: ["change_film", {"changes": [{"find": f'seconds="{n}"', "replace": f'seconds="{round(n + 0.1, 1)}"'}]}]
WRONG = ["write_film", {"film": FILM.replace("camera=", f'{PLANTED["style"]}="1" camera=')}]
NOT_THERE = ["change_film", {"changes": [{"find": PLANTED["note"], "replace": "x"}]}]
# Five rounds for each of four computers. What has to be counted is read off them below.
ROUNDS = [
    {"new": [LOOK, ["think", {"seconds": 2}], ["look_closer", {"places": [{"clip": "c1", "from": 1, "to": 3}]}], WRONG, ["write_film", {"film": FILM, "look": False}], ["think", {"seconds": 4}], HAND]},
    {"change": [longer(0.6), HAND]},
    {"change": [NOT_THERE, ["think", {"seconds": 3}], NOT_THERE, longer(0.7), longer(0.8), HAND]},
    {"change": [["listen", {"clip": "c1", "from": 1, "to": 3}], ["look_closer", {}], longer(0.9), HAND]},
    {"change": [LOOK, LOOK, longer(1.0), ["think", {"seconds": 1}], HAND]},
]


def number(value):
    return int(value + 0.5)


def counted(computer, export=False):
    """V1: twenty rounds between four of these, each count known and each second within one."""
    computer.open()
    computer.choose()
    pressed, ended = [], []
    for calls in ROUNDS:
        pressed.append(computer.press(calls))
        run = computer.done()
        ended.append(time.time())
        if run["state"] != "succeeded":
            return found("V1", f"{computer.name}: a round did not end well", False, error=run["error_code"])
    film_seconds = 3
    for _ in range(film_seconds * 10):  # The last of it is written down a moment after the film is there.
        if len([r for r in computer.usage["sent"] + computer.usage["waiting"] if '"kind": "film_round"' in r]) == len(ROUNDS):
            break
        time.sleep(0.1)
    computer.sent()
    told, turns = computer.mine(), computer.calls()
    rounds, begun = [r for r in told if r["kind"] == "film_round"], [r for r in told if r["kind"] == "round_started"]
    if not found("V1", f"{computer.name}: every round has its beginning and its end", len(rounds) == len(begun) == len(turns) == len(ROUNDS), rounds=len(rounds), begun=len(begun)):
        return None
    counts, seconds, worst = True, True, {}
    for n, (record, start, turn) in enumerate(zip(rounds, begun, turns)):
        known = {}
        for call in turn["calls"]:
            one = known.setdefault(call["tool"], {"times": 0, "seconds": 0.0, "refused": 0})
            one["times"] += 1
            one["seconds"] += call["seconds"]
            one["refused"] += call["refused"]
        has = {name: {k: one.get(k, 0) for k in ("times", "refused")} for name, one in record["tools"].items()}
        wants = {name: {k: one[k] for k in ("times", "refused")} for name, one in known.items()}
        counts &= has == wants and record["ended"] == "finished" and record["run"] == start["run"] and start["nth"] == n + 1 and start["round"] == ("change" if n else "new_film")
        in_tools = sum(one["seconds"] for one in known.values())
        off = {
            **{f"tools.{name}": record["tools"][name].get("seconds", 0) - one["seconds"] for name, one in known.items() if name in record["tools"]},
            "seconds_tools": record["seconds_tools"] - in_tools,
            "seconds_ai": record["seconds_ai"] - (turn["seconds"] - in_tools),
            "seconds": record["seconds"] - (ended[n] - pressed[n]),
            "to_ai": record["to_ai"] - (turn["at"] - pressed[n]),
        }
        for name, one in off.items():
            worst[name] = max(worst.get(name, 0), abs(one), key=abs)
        seconds &= all(abs(one) <= 1 for one in off.values())
    refused = Counter(call["tool"] for turn in turns for call in turn["calls"] if call["refused"])
    found("V1", f"{computer.name}: every count is right", counts, calls=sum(len(t["calls"]) for t in turns), refused=dict(refused), why=dict(sum((Counter(r.get("refused_for", {})) for r in rounds), Counter())))
    found("V1", f"{computer.name}: every time within a second of the stand-in's own clock", seconds, most_off={k: round(v, 2) for k, v in worst.items()})
    used = next((computer.work / "workspace").rglob("used.json"))
    last = Counter(row["tool"] for row in json.loads(used.read_text(encoding="utf-8")))
    found("V2", f"{computer.name}: the last round is counted as the film's own account has it", last == {k: v["times"] for k, v in rounds[-1]["tools"].items()})
    if export:
        reported(computer)
        by_hand(computer)
        shown(computer)
    return told


def reported(computer):
    """A problem report of this very computer, and its records: neither holds anything the other can be found by."""
    home, records = computer.work / "home", computer.mine()
    (home / "Downloads").mkdir(parents=True)
    made = "import sys, pathlib; from clipen import problem_report; sys.exit(problem_report.write(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), []))"
    done = subprocess.run([sys.executable, "-c", made, str(GIVEN), str(computer.work / "data")], env={**computer.environment, "HOME": str(home)}, capture_output=True, text=True)
    text = "".join(path.read_text(encoding="utf-8") for path in (home / "Downloads").iterdir())
    logs = "".join(path.read_text(encoding="utf-8", errors="replace") for path in (computer.work / "data/logs").rglob("*") if path.is_file())
    state = dict(computer.kept("SELECT name,value FROM state"))
    codes = {json.loads(state["code"]), json.loads(state["key"]), *(one[name] for one in records for name in ("install", "id", "film", "run") if one.get(name))}
    hits = [one for one in codes if one in text or one in logs]
    films = {one["film"] for one in records if one.get("film")}
    runs = {row[0] for row in computer.kept("SELECT film FROM rounds")}
    worked_out = {hashlib.sha256(f"{one}:{run}".encode()).hexdigest()[:12] for one in (*codes - {json.loads(state["key"])}, "") for run in runs}
    found("V6", "no code of the records is in a problem report or a log, and the film's number cannot be worked out from what was sent", done.returncode == 0 and len(text) > 500 and not hits and films and runs and not films & worked_out, looked_for=len(codes), characters=len(text) + len(logs), hits=hits)


def elsewhere(computer):
    """V9 on a real Clipen: in Germany nobody is asked and nothing is written down; somebody who chose at home and goes there is left alone."""
    sent = lambda: len(computer.relay.bodies())
    folder, home, there = computer.work / "data/usage-data", computer.place, ("de_DE", "Europe/Berlin")
    waiting = lambda: computer.kept("SELECT count(*) FROM waiting")[0][0]
    computer.place = there
    computer.open()
    first = computer.usage
    pressed = computer.choose()
    computer.page.send("POST", "/api/system/usage-data/features", {"seen": ["note"], "used": ["undo"]})
    computer.press({"new": [LOOK, ["write_film", {"film": FILM, "look": False}], HAND]})
    run = computer.done()
    time.sleep(1)
    nothing = {"available": False}
    found("V9", "elsewhere the page says nothing, a film is finished, and there is no file and no connection", first == pressed == nothing and run["state"] == "succeeded" and not folder.exists() and not sent(), film=run["state"], connections=sent())
    computer.close()
    computer.place = home
    computer.open()
    asked = computer.usage
    computer.choose()
    computer.press({"change": [longer(0.6), HAND]})
    computer.done()
    computer.sent()
    at_home, before = computer.mine(), sent()
    found("V9", "at home it is told of first, and then collected", asked["available"] and asked["on"] and not asked["told"] and any(one["kind"] == "film_round" for one in at_home), records=len(at_home))
    computer.close()
    # Only the clock says so: the country the computer is set to goes along on a journey.
    computer.place = (home[0], "Europe/Paris")
    computer.open()
    away = computer.usage
    computer.press({"change": [longer(0.7), HAND]})
    run = computer.done()
    time.sleep(2)
    found("V9", "gone elsewhere: nothing more goes, nothing waits, the film is finished, and what was sent can still be deleted", not away["here"] and not away["on"] and away["told"] and away["can_forget"] and run["state"] == "succeeded" and sent() == before and not waiting(), film=run["state"], more=sent() - before, waiting=waiting())
    computer.close()
    computer.place = home
    computer.open()
    back = computer.usage
    computer.press({"change": [longer(0.8), HAND]})
    computer.done()
    computer.sent()
    found("V9", "back home it goes on as it was chosen, and nobody is asked again", back["here"] and back["on"] and back["told"] and len(computer.mine()) > len(at_home), records=len(computer.mine()))


def by_hand(computer):
    """The page's own ways: moving, words, a note, an export, an earlier version. Then a day later."""
    page, now = computer.page, computer.workbench()
    path = f"/api/projects/{computer.project}/production/{computer.run()['run_id']}"
    revision = lambda: computer.workbench()["revision"]["revision_id"]
    word = next(one["id"] for one in now["in_the_picture"] if one["kind"] == "words")
    seen = computer.workbench("element", {"expected_revision_id": revision(), "element": word})
    for style in (None, {"words": {PLANTED["layer"]: PLANTED["layer"] + "字"}}, {"type": {"size": 1.1}}):
        move = {"by": [0 if style else 12, 0], "from": seen["box"][:2], **({"style": style} if style else {})}
        computer.workbench("elements_move", {"expected_revision_id": revision(), "request_id": str(uuid.uuid4()), "moves": {word: move}})
        while (state := computer.workbench("elements_moving", {}))["state"] == "running":
            time.sleep(0.2)
        found("V2", f"changed by hand: {'what it says' if style and 'words' in style else 'how it looks' if style else 'where it stands'}", state["state"] == "done", state=state["state"])
    page.send("POST", f"{path}/workbench/edit", {"tool": "restore_revision", "arguments": {"revision_id": now["revision"]["revision_id"], "summary": "x"}, "expected_revision_id": revision(), "mutation_id": str(uuid.uuid4())})
    clip = next(i for t in now["revision"]["timeline"]["tracks"] if t["kind"] == "video" for i in t["items"])
    note = {"reference_id": str(uuid.uuid4()), "kind": "change", "item_id": clip["item_id"], "start_offset_frames": 0, "duration_frames": 5, "note": PLANTED["note"]}
    computer.workbench("reference", {"expected_revision_id": revision(), "expected_version": 0, "mutation_id": str(uuid.uuid4()), "reference": note})
    computer.workbench("film_export", {"expected_revision_id": revision(), "short_side": 1080, "quality": "high"})
    while (page.send("GET", f"{path}/film-export").get("job") or {}).get("state") == "running":
        time.sleep(0.3)
    from clipen.usage_shapes import FEATURES

    page.send("POST", "/api/system/usage-data/features", {"seen": list(FEATURES[:9]), "used": [*FEATURES[9:], PLANTED["note"]]})
    computer.press({"change": [longer(1.1), HAND]})
    computer.done()
    a_day_later(computer)


def a_day_later(computer):
    """A day is told once it is over: the notes are given yesterday's date while Clipen is closed."""
    computer.close()
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    with sqlite3.connect(computer.work / "data/usage-data/usage.sqlite3") as db:
        db.execute("UPDATE features SET day=?", (yesterday,))
        db.execute("UPDATE errors SET day=?", (yesterday,))
    computer.open()
    for _ in range(50):
        if any('"kind": "feature_day"' in one for one in computer.usage["waiting"] + computer.usage["sent"]):
            break
        time.sleep(0.1)
    computer.sent()


def shown(computer):
    """V12: letter by letter what Clipen keeps as sent is what went. It is not shown in the settings any more, as the person who makes Clipen wants it."""
    raw = "".join(body for what, body in computer.relay.bodies() if what == "records" and computer.usage["code"] in body)
    told = computer.usage["sent"]
    found("V12", "what is kept as sent is what went, letter by letter", told and all(one in raw for one in told), read=len(told))


def endings(computer):
    """V2: every way a round can end, each really brought about; and a tool of Clipen's own that breaks."""
    table = computer.program / "src/clipen/onefilm/table.py"
    text = table.read_text(encoding="utf-8")
    broken = text.replace("    def _listen(self", f"    def _listen(self, *_, **__):\n        raise ValueError({PLANTED['error']!r})\n\n    def _listen_really(self", 1)
    found("V2", "a tool was made to break", broken != text)
    table.write_text(broken, encoding="utf-8")
    computer.open()
    computer.choose()
    wait, says = ["think", {"seconds": 60}], lambda text: {"new": [["end", {"says": f"{text} {PLANTED['error']} {PLANTED['mail']}", "code": 1}]]}
    for text in ("permission denied", "usage limit reached", "not logged in", "network is unreachable"):
        computer.press(says(text), anew=text == "usage limit reached")
        computer.done()
    computer.press({"new": [LOOK, wait]})
    computer.at_work()
    time.sleep(1)
    run = computer.run()["run_id"]
    computer.page.send("POST", f"/api/projects/{computer.project}/edit-agent/{run}/commands/cancel", {})
    computer.done()
    computer.press({"new": [wait]}, anew=True)
    computer.at_work()
    computer.close()
    computer.open()
    computer.press({"new": [LOOK, wait]})
    computer.at_work()
    time.sleep(1)
    computer.close(hard=True)
    computer.open()
    computer.press({"new": [["listen", {"clips": ["c1"]}], ["write_film", {"film": FILM, "look": False}], HAND]})
    computer.done()
    time.sleep(1)
    # An export whose footage went away meanwhile.
    for clip in (computer.work / "footage").iterdir():
        clip.unlink()
    path = f"/api/projects/{computer.project}/production/{computer.run()['run_id']}"
    said = {"expected_revision_id": computer.workbench()["revision"]["revision_id"], "short_side": 720, "quality": "high"}
    computer.page.send("POST", f"{path}/workbench/film_export", said, refused=True)
    while (computer.page.send("GET", f"{path}/film-export").get("job") or {}).get("state") == "running":
        time.sleep(0.2)
    time.sleep(0.5)
    a_day_later(computer)
    told = [(r["ended"], r.get("stopped_at")) for r in computer.mine() if r["kind"] == "film_round"]
    want = ["failed", "usage_limit", "login_lost", "ai_disconnected", "stopped", "closed", "lost", "finished"]
    found("V2", "all eight ways a round can end", [one for one, _ in told] == want, told=told)
    errors = [r for r in computer.mine() if r["kind"] == "error"]
    found("V2", "a tool that broke is told by its kind and its line, and apart from what the AI did wrong", any(r["error"] == "ValueError" and r["places"][-1][0] == "onefilm/table.py" and r["stage"] == "looking" for r in errors) and any(r.get("tools", {}).get("listen", {}).get("broke") == 1 for r in computer.mine() if r["kind"] == "film_round"), errors=[(r["error"], r["places"][-1], r["stage"]) for r in errors if r.get("places")])
    begun = [r for r in computer.mine() if r["kind"] == "round_started"]
    found("V2", "each of them had its beginning", len(begun) == len(want), rounds=dict(Counter(r["round"] for r in begun)))


def closed_every_way(computer):
    """The ways a Clipen started in a terminal comes to its end, with the address not answering: Ctrl+C, the terminal's window closed, ended by
    the system, and killed (as Windows does once the window is closed). What was noted waits for the next time, and arrives once."""
    relay, count, told = computer.relay, lambda: computer.kept("SELECT count(*) FROM waiting")[0][0], {}
    computer.open()
    computer.choose()
    computer.press({"new": [LOOK, ["write_film", {"film": FILM, "look": False}], HAND]})
    computer.done()
    computer.sent()
    os.kill(relay.process.pid, signal.SIGSTOP)
    try:
        for how in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM, signal.SIGKILL):
            computer.press({"change": [["think", {"seconds": 60}], HAND], "new": [["think", {"seconds": 60}], HAND]})
            computer.at_work()
            time.sleep(1)
            before, asked = count(), time.monotonic()
            computer.server.send_signal(how)
            computer.server.wait(30)
            told[how.name] = {"before": before, "after": count(), "seconds": round(time.monotonic() - asked, 1)}
            computer.server = None
            computer.open()
            time.sleep(1)
    finally:
        os.kill(relay.process.pid, signal.SIGCONT)
    computer.sent(60)
    mine = computer.mine()
    ended = [one["ended"] for one in mine if one["kind"] == "film_round"]
    seqs = sorted(one["seq"] for one in mine)
    found("V11", "closed with Ctrl+C, by its terminal's window, by the system and killed: what was noted is kept and arrives once, with nothing missing", all(one["after"] >= one["before"] for one in told.values()) and seqs == list(range(1, len(seqs) + 1)) and ended.count("closed") == 3 and ended.count("lost") == 1, ways=told, ended=ended, records=len(seqs))


def not_asked_yet(computer):
    """V7 before the page was answered, and V8 turned off in the middle of a film."""
    computer.open()
    folder, before = computer.work / "data/usage-data", len(computer.relay.bodies())
    first = computer.usage
    computer.page.send("POST", "/api/system/usage-data/features", {"seen": ["note"], "used": ["undo"]})
    computer.press({"new": [["end", {"says": PLANTED["error"], "code": 1}]]})
    computer.done()
    time.sleep(1)
    found("V7", "a film was begun and failed, and there is no file and no connection", not folder.exists() and len(computer.relay.bodies()) == before and not first["told"], files=0 if not folder.exists() else len(list(folder.iterdir())), connections=len(computer.relay.bodies()) - before)
    computer.choose()
    computer.press({"new": [LOOK, ["think", {"seconds": 5}], ["write_film", {"film": FILM, "look": False}], HAND]})
    computer.at_work()
    time.sleep(1)
    computer.sent()
    asked = len(computer.relay.bodies())
    off = computer.choose(False)
    run = computer.done()
    time.sleep(1.5)
    computer.press({"change": [longer(0.6), HAND]})
    again = computer.done()
    now = computer.usage
    found("V8", "off in the middle: what waited is gone at once, nothing more goes, and the film is finished", not off["waiting"] and not now["waiting"] and len(computer.relay.bodies()) == asked and run["state"] == again["state"] == "succeeded", waiting=len(now["waiting"]), requests_after=len(computer.relay.bodies()) - asked, film=run["state"], change=again["state"])
    # V10, asked while it is off.
    code = now["code"]
    computer.page.send("POST", "/api/system/commands/usage-data/forget", {})
    for _ in range(50):
        if computer.usage["forgot"]:
            break
        time.sleep(0.1)
    found("V10", "deleted while it was off", code and not computer.relay.records(code), left=len(computer.relay.records(code)))


def other_side_broken(computer):
    """V11, and what V5 has to say of an address that is slow or away: a film, a change and an export go on as they were."""
    relay = computer.relay
    computer.open()
    computer.choose()
    states = []
    for how, calls in (("fail/500", {"new": [["write_film", {"film": FILM, "look": False}], HAND]}), ("slow/20000", {"change": [longer(0.6), HAND]})):
        relay.ask(how)
        computer.press(calls)
        states.append(computer.done()["state"])
        computer.choose()
    path = f"/api/projects/{computer.project}/production/{computer.run()['run_id']}"
    computer.workbench("film_export", {"expected_revision_id": computer.workbench()["revision"]["revision_id"], "short_side": 720, "quality": "high"})
    while (job := computer.page.send("GET", f"{path}/film-export").get("job") or {}).get("state") == "running":
        time.sleep(0.2)
    states.append(job.get("state"))
    began = time.monotonic()
    preview = computer.workbench()
    answered = time.monotonic() - began
    waiting = len(computer.usage["waiting"])
    relay.ask("slow/0")
    relay.ask("fail/429")  # The free amount is used up.
    computer.choose()
    time.sleep(0.5)
    still = len(computer.usage["waiting"])
    relay.ask("fail/0")
    arrived = computer.sent()
    found("V11", "errors, no answer and no more allowance: film, change, preview and export as ever, and all of it sent afterwards", states == ["succeeded"] * 3 and preview["revision"] and waiting >= 5 and still == waiting and arrived and len(computer.mine()) >= waiting, states=states, waited=waiting, arrived=len(computer.mine()))
    found("V5", "the page is answered at once while the address does not answer", answered < 1, seconds=round(answered, 2))


# Without a server: the part of Clipen that keeps and sends the records, and the real receiving end.
SENDER = """
import json, sys, time
from pathlib import Path
from clipen import usage_data
usage = usage_data.UsageData(Path(sys.argv[1]), None, json.loads(sys.argv[2]), lambda zone: True)
usage.choose(True)
while (n := usage._state.get("seq", 0)) < int(sys.argv[3]):
    usage._all_or_nothing(lambda db: [usage._note(db, "exported", {"ended": "succeeded", "seconds": k % 600}) for k in range(20)] and None)
    if n % 100 == 80:
        usage.send()
while not usage.send():
    time.sleep(0.02)
print("done", flush=True)
"""


def lossless(relay):
    """V3: a thousand records while answers get lost, the line breaks and the program is killed over and over."""
    import random

    folder, chance, killed = WORK / "lossless", random.Random(3), 0
    relay.ask("lose/6")
    ask = [sys.executable, "-c", SENDER, str(folder), json.dumps(relay.destination), "1000"]
    environment = {**os.environ, "PYTHONPATH": str(PROGRAM / "src")}
    for turn in range(400):
        sender = subprocess.Popen(ask, env=environment, stdout=subprocess.PIPE, text=True)
        if turn < 14:
            time.sleep(0.25 + chance.random() * 0.25)
            if turn % 4 == 1:
                relay.ask("fail/503")
            elif turn % 4 == 2:
                relay.ask("fail/0")
                relay.ask("lose/3")
            if sender.poll() is None:
                sender.kill()
                killed += 1
            sender.wait()
        else:
            relay.ask("fail/0")
            relay.ask("lose/0")
            if sender.wait(60) == 0:
                break
    rows = relay.rows("SELECT id, seq FROM records")
    seqs = sorted(seq for _, seq in rows)
    found("V3", "exactly a thousand arrived, none twice, no number missing", len(rows) == 1000 == len({i for i, _ in rows}) and seqs == list(range(1, 1001)), arrived=len(rows), killed=killed, sent_in_all=sum(json.loads(b)["records"].__len__() for w, b in relay.bodies() if w == "records"))


def in_process(relay, relay_off):
    from unittest.mock import patch

    from clipen import errorlog, usage_consent, usage_data, usage_shapes

    made = lambda name, to: usage_data.UsageData(WORK / name, None, to.destination, lambda zone: True)
    note = lambda usage, n=1: usage._all_or_nothing(lambda db: [usage._note(db, "exported", {"ended": "succeeded", "seconds": k}) for k in range(n)] and None)

    # V4: forty days without a connection.
    away, usage = {**relay.destination, "url": "http://127.0.0.1:9/x"}, None
    usage = usage_data.UsageData(WORK / "away", None, away, lambda zone: True)
    usage.choose(True)
    start = datetime.now(timezone.utc) - timedelta(days=40)
    for day in range(41):
        with patch.object(usage_data, "_now", lambda d=day: start + timedelta(days=d)), patch.object(usage_data, "_today", lambda d=day: (start + timedelta(days=d)).date().isoformat()):
            note(usage, 10)
            if day % 8 == 0:
                usage.send()
            usage._settle()
    kept = [json.loads(one)["seq"] for one in reversed(usage.status()["waiting"])]
    usage.close()
    usage = made("away", relay)
    went = usage.send()
    code = usage.status()["code"]
    arrived = sorted(r["seq"] for r in relay.records(code))
    dropped = relay.rows("SELECT dropped FROM installs WHERE install=?", code)[0][0]
    found("V4", "forty days away: only the oldest go, how many is said rightly, and the rest is sent afterwards", went and kept == arrived == list(range(111, 411)) and dropped == 110, noted=410, dropped=dropped, arrived=len(arrived))

    # V6: plain text forced into every place of every record.
    through = []
    for kind, shape in usage_shapes.SHAPES.items():
        for text in PLANTED.values():
            for value in (text, {text: 3}, {text: {"times": 2}}, {"see_footage": text}, {"see_footage": {text: 1, "times": text}}, {"seen": text}, [text], [[text, 3, text]], [[text, text, text, 1]], [["write_film", text, text, 2]], [["onefilm/table.py", 3, text]]):
                through += [kind] if text in json.dumps(usage_shapes.fitted(kind, {**dict.fromkeys(shape, value), text: 1}), ensure_ascii=False) else []
    found("V6", "plain text forced into every place of every kind of record is left out", not through, places=sum(map(len, usage_shapes.SHAPES.values())), words=len(PLANTED))

    # V7 with an error nobody expected, on a Clipen whose page was not answered.
    quiet = made("quiet", relay)
    quiet.start()
    errorlog.listener = quiet.problem
    try:
        raise ValueError(PLANTED["error"])
    except ValueError as error:
        errorlog.tell(error)
    errorlog.listener = None
    quiet.close()
    found("V7", "an error before the page was answered is not noted either", not (WORK / "quiet").exists())

    # V9
    rows = [("TW", "Asia/Taipei", True), ("US", "America/New_York", True), ("JP", "Asia/Tokyo", True), ("KR", "Asia/Seoul", True), ("SG", "Asia/Singapore", True), ("AU", "Australia/Perth", True), ("TW", "America/New_York", True)]
    rows += [("DE", "Europe/Berlin", False), ("GB", "Europe/London", False), ("CN", "Asia/Shanghai", False), ("CA", "America/New_York", False), ("HK", "Asia/Hong_Kong", False), ("TW", "Europe/Paris", False), ("DE", "Asia/Taipei", False), ("TW", "Asia/Shanghai", False)]
    rows += [(None, None, False), (None, "UTC", False), ("TW", None, False), (None, "Asia/Taipei", False)]
    wrong = [row for row in rows if usage_consent.collected(row[0], row[1]) != row[2]]
    found("V9", "collected where country and time zone are both in the six places, though they lie apart, and nowhere else", not wrong, tried=len(rows))
    wrong = [row for row in rows if row[2] and not usage_consent.starts_on(row[0], row[1])]
    found("V9", "there it starts on", not wrong)

    # V10: online, after new codes, away, and off.
    usage = made("forget", relay_off)
    usage.choose(True)
    codes = []
    for _ in range(3):
        note(usage, 5)
        usage.send()
        codes.append(usage.status()["code"])
        usage.new_code()
    note(usage, 2)
    before = [len(relay_off.records(code)) for code in codes]
    relay_off.ask("fail/503")
    usage.forget()
    first = usage.ask_to_forget()
    usage.choose(False)
    usage.close()
    usage = made("forget", relay_off)
    relay_off.ask("fail/0")
    second = usage.ask_to_forget()
    found("V10", "three codes, asked without a connection, turned off and closed: all of it goes once there is one", before == [5, 5, 5] and not first and second and not any(relay_off.records(code) for code in codes), before=before, after=[len(relay_off.records(code)) for code in codes])
    usage.choose(True)
    note(usage, 4)
    usage.send()
    code = usage.status()["code"]
    usage.forget()
    found("V10", "asked with a connection", usage.ask_to_forget() and not relay_off.records(code))

    # V5, as far as this computer can tell: what noting something costs whoever has something to tell.
    slow = made("slow", relay)
    slow.choose(True)
    slow.start()
    took = []
    for n in range(2000):
        began = time.perf_counter()
        slow.tell(slow._exported, "run", {"seconds": n})
        took.append(time.perf_counter() - began)
    slow.close()
    found("V5", "leaving a note takes no time to speak of", sorted(took)[1980] < 0.001, median_microseconds=round(sorted(took)[1000] * 1e6, 1), slowest_hundredth_microseconds=round(sorted(took)[1980] * 1e6, 1))


def told_and_charts():
    for rule, what, command in (
        ("V13", "RECORDS.md in both languages, the program and the receiving end name the same", [sys.executable, "-m", "unittest", "test_usage_told"]),
        ("V13", "the first page, the app's privacy page and PRIVACY.md say the same, and are true to RECORDS.md", ["node", "--test", "--test-name-pattern=every row", str(GIVEN / "apps/web/tests/usageData.test.mjs")]),
        ("V14", "the charts find the known answers in 1,000 made-up records, and say so under 100 computers", ["node", "--no-warnings", "--test", str(GIVEN / "relay/tests/report.test.mjs")]),
    ):
        done = subprocess.run(command, cwd=GIVEN / "tests/python", env={**os.environ, "PYTHONPATH": str(GIVEN / "src")}, capture_output=True, text=True)
        said = done.stdout + done.stderr
        found(rule, what, done.returncode == 0, tests=int((re.search(r"Ran (\d+) test|# pass (\d+)", said) or [0, 0, 0])[1] or re.search(r"# pass (\d+)", said)[1]))


def everywhere(relays):
    """V6 over all that ever left, and V2: which names and which values really came."""
    from clipen import usage_shapes

    text = "\n".join(body for relay in relays for _, body in relay.bodies())
    private = [*PLANTED.values(), "いただきます", "電車來了", "We made it", "clip0", ".mp4", str(WORK), str(Path.home()), "prj_", "editrun_", "editrev_", ZONE, "Antigravity"]
    hits = [one for one in private if one in text or json.dumps(one)[1:-1] in text]
    found("V6", "none of the planted words, and no file, folder, project or place, in anything that was sent", not hits, looked_for=len(private), characters=len(text), hits=hits)
    clock = re.findall(r"\d\d:\d\d(?::\d\d)?|T\d\d", text)
    found("V6", "no time of day", not clock, hits=clock[:3])
    came = {}
    for relay in relays:
        for record in relay.records():
            for name, value in record.items():
                came.setdefault((record["kind"], name), set()).add(json.dumps(value) if isinstance(value, (dict, list)) else value)
    names = {(kind, name) for kind, shape in usage_shapes.SHAPES.items() for name in shape}
    absent = sorted(f"{kind}.{name}" for kind, name in names - set(came))
    results.setdefault("V2", []).append({"what": "names that really came from the films above", "good": None, "came": len(names) - len(absent), "of": len(names), "absent": absent})
    print("came:", len(names) - len(absent), "of", len(names), "absent:", absent)
    # Every word a place may hold fits in it, and no other does.
    lists = {"ended": usage_shapes.ENDED, "stopped_at": usage_shapes.STAGES}
    good = all(usage_shapes.fitted("film_round", {name: word}) == {name: word} for name, words in lists.items() for word in words)
    good &= all(usage_shapes.fitted("feature_day", {name: {"seen": True, "used": False}}) for name in usage_shapes.FEATURES)
    good &= all(usage_shapes.fitted("film_round", {"refused_for": {why: 1}}) == {"refused_for": {why: 1}} for why in usage_shapes.WHY)
    good &= all(usage_shapes.fitted("film_round", {"joins": {one: 1}}) for one in usage_shapes.OPENS)
    found("V2", "every ending, stage, feature, reason and join has its place", good, words=sum(map(len, lists.values())) + len(usage_shapes.FEATURES) + len(usage_shapes.WHY) + len(usage_shapes.OPENS))


def main():
    began = time.monotonic()
    WORK.mkdir(parents=True, exist_ok=True)
    copied()
    film.footage(WORK / "footage")
    for n, path in enumerate(sorted((WORK / "footage").iterdir())):
        path.rename(path.with_name(f"{PLANTED['file']}-{n}.mp4"))
    relays = {name: Relay(name) for name in ("one", "broken", "lossless", "forgotten", "quiet", "travelled", "closing")}
    computers = [Computer(f"counted-{n}", relays["one"]) for n in range(4)]
    ends, off, broken = Computer("endings", relays["one"]), Computer("off", relays["quiet"]), Computer("broken", relays["broken"])
    abroad = Computer("abroad", relays["travelled"])
    closing = Computer("closing", relays["closing"])
    work = [*((counted, one, one is computers[0]) for one in computers), (endings, ends), (not_asked_yet, off), (other_side_broken, broken), (elsewhere, abroad), (closed_every_way, closing), (lossless, relays["lossless"]), (in_process, relays["one"], relays["forgotten"]), (told_and_charts,)]

    def one(do, *what):
        try:
            do(*what)
        except BaseException:  # noqa: BLE001 - told below, and the others go on
            found("-", f"{do.__name__} {getattr(what[0], 'name', '') if what else ''}", False, error=traceback.format_exc().replace("^", "").replace("~", "")[-900:])

    try:
        with ThreadPoolExecutor(len(work)) as pool:
            list(pool.map(lambda each: one(*each), work))
        one(everywhere, list(relays.values()))
        charts = json.loads(relays["one"].ask("sums"))
        found("V14", "the charts can be drawn from what these films sent", charts["computers"] >= 5 and charts["times"], computers=charts["computers"], rounds=charts["rounds"])
    finally:
        for each in [*computers, ends, off, broken, abroad, closing]:
            each.close()
        for relay in relays.values():
            relay.close()
    bad = [(rule, one["what"]) for rule, all_ in results.items() for one in all_ if one["good"] is False]
    missing = [f"V{n}" for n in range(1, 15) if f"V{n}" not in results]
    (WORK / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{'FAILED' if bad or missing else 'PASSED'} in {time.monotonic() - began:.0f} s", bad or "", missing or "", "|", WORK)
    return 1 if bad or missing else 0


if __name__ == "__main__":
    sys.exit(main())
