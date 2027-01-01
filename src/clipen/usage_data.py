"""What Clipen tells its makers about how it is used, so the next version can be better: where a film takes long or stops, which tool
turns an AI away, which features nobody uses, and whether a first cut was changed again.

Nothing is noted, let alone sent, before the person has read the page that says so and pressed its button; there the switch can be turned
off, and in the settings at any time after. It is told apart from the problem report, which the person sends themselves.

- usage_shapes.py: all that a record may hold. Whatever does not fit is left out.
- usage_consent.py: where any of it is done at all, and whether the switch starts on or off there.
- usage_rounds.py: what a round of a film came to. usage_features.py: what was seen and used.
- usage_destination.json: where it goes. While its address is empty, nothing is noted, nothing leaves this computer and nobody is asked.

Nobody waits for any of it. Whatever has something to tell leaves a note of it and goes on; one thread writes the notes down, another sends
them. Both may fail without anything else in Clipen noticing."""

from __future__ import annotations

import hashlib
import http.client
import json
import queue
import random
import re
import secrets
import shutil
import sqlite3
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from clipen import errorlog, usage_consent

# Raise this when what is collected grows: everyone is told again, and nothing is noted until they have been.
NOTICE = 2
FOLDER = "usage-data"
_LOOK_SECONDS = 60
_WHERE_SECONDS = 10 * 60  # Whether the computer is still where any of this is done. Looked at before every sending as well.
_SEND_SECONDS, _LONGEST_WAIT = 20 * 60, 24 * 3600
_SETTLED = timedelta(minutes=30)  # changes by hand come one after another: told once they have stopped
_WAITING, _SENT, _DAYS = 300, 100, 30
_BATCH = 50
_TIMEOUT = 5


@lru_cache(maxsize=1)
def _built_in_destination() -> dict:
    try:
        value = json.loads(Path(__file__).with_name("usage_destination.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _place(value) -> dict | None:
    """Where the records are kept, as the page tells it: {"notice", "name", "through", "where", "keeps", "deletes", "contact"}.
    It may come from the address itself, so only plain text of a sensible length is taken."""
    text = lambda one, most: isinstance(one, str) and len(one) <= most and one.isprintable()
    if not isinstance(value, dict) or type(value.get("notice")) is not int or value["notice"] < 1:
        return None
    if not text(value.get("name"), 80) or not value["name"]:
        return None
    both = {
        key: {lang: said[lang] for lang in ("zh", "en")}
        for key in ("where", "keeps", "deletes")
        if isinstance(said := value.get(key), dict) and all(text(said.get(lang), 200) for lang in ("zh", "en"))
    }
    if text(through := value.get("through"), 80) and through:
        both["through"] = through
    contact = value.get("contact")
    if not text(contact, 200) or not re.fullmatch(r"https://[\w.-]+(?:/[\w./-]*)?|[\w.+-]+@[\w.-]+", contact):
        contact = ""
    return {"notice": value["notice"], "name": value["name"], **both, "contact": contact}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now() -> datetime:
    return datetime.now(timezone.utc)


_TABLES = """
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS waiting (n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL, day TEXT NOT NULL, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sent (n INTEGER PRIMARY KEY AUTOINCREMENT, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds (film TEXT NOT NULL, project TEXT NOT NULL, press INTEGER NOT NULL, run TEXT NOT NULL, over INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (film, press));
CREATE TABLE IF NOT EXISTS features (day TEXT NOT NULL, name TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, name));
CREATE TABLE IF NOT EXISTS hand (film TEXT PRIMARY KEY, kinds TEXT NOT NULL, last TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS errors (day TEXT NOT NULL, facts TEXT NOT NULL, times INTEGER NOT NULL, PRIMARY KEY (day, facts));
"""
_PROGRAMS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
_NOTES = ("waiting", "rounds", "features", "hand", "errors")


class UsageData:
    """One for a running Clipen. Everything it does may fail without anyone's film noticing."""

    def __init__(self, root: Path, projects: Path | None = None, destination: dict | None = None, where=None) -> None:
        """where: says, given the page's time zone or None, whether usage data is collected where this computer is now."""
        self.folder, self.projects = root / FOLDER, projects
        self.file = self.folder / "usage.sqlite3"
        self.destination = _built_in_destination() if destination is None else destination
        self._guard = threading.RLock()
        self._notes: queue.SimpleQueue = queue.SimpleQueue()
        self._go = threading.Event()  # There is something to send, or it is over.
        self._connection: http.client.HTTPConnection | None = None
        self._database: sqlite3.Connection | None = None
        self._closed, self._threads, self._failures, self._send_at = False, [], 0, 0.0
        self._where, self._zone, self._here, self._looked = where or usage_consent.here, None, None, 0.0
        self._state: dict = {}
        self._state = self._read()

    # Kept on this computer: one file, so that whatever happens in the middle of something, all of it is there or none

    def _read(self) -> dict:
        if not self.file.is_file():
            return self._from_before()
        try:
            return {name: json.loads(value) for name, value in self._db().execute("SELECT name,value FROM state")}
        except (sqlite3.Error, ValueError):
            return self._afresh()

    def _afresh(self) -> dict:
        """What was kept cannot be read: it is put away, and the person is asked again before anything is noted."""
        if self._database is not None:
            self._database.close()
            self._database = None
        for path in self.folder.glob("usage.sqlite3*"):
            path.unlink(missing_ok=True)
        return {}

    def _from_before(self) -> dict:
        """An earlier Clipen kept its notes otherwise, and had nowhere to send them. Of those only a no is kept."""
        old = [self.folder / name for name in ("state.json", "waiting.json", "sent.json")]
        if not any(path.is_file() for path in old):
            return {}
        try:
            off = json.loads(old[0].read_text(encoding="utf-8")).get("on") is False
        except (OSError, ValueError, AttributeError):
            off = False
        for path in old:
            path.unlink(missing_ok=True)
        if off:
            self._keep(on=False)
            return {"on": False}
        return {}

    def _db(self) -> sqlite3.Connection:
        if self._database is None:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._database = sqlite3.connect(self.file, check_same_thread=False, timeout=5, isolation_level=None)
            # What is thrown away is not left lying in the file.
            self._database.execute("PRAGMA secure_delete=ON")
            self._database.executescript(_TABLES)
        return self._database

    def _all_or_nothing(self, work):
        """work(database) as one."""
        with self._guard:
            db, before = self._db(), dict(self._state)
            db.execute("BEGIN IMMEDIATE")
            try:
                made = work(db)
            except BaseException:
                db.execute("ROLLBACK")
                self._state = before
                raise
            db.execute("COMMIT")
            return made

    def _keep(self, db=None, **values) -> None:
        """Into the state, there and here; None takes a thing out of it."""

        def write(db):
            for name, value in values.items():
                if value is None:
                    db.execute("DELETE FROM state WHERE name=?", (name,))
                else:
                    db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (name, json.dumps(value, ensure_ascii=False)))

        write(db) if db is not None else self._all_or_nothing(write)
        self._state = {name: value for name, value in {**self._state, **values}.items() if value is not None}

    # What the person said

    @property
    def _address(self) -> str | None:
        """The destination, when it can be used: over https, or this computer itself for trying it out; and only one that the page can say
        something of."""
        address = self.destination.get("url")
        if not isinstance(address, str) or not address or _place(self.destination) is None:
            return None
        parts = urlsplit(address)
        local = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")
        return address if parts.hostname and (parts.scheme == "https" or local) else None

    @property
    def place(self) -> dict | None:
        """Where the records are kept, by this version or by what the address has said since, whichever is newer."""
        if not self._address:
            return None
        ours, since = _place(self.destination), _place(self._state.get("place"))
        return since if since and since["notice"] >= ours["notice"] else ours

    @property
    def _notice(self) -> str | None:
        """What the person has to have been told: what is collected, where it goes and where it is kept."""
        return f"{NOTICE}:{urlsplit(self._address).hostname}:{self.place['notice']}" if self._address else None

    @property
    def told(self) -> bool:
        return self._address is not None and self._state.get("told") == self._notice

    @property
    def answered(self) -> bool:
        """Whether the page need not be shown. Someone who turned it off is not asked again when it changes."""
        return self.told or self._state.get("on") is False

    @property
    def on(self) -> bool:
        """Only where there is somewhere to send it, where it is collected, and once the page was read and answered. Until then nothing is
        noted either."""
        return self._agreed and (self.look() if self._here is None else self._here)

    @property
    def _agreed(self) -> bool:
        return self.told and self._state.get("on") is True and not self._closed

    def look(self) -> bool:
        """Whether usage data is collected where this computer is now. Somebody who goes elsewhere is as if it were off: what was noted and
        not sent is thrown away. What they chose stays, and holds again once they are back."""
        here = bool(self._where(self._zone))
        with self._guard:
            self._here, self._looked = here, time.monotonic()
            if not here:
                self._hang_up()
                if not self._closed and self._state.get("on") and self.file.is_file():
                    self._all_or_nothing(self._throw_away)
        return here

    def choose(self, on: bool) -> None:
        """The person's answer, on the first page or in the settings. Off takes effect at once: what waits is thrown away and a send under
        way is cut off."""
        if self._address is None or (on and not self.look()):
            return
        with self._guard:
            was = self.on
            if not on:
                self._hang_up()

            def answer(db):
                if on != was:
                    self._throw_away(db)
                self._keep(db, on=on, told=self._notice, **({} if self._state.get("key") or not on else self._new_codes()))

            self._all_or_nothing(answer)
            self._send_at, self._failures = 0.0, 0
        self._go.set()

    @staticmethod
    def _new_codes() -> dict:
        """By chance, 128 bits each: of no person, computer or account. `key` never leaves this computer (_film)."""
        return {"code": secrets.token_hex(16), "key": secrets.token_hex(16)}

    def _throw_away(self, db) -> None:
        """All that was noted and not sent. Its numbers are not given again, so what is missing at the other side is said to be."""
        gone = db.execute("SELECT count(*) FROM waiting").fetchone()[0]
        for table in _NOTES:
            db.execute(f"DELETE FROM {table}")
        if gone:
            self._keep(db, dropped=self._state.get("dropped", 0) + gone)

    def new_code(self) -> None:
        """Nothing sent from now on can be laid beside what was sent before. The old code stays here until the person has what was sent
        under it deleted."""
        with self._guard:
            self._hang_up()

            def renew(db):
                self._throw_away(db)
                self._keep(db, **self._new_codes(), seq=None, dropped=None)

            self._all_or_nothing(renew)

    def forget(self) -> None:
        """Have everything this Clipen ever sent deleted, under every code it had, whether it is on now or not: asked at once, and again
        until it is heard. What comes after goes by a new code."""
        with self._guard:
            self._hang_up()

            def ask(db):
                self._throw_away(db)
                db.execute("DELETE FROM sent")
                asked = list(dict.fromkeys([*self._state.get("forget", []), *self._state.get("sent_as", [])]))
                self._keep(db, forget=asked or None, sent_as=None, forgot=None, seq=None, dropped=None, **(self._new_codes() if self._state.get("on") else {"code": None, "key": None}))

            self._all_or_nothing(ask)
            self._send_at, self._failures = 0.0, 0
        self._go.set()

    def status(self, zone: str | None = None) -> dict:
        """For the page. Where there is nowhere to send anything there is nothing to tell either, but for asking what was sent to be deleted."""
        if self._address is None:
            return {"available": False}
        self._zone = zone or self._zone
        here = self.look()
        with self._guard:
            # Elsewhere there is nothing to tell either, but to somebody who sent something and may want it deleted.
            if not here and not any(self._state.get(name) for name in ("sent_as", "forget", "forgot")):
                return {"available": False}
            starts = self.answered or not here or usage_consent.starts_on(usage_consent.country(), usage_consent.clock() or zone)
            rows = lambda table: [row[0] for row in self._db().execute(f"SELECT record FROM {table} ORDER BY n DESC")] if self.file.is_file() else []
            return {
                "available": True,
                "here": here,
                "told": self.answered or not here,
                "on": here and (self._state.get("on") is True and self.told if self.answered else starts),
                "ask_first": not starts,
                "code": self._state.get("code"),
                "destination": self.place,
                "can_forget": bool(self._state.get("sent_as")),
                "forgetting": bool(self._state.get("forget")),
                "forgot": self._state.get("forgot"),
                # As they are sent, letter by letter.
                "waiting": rows("waiting"),
                "sent": rows("sent"),
            }

    # What is noted. These only leave a note and go on.

    def tell(self, work, *what) -> None:
        if self._agreed:  # Where the computer is, whoever writes it down looks.
            self._notes.put((work, what))

    def _note(self, db, kind: str, facts: dict, day: str | None = None) -> None:
        """One record more, with the next number."""
        from clipen.usage_shapes import SCHEMA, computer, fitted

        kept = fitted(kind, facts)
        if kept is None:
            return
        seq, today = self._state.get("seq", 0) + 1, _today()
        record = {"schema": SCHEMA, "id": str(uuid.uuid4()), "seq": seq, "kind": kind, "day": day or today, **computer(), **kept}
        db.execute("INSERT INTO waiting (id,day,record) VALUES (?,?,?)", (record["id"], today, json.dumps(record, ensure_ascii=False)))
        self._keep(db, seq=seq)
        self._drop(db)

    def _drop(self, db) -> None:
        """The oldest go, once there are too many or they have waited too long, and it is counted."""
        oldest = (_now() - timedelta(days=_DAYS)).date().isoformat()
        gone = db.execute("DELETE FROM waiting WHERE day<? OR n IN (SELECT n FROM waiting ORDER BY n DESC LIMIT -1 OFFSET ?)", (oldest, _WAITING)).rowcount
        if gone:
            self._keep(db, dropped=self._state.get("dropped", 0) + gone)

    def _film(self, run_id: str) -> str:
        """The film's own number here, mixed with a key that stays here: the same film is known again among the records, and nobody who has
        them and a problem report can work out from the one which film it is in the other."""
        return hashlib.sha256(f"{self._state['key']}:{run_id}".encode()).hexdigest()[:12]

    def _opened(self, ai: str, state: str) -> None:
        facts = {"ai": ai, "ai_state": state}
        if state == "unavailable":
            # Not there, or there and its check did not get through, which is something else.
            there = {name for name, program in _PROGRAMS.items() if shutil.which(program)}
            facts = {"ai": ai if there else "none", "ai_state": "other" if ai in there else "missing"}

        def note(db):
            if self._state.get("opened") != _today():
                self._note(db, "opened", facts)
                self._keep(db, opened=_today())

        self._all_or_nothing(note)

    def _pressed(self, project_id: str, run_id: str, attempts: Path) -> None:
        from clipen import usage_rounds
        from clipen.providers.model_selection import selected_effort, selected_model

        try:
            facts = usage_rounds.begun(self.projects, project_id, run_id)
        except (sqlite3.Error, KeyError, TypeError, ValueError, IndexError):
            return  # Without its press nothing can be told of this round.
        press, run, (template, own) = facts["sequence"], secrets.token_hex(6), (facts.pop("template", False), facts.pop("own_skill", False))

        def note(db):
            self._note_hand(db, "WHERE film=?", (run_id,))  # What was changed by hand was changed in what the last round left.
            if db.execute("INSERT OR IGNORE INTO rounds (film,project,press,run) VALUES (?,?,?,?)", (run_id, project_id, press, run)).rowcount:
                self._note(db, "round_started", {**facts, "film": self._film(run_id), "run": run, "model": selected_model(attempts, facts["ai"]) or "default", "effort": selected_effort(attempts, facts["ai"]) or "default"})
            for name, used in (("template", template), ("own_skill", own)):
                if used:
                    self._mark(db, name, True)

        self._all_or_nothing(note)

    def _over(self, project_id: str | None, run_id: str | None, closing_down: bool, others: bool = False) -> None:
        """A round is over. others: every round that never had an end, as Clipen opens."""
        from clipen import usage_rounds

        rows = self._db().execute("SELECT film,project,press,run FROM rounds WHERE over=0" + ("" if others else " AND film=? AND project=?"), () if others else (run_id, project_id)).fetchall()
        for film, project, press, run in rows:
            try:
                facts = usage_rounds.over(self.projects, project, film, press, closing_down)
            except (sqlite3.Error, KeyError, TypeError, ValueError, IndexError):
                facts = {"ended": "lost"}  # Its project is gone.

            def note(db, film=film, press=press, run=run, facts=facts):
                if db.execute("UPDATE rounds SET over=1 WHERE film=? AND press=? AND over=0", (film, press)).rowcount:
                    self._note(db, "film_round", {**facts, "film": self._film(film), "run": run})
                db.execute("DELETE FROM rounds WHERE over=1 AND rowid NOT IN (SELECT rowid FROM rounds ORDER BY rowid DESC LIMIT 500)")

            self._all_or_nothing(note)

    def _by_hand(self, run_id: str, kinds: dict) -> None:
        def note(db):
            row = db.execute("SELECT kinds FROM hand WHERE film=?", (run_id,)).fetchone()
            now = Counter(json.loads(row[0]) if row else {}) + Counter(kinds)
            db.execute("INSERT OR REPLACE INTO hand VALUES (?,?,?)", (run_id, json.dumps(now), _now().isoformat()))
            for name, of in (("edit_text", ("words", "type", "caption", "caption_language")), ("move_item", ("place",))):
                if any(kinds.get(kind) for kind in of):
                    self._mark(db, name, True)

        self._all_or_nothing(note)

    def _note_hand(self, db, which="WHERE last<?", said=None) -> None:
        for film, kinds in db.execute(f"SELECT film,kinds FROM hand {which}", said or ((_now() - _SETTLED).isoformat(),)).fetchall():
            row = db.execute("SELECT run FROM rounds WHERE film=? ORDER BY press DESC LIMIT 1", (film,)).fetchone()
            self._note(db, "hand_changes", {**json.loads(kinds), "film": self._film(film), "run": row and row[0]})
            db.execute("DELETE FROM hand WHERE film=?", (film,))

    def _mark(self, db, name: str, used: bool) -> None:
        db.execute(
            "INSERT INTO features VALUES (?,?,1,?) ON CONFLICT(day,name) DO UPDATE SET used=max(used,excluded.used)",  # Whoever used it saw it.
            (_today(), name, int(used)),
        )

    def _features(self, names, used: bool) -> None:
        from clipen.usage_shapes import FEATURES

        self._all_or_nothing(lambda db: [self._mark(db, name, used) for name in names if name in FEATURES] and None)

    def _exported(self, run_id: str, facts: dict) -> None:
        def note(db):
            self._note(db, "exported", {**facts, "film": self._film(run_id)})
            if facts.get("side") == 2160:
                self._mark(db, "export_4k", True)

        self._all_or_nothing(note)

    def problem(self, name: str, code: str | None, at: list, text: str = "") -> None:
        """An error nobody expected (errorlog.listener): what kind, and where in Clipen's own code. What it said may name a file, and is
        left out. That an AI's service was away, or its account used up, is no error of Clipen's: the round says so when it ends."""
        if name.startswith("Provider"):
            return
        self.tell(self._problem, name, code, at, _now())

    def _problem(self, name, code, at, moment) -> None:
        from clipen import usage_rounds
        from clipen.usage_shapes import fitted

        row, stage = self._db().execute("SELECT project,film,press FROM rounds WHERE over=0 ORDER BY rowid DESC LIMIT 1").fetchone(), "idle"
        if row:
            try:
                stage = usage_rounds.stage_at(self.projects, *row, moment)
            except (sqlite3.Error, KeyError, TypeError, ValueError):
                pass
        facts = json.dumps(fitted("error", {"error": name, "error_code": code, "places": at, "stage": stage}), sort_keys=True)
        self._all_or_nothing(lambda db: db.execute("INSERT INTO errors VALUES (?,?,1) ON CONFLICT(day,facts) DO UPDATE SET times=times+1", (_today(), facts)) and None)

    def _settle(self) -> None:
        """What is told of a day once it is over, and of changes by hand once they have stopped."""

        def note(db):
            self._note_hand(db)
            days = [row[0] for row in db.execute("SELECT DISTINCT day FROM features WHERE day<? ORDER BY day", (_today(),))]
            for day in days:
                rows = db.execute("SELECT name,seen,used FROM features WHERE day=?", (day,)).fetchall()
                self._note(db, "feature_day", {name: {"seen": bool(seen), "used": bool(used)} for name, seen, used in rows}, day)
            for day, facts, times in db.execute("SELECT day,facts,times FROM errors WHERE day<? ORDER BY day", (_today(),)).fetchall():
                self._note(db, "error", {**json.loads(facts), "times": times}, day)
            for table in ("features", "errors"):
                db.execute(f"DELETE FROM {table} WHERE day<?", (_today(),))
            self._drop(db)

        self._all_or_nothing(note)

    # Sending

    def _hang_up(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None and connection.sock is not None:
            try:
                connection.sock.shutdown(2)
            except OSError:
                pass

    def _connect(self) -> http.client.HTTPConnection:
        parts = urlsplit(self._address)
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        return kind(parts.hostname, parts.port, timeout=_TIMEOUT)

    def _post(self, connection, what: str, body: str) -> tuple[int, dict]:
        connection.request("POST", f"{urlsplit(self._address).path.rstrip('/')}/{what}", body.encode("utf-8"), {"Content-Type": "application/json", "User-Agent": "Clipen"})
        # As long as it takes to give up, for all of the answer: one that comes a letter at a time holds nobody.
        cut = threading.Timer(_TIMEOUT, lambda: connection.sock and connection.sock.shutdown(2))
        cut.daemon = True
        cut.start()
        try:
            answer = connection.getresponse()
            said = json.loads(answer.read(64 * 1024))
        except ValueError:
            said = None
        finally:
            cut.cancel()
        return answer.status, said if isinstance(said, dict) else {}

    def send(self) -> bool:
        """Send what waits, a batch at a time. False when it has to wait for another time. Only what the other side says it has is taken off
        the list; anything else goes again under the same id."""
        from clipen.usage_shapes import SCHEMA

        if not self._agreed or not self.look():
            return False
        while True:
            with self._guard:
                if not self.on:
                    return False
                if self._state.get("forget"):
                    return False  # What is to be deleted goes first.
                batch = self._db().execute("SELECT n,id,record FROM waiting ORDER BY n LIMIT ?", (_BATCH,)).fetchall()
                if not batch:
                    return True
                code, connection = self._state["code"], self._connect()
                self._connection = connection
                body = json.dumps({"schema": SCHEMA, "install": code, "dropped": self._state.get("dropped", 0), "records": []})[:-2] + ", ".join(row[2] for row in batch) + "]}"
            try:
                connection.connect()
                with self._guard:
                    # Turned off while the connection was being made: not a byte of it goes.
                    if self._connection is not connection or not self.on:
                        return False
                    # Written down first: it may arrive and the answer not, and then too it can be deleted.
                    if code not in self._state.get("sent_as", []):
                        self._keep(sent_as=[*self._state.get("sent_as", []), code])
                status, said = self._post(connection, "records", body)
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                return False
            finally:
                connection.close()
            with self._guard:
                if self._connection is not connection:
                    return False
                self._connection = None
                if not 200 <= status < 300:
                    return False
                ids = lambda name: {one for one in said.get(name) or () if isinstance(one, str)} if isinstance(said.get(name), list) else set()
                there, never = ids("received"), ids("refused")
                gone = [row for row in batch if row[1] in there or row[1] in never]
                if not gone:
                    return False

                def done(db):
                    for n, one, record in gone:
                        db.execute("DELETE FROM waiting WHERE n=?", (n,))
                        if one in there:
                            db.execute("INSERT INTO sent (record) VALUES (?)", (record,))
                    db.execute("DELETE FROM sent WHERE n NOT IN (SELECT n FROM sent ORDER BY n DESC LIMIT ?)", (_SENT,))
                    if lost := sum(row[1] not in there for row in gone):
                        self._keep(db, dropped=self._state.get("dropped", 0) + lost)
                    # Where it is kept now. A higher notice turns this off until the person has read the page again.
                    kept = _place(said.get("place"))
                    if kept and kept["notice"] >= self.place["notice"] and kept != self.place:
                        self._keep(db, place=kept)
                        if not self.told:
                            self._throw_away(db)

                self._all_or_nothing(done)

    def ask_to_forget(self) -> bool:
        """Pass on what the person asked to have deleted. False when it has to be asked again."""
        for code in list(self._state.get("forget") or ()):
            if self._address is None:
                return False
            connection = self._connect()
            try:
                status, _ = self._post(connection, "forget", json.dumps({"install": code}))
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                return False
            finally:
                connection.close()
            if not 200 <= status < 300:
                return False
            with self._guard:
                left = [one for one in self._state.get("forget") or () if one != code]
                self._keep(forget=left or None, **({} if left else {"forgot": _today()}))
        return True

    # Beside a running Clipen

    def start(self) -> None:
        for work, name in ((self._write_down, "usage-notes"), (self._send_on, "usage-data")):
            thread = threading.Thread(target=work, name=name, daemon=True)
            self._threads.append(thread)
            thread.start()

    def close(self) -> None:
        """What was noted until now is written down, in a moment or not at all."""
        self._notes.put(None)
        if self._threads:
            self._threads[0].join(2)
        with self._guard:
            self._closed = True
            self._hang_up()
            if self._database is not None:
                self._database.close()
                self._database = None
        self._go.set()

    def _try(self, work, *what) -> None:
        try:
            if self.on:
                work(*what)
        except sqlite3.DatabaseError as error:
            errorlog.append(f"usage data: {type(error).__name__}", errorlog._file)
            if not isinstance(error, sqlite3.OperationalError):
                with self._guard:
                    self._state = self._afresh()
        except Exception as error:  # noqa: BLE001 - never anybody's trouble; written down on this computer only
            errorlog.append(f"usage data: {type(error).__name__}", errorlog._file)

    def _write_down(self) -> None:
        # Rounds that an earlier Clipen began and never saw the end of. Their projects are not open for anything else yet.
        self._try(self._over, None, None, False, True)
        while True:
            if self._agreed and time.monotonic() - self._looked >= _WHERE_SECONDS:
                self._here = None  # Looked at by whoever asks next, which is the line below.
            self._try(self._settle)
            until = time.monotonic() + _LOOK_SECONDS
            while (left := until - time.monotonic()) > 0:
                try:
                    note = self._notes.get(timeout=left)
                except queue.Empty:
                    break
                if note is None:
                    return
                self._try(note[0], *note[1])
                self._go.set()

    def _send_on(self) -> None:
        while not self._closed:
            try:
                if time.monotonic() >= self._send_at and self._address is not None:
                    if self._state.get("forget"):
                        self._again(self.ask_to_forget())
                    if self.on and not self._state.get("forget") and self._waits():
                        self._again(self.send())
            except Exception as error:  # noqa: BLE001 - never anybody's trouble; written down on this computer only
                errorlog.append(f"usage data: {type(error).__name__}", errorlog._file)
                self._again(False)
            self._go.wait(_LOOK_SECONDS)
            self._go.clear()

    def _waits(self) -> bool:
        with self._guard:
            return self._db().execute("SELECT 1 FROM waiting LIMIT 1").fetchone() is not None

    def _again(self, went: bool) -> None:
        """When it is tried next: after a failure later each time, a day later at most."""
        self._failures = 0 if went else self._failures + 1
        self._send_at = time.monotonic() + min(_LONGEST_WAIT, _SEND_SECONDS * 2**self._failures * random.uniform(0.8, 1.2) if self._failures < 10 else _LONGEST_WAIT)


# The one of this Clipen; the parts of it that have something to tell call these, whether or not there is one.
_current: UsageData | None = None


def begin(root: Path, projects: Path | None) -> UsageData:
    global _current
    _current = UsageData(root, projects)
    errorlog.listener = _current.problem
    _current.start()
    return _current


def current() -> UsageData | None:
    return _current


def end() -> None:
    global _current
    if _current is not None:
        errorlog.listener = None
        _current.close()
        _current = None


def written(seconds: float = 1.5) -> None:
    """Clipen is being closed and may be gone the next moment: what was noted until now is written down first."""
    if _current is not None and _current.on:
        there = threading.Event()
        _current.tell(there.set)
        there.wait(seconds)


def _told(work: str, *what) -> None:
    if _current is not None:
        try:
            _current.tell(getattr(_current, work), *what)
        except Exception:  # noqa: BLE001 - the film is what matters
            pass


def opened(ai: str, state: str) -> None:
    _told("_opened", ai, state)


def pressed(project_id: str, run_id: str, attempts: Path) -> None:
    """Start, Send or Go on was pressed. attempts: where the model that was chosen is noted; no AI is asked which it is."""
    _told("_pressed", project_id, run_id, attempts)


def over(project_id: str, run_id: str, closing_down: bool = False) -> None:
    _told("_over", project_id, run_id, closing_down)


def by_hand(run_id: str, kinds: dict) -> None:
    _told("_by_hand", run_id, kinds)


def used(*features: str) -> None:
    _told("_features", features, True)


def seen(*features: str) -> None:
    _told("_features", features, False)


def exported(run_id: str, facts: dict) -> None:
    _told("_exported", run_id, facts)
