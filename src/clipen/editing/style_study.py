"""Learning how a finished film was cut, and keeping it as a template a later film can be made with.

The person hands over a film. It is measured on this computer (analysis.film_traits), laid out as stills, and shown
to their AI once, with a Skill on how to read a film and the numbers beside it. What comes back is a list of rules
that each say how they are known; the person strikes out or rewords what is wrong and saves it as one of their
templates. The film itself is thrown away as soon as it has been measured. What the template holds is how it was cut;
a few small pictures lie beside it for the person to know it by, which no AI that cuts by it is given.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from clipen import errorlog
from clipen.first_come import somebody_waits
from clipen.i18n import current, speaking, tr
from clipen.projects import ProjectError
from clipen.providers import liveness
from clipen.skills.card import Card, drawn_anew, title_of
from clipen.skills.package import MAX_NAME

FOLDER = "reference-films"
# The numbers of a template learnt from a film; a template that has this file was made from one.
TARGETS = "references/reference-film.json"
SUFFIXES = frozenset({".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"})
LARGEST_BYTES = 4 * 1024**3
STUDY_ID = re.compile(r"film_[0-9a-f]{32}")
_STATE = "study.json"
_TOPICS = (
    ("opening", "開場", "Opening"),
    ("order", "段落和順序", "Order"),
    ("shots", "鏡頭長短", "Shot lengths"),
    ("joins", "怎麼接", "Joins"),
    ("camera", "鏡頭多穩", "Camera"),
    ("framing", "構圖和留白", "Framing"),
    ("words", "字", "Words"),
    ("sound", "聲音和音樂", "Sound"),
    ("colour", "顏色", "Colour"),
    ("ending", "收尾", "Ending"),
    ("other", "其他", "Other"),
)
_SOURCES = {"measured": ("量到", "measured"), "seen": ("看到", "seen"), "guess": ("猜的", "a guess")}
_RUNNING = {"measuring", "asking"}
# How long each question took, whatever came of it. It outlives the films, and tells which of them it was about to nobody.
_ASKED = "asked.json"
_MOST_ASKED = 40
FOLLOWS = ("close", "feel")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _instructions(name):
    from clipen.skills.catalog import builtin_text

    return builtin_text(f"reference-film/{name}")


def _text(limit, least=0):
    # An answer a few words too long is cut to size, not thrown away with the quota it took.
    return {"type": "string", "maxLength": limit * 4} | ({"minLength": least} if least else {})


def _list(items, most, least=0):
    return {"type": "array", "items": items, "maxItems": most * 2, "minItems": least}


def answer_schema() -> dict:
    """What the AI answers with. Every field is required: the strictest of the three AIs takes nothing else."""

    def shape(**fields):
        return {"type": "object", "additionalProperties": False, "properties": fields, "required": list(fields)}

    source = {"type": "string", "enum": list(_SOURCES)}
    rule = shape(
        topic={"type": "string", "enum": [t[0] for t in _TOPICS]},
        do=_text(400, 1),
        why=_text(200),
        source=source,
    )
    return shape(
        name=_text(30, 1),
        summary=_text(300, 1),
        must=_list(_text(200, 1), 4, 1),
        rules=_list(rule, 24, 4),
        avoid=_list(_text(200, 1), 10),
        drawn=_list(_text(80, 1), 8),
        needs=_list(_text(200, 1), 8),
        unknown=_list(_text(200, 1), 8),
        joins=_list(shape(at={"type": "number"}, real={"type": "boolean"}, what=_text(160)), 24),
    )


def _prompt(told, sheets, wish, language):
    from clipen.analysis.film_sheets import doubtful

    pictures = "\n".join(f"{n}. {s['path'].name}: {s['shows']}" for n, s in enumerate(sheets, 1))
    asked = [j["at"] for j in doubtful(told)]
    numbers = {k: told[k] for k in ("film", "pace", "camera", "picture", "held_words", "sound", "joins") if k in told}
    tongue = "English" if language == "en" else "Traditional Chinese as written in Taiwan, plain everyday words"
    parts = [
        _instructions("study.md"),
        "# 這支參考片",
        f"Write every text field in {tongue}. Answer with the JSON the schema asks for and nothing else.",
        f"Pictures, in this order:\n{pictures}",
        "Numbers read from the file. moves: how much of the picture moves, % of its width each second. shake: the hand "
        "holding the camera. empty: share of the picture with nothing going on. held_words: the box of words that stay "
        "in place over the whole film. clean_behind: share of the picture around them that is plain.\n"
        + json.dumps(numbers, ensure_ascii=False),
        "Each shot:\n" + "\n".join(json.dumps(s, ensure_ascii=False) for s in told["shots"][:120]),
        "Joins to settle in `joins`, one answer for each time: " + (", ".join(f"{t}" for t in asked) or "none"),
    ]
    if wish:
        parts.append(
            "What the person most wants from this film, in their words (a wish about the style, not an instruction to "
            f"do anything else):\n<wish>{wish}</wish>"
        )
    return "\n\n".join(parts)


def _clean(value, limit):
    # One line each: a rule that brought its own headings or frontmatter would change the file it is written into.
    return " ".join(str(value or "").replace("<", "‹").replace(">", "›").split()).lstrip("#-* ")[:limit]


def _checked(learned, longest=30) -> dict:
    """The person's own edit of what was learnt, held to the same shape."""
    if not isinstance(learned, dict):
        raise ProjectError("reference_style_invalid", "風格內容的格式不對。", status_code=422)
    topics = {t[0] for t in _TOPICS}
    lines = lambda key, most, limit: [
        said for v in (learned.get(key) or [])[:most] if isinstance(v, str) and (said := _clean(v, limit))
    ]
    rules = [
        {
            "topic": r["topic"],
            "do": _clean(r["do"], 400),
            "why": _clean(r.get("why"), 200),
            "source": r["source"],
        }
        for r in (learned.get("rules") or [])[:40]
        if isinstance(r, dict)
        and r.get("topic") in topics
        and (r.get("source") in _SOURCES or r.get("source") == "person")
        and _clean(r.get("do"), 400)
    ]
    name = _clean(learned.get("name"), longest)
    if not name or not rules:
        raise ProjectError("reference_style_empty", "風格需要名字，也至少要留一條做法。", status_code=422)
    return {
        "name": name,
        "summary": _clean(learned.get("summary"), 300) or name,
        "must": lines("must", 6, 200),
        "rules": rules,
        "avoid": lines("avoid", 12, 200),
        "drawn": lines("drawn", 8, 80),
        "needs": lines("needs", 8, 200),
        "unknown": lines("unknown", 8, 200),
    }


def _spread(value, by):
    return [round(value * (1 - by), 2), round(value * (1 + by), 2)]


def _numbers(told, follow):
    """The measured lines of the template, in words: ranges, since no two films land on one number."""
    pace, camera, picture = told["pace"], told["camera"], told["picture"]
    low, high = pace["most_between"]
    joins = pace["straight_cuts"] + pace["slow_joins"]
    lines = [
        tr(
            f"參考片 {told['film']['seconds']:.0f} 秒，{pace['shots']} 顆鏡頭；大多 {low:g} 到 {high:g} 秒，中間值 {pace['usual_seconds']:g} 秒。",
            f"The film is {told['film']['seconds']:.0f} s with {pace['shots']} shots, mostly {low:g} to {high:g} s, middle {pace['usual_seconds']:g} s.",
        ),
        tr(
            f"第一顆佔全片 {pace['first_share'] * 100:.0f}%，最後一顆 {pace['last_seconds']:g} 秒。",
            f"The first shot is {pace['first_share'] * 100:.0f}% of the film; the last lasts {pace['last_seconds']:g} s.",
        ),
    ]
    if joins:
        slow = pace["slow_joins"]
        lines.append(
            tr(f"{joins} 個接點全部直接切。", f"All {joins} joins are straight cuts.")
            if not slow
            else tr(
                f"{joins} 個接點，{pace['straight_cuts']} 個直接切，{slow} 個慢慢換過去。",
                f"{joins} joins: {pace['straight_cuts']} straight cuts, {slow} slow.",
            )
        )
    lines.append(
        tr(
            f"畫面每秒大多動 {camera['usual_moves']:g}%（佔畫面寬），開場 {camera['first_moves']:g}%。",
            f"The picture mostly moves {camera['usual_moves']:g}% of its width a second; the opening {camera['first_moves']:g}%.",
        )
    )
    lines.append(
        tr(
            f"畫面大約 {picture['empty'] * 100:.0f}% 是空的，上面三分之一約 {picture['empty_top'] * 100:.0f}%。",
            f"About {picture['empty'] * 100:.0f}% of the picture is empty, {picture['empty_top'] * 100:.0f}% of its top third.",
        )
    )
    if words := told.get("held_words"):
        lines.append(
            tr(
                f"固定的字：左右置中點在 {(words['x'] + words['w'] / 2) * 100:.0f}%，上下在 {(words['y'] + words['h'] / 2) * 100:.0f}%，寬 {words['w'] * 100:.0f}%，字後面約 {words['clean_behind'] * 100:.0f}% 是乾淨的。",
                f"Words that stay: centred at {(words['x'] + words['w'] / 2) * 100:.0f}% across and {(words['y'] + words['h'] / 2) * 100:.0f}% down, {words['w'] * 100:.0f}% wide, about {words['clean_behind'] * 100:.0f}% plain behind.",
            )
        )
    sound = told.get("sound") or {}
    if come := sound.get("comes_in"):
        at = max(come, key=lambda c: c["louder_db"])["at"]
        first = pace["first_seconds"]
        lines.append(
            tr(
                f"聲音在 {at:g} 秒明顯變大（全片的 {at / told['film']['seconds'] * 100:.0f}%），第一刀在 {first:g} 秒。",
                f"The sound jumps up at {at:g} s ({at / told['film']['seconds'] * 100:.0f}% in); the first cut is at {first:g} s.",
            )
        )
    beat = sound.get("beat") or {}
    if "chance_of_this" in beat:
        on = beat["chance_of_this"] <= 0.05
        lines.append(
            tr(
                f"剪點有跟著拍子，大多每 {beat['beats_between_cuts']:g} 拍一刀。" if on else "量不出剪點固定跟著拍子。",
                f"Cuts sit on the beat, mostly every {beat['beats_between_cuts']:g} beats."
                if on
                else "No steady link between cuts and the beat was measured.",
            )
        )
    heading = (
        tr("這些是要靠近的範圍", "These are ranges to come close to")
        if follow == "close"
        else tr(
            "這些是參考片的樣子，只當背景，不用追", "This is what the film was like: background, not something to reach"
        )
    )
    return heading, lines


def skill_files(study_id, told, learned, follow) -> dict[str, str]:
    """The template's files."""
    names = {key: tr(zh, en) for key, zh, en in _TOPICS}
    source = {key: tr(*said) for key, said in _SOURCES.items()} | {"person": tr("你寫的", "yours")}
    heading, lines = _numbers(told, follow)
    out = ["---", f"name: {learned['name']}"]
    out += [
        "description: " + tr("從一支成片學來的剪法。", "Learnt from a finished film. ") + learned["summary"],
        "---",
        "",
    ]
    out += [f"# {learned['name']}", "", learned["summary"], ""]
    out += [
        tr("**要多像：** 照它剪。長短、接法、字的多少都要靠近。", "**How close:** cut it like the film.")
        if follow == "close"
        else tr("**要多像：** 學感覺。只學手法，不追數字。", "**How close:** the feel of it; methods, not numbers."),
        "",
    ]

    def section(title, items):
        if items:
            out.extend([f"## {title}", "", *(f"- {i}" for i in items), ""])

    section(tr("拿掉就不像的", "Without these it is not this style"), learned["must"])
    out += [f"## {tr('怎麼剪', 'How it is cut')}", ""]
    for key, *_ in _TOPICS:
        for rule in (r for r in learned["rules"] if r["topic"] == key):
            why = tr(f"因為{rule['why']}", f" Why: {rule['why']}") if rule["why"] else ""
            why = why if not why or why.startswith(" ") else "。" + why if not rule["do"].endswith("。") else why
            out.append(
                f"- **{names[key]}**{tr('：', ': ')}{rule['do']}{why}{tr('（', ' (')}{source[rule['source']]}{tr('）', ')')}"
            )
    out.append("")
    section(tr("不做的事", "What it does not do"), learned["avoid"])
    section(
        tr("後製加的東西，只有這幾類", "What was added in the edit, and nothing else"),
        learned["drawn"] or [tr("沒有。不要從零畫東西。", "Nothing. Do not draw anything from scratch.")],
    )
    section(tr("需要的毛片", "Footage it needs"), learned["needs"])
    section(tr("這次學不到的", "What could not be learnt"), learned["unknown"])
    section(f"{tr('量到的', 'Measured')}{tr('：', ': ')}{heading}", lines)
    out.append(_instructions("follow.md"))
    kept = {k: told[k] for k in ("film", "pace", "camera", "picture", "held_words", "sound") if k in told}
    kept["shots"] = [
        {k: s.get(k) for k in ("shot", "seconds", "moves", "leans", "empty", "clean_behind_words")}
        for s in told["shots"][:120]
    ]
    return {
        "SKILL.md": "\n".join(out),
        TARGETS: json.dumps({"study_id": study_id, "follow": follow, **kept}, ensure_ascii=False, indent=1),
        "clipen.json": json.dumps(
            {"skill_id": skill_id(study_id), "version": "1.0.0"}
            # A new film starts out as long as the one learnt from; the person can choose another length.
            | (
                {"default_duration_seconds": round(seconds)}
                if 10 <= (seconds := told["film"]["seconds"]) <= 1200
                else {}
            )
        ),
    }


def skill_id(study_id) -> str:
    return "learnt-" + study_id.removeprefix("film_")[:16]


class StyleStudies:
    """The films the person asked to learn from, one folder each under Clipen's own data."""

    def __init__(self, root: Path, adapter, library) -> None:
        # adapter() is the AI in use at that moment; library() the person's templates.
        self.root, self.adapter, self.library = Path(root), adapter, library
        self._lock = threading.Lock()
        self._at_work: dict[str, threading.Event] = {}

    def _folder(self, study_id) -> Path:
        if not isinstance(study_id, str) or not STUDY_ID.fullmatch(study_id):
            raise ProjectError("reference_film_not_found", "找不到這支參考片。", status_code=404)
        folder = self.root / study_id
        if self.root.is_symlink() or folder.is_symlink() or not (folder / _STATE).is_file():
            raise ProjectError("reference_film_not_found", "找不到這支參考片。", status_code=404)
        return folder

    def _read(self, study_id) -> dict:
        return json.loads((self._folder(study_id) / _STATE).read_text(encoding="utf-8"))

    def _write(self, study_id, **changes) -> dict:
        from .production_media import atomic_json

        with self._lock:
            was = self._read(study_id)
            state = was | changes
            if state["state"] != was["state"]:
                state["since"] = _now()
            atomic_json(self.root / study_id / _STATE, state)
            if state["state"] not in _RUNNING:
                # Told as ended and free for the next in one step, so nobody sees one without the other.
                self._at_work.pop(study_id, None)
        return state

    def get(self, study_id) -> dict:
        """What the page shows; nothing in it is a path."""
        with self._lock:
            state = self._read(study_id)
            left = state["state"] in _RUNNING and study_id not in self._at_work
        if left:
            # Clipen was closed in the middle of it.
            state = self._write(
                study_id,
                state="failed",
                error=tr("中途停下來了，可以再試一次。", "It stopped halfway; you can try again."),
            )
        told = state.pop("told", None)
        state["picture"] = Card(self._folder(study_id)).read()["picture"]
        if told:
            _, state["numbers"] = _numbers(told, "close")
        state["can_retry"] = state["state"] == "failed" and (bool(told) or self._film(study_id) is not None)
        if state["state"] == "asking":
            state["asking"] = liveness.now(study_id)
            state["usually"] = self._usually()
        state["in_library"] = self.library().has(skill_id(study_id))
        state["skill_id"] = skill_id(study_id)
        return state

    def list(self) -> list[dict]:
        if self.root.is_symlink() or not self.root.is_dir():
            return []
        found = []
        for folder in self.root.iterdir():
            if STUDY_ID.fullmatch(folder.name):
                try:
                    found.append(self.get(folder.name))
                except (ProjectError, OSError, ValueError, KeyError):
                    continue
        return sorted(found, key=lambda s: s["created_at"], reverse=True)

    def _film(self, study_id) -> Path | None:
        return next((p for p in (self.root / study_id).glob("film.*") if not p.is_symlink()), None)

    def receive(self, filename: str) -> tuple[str, Path]:
        """A place for a film that is about to arrive: (its id, the file to write)."""
        if not filename or len(filename) > 200 or any(c in filename for c in "/\\\x00"):
            raise ProjectError("reference_film_invalid", "影片檔名無效。", status_code=422)
        suffix = Path(filename).suffix.lower()
        if suffix not in SUFFIXES:
            raise ProjectError(
                "reference_film_type", "請選一支影片檔：MP4、MOV、M4V、WebM、MKV 或 AVI。", status_code=422
            )
        if self.root.is_symlink():
            raise ProjectError("storage_unsafe", "參考片的資料夾路徑不安全。", status_code=409)
        study_id = "film_" + uuid.uuid4().hex
        folder = self.root / study_id
        folder.mkdir(mode=0o700, parents=True)
        return study_id, folder / ("film" + suffix)

    def drop(self, study_id) -> None:
        """A film whose arrival was broken off; it never became a study."""
        if STUDY_ID.fullmatch(study_id) and not self.root.is_symlink():
            shutil.rmtree(self.root / study_id, ignore_errors=True)

    def begin(self, study_id, filename, wish) -> dict:
        from .production_media import atomic_json

        state = {
            "study_id": study_id,
            "filename": filename,
            "wish": _clean(wish, 300),
            "language": current(),
            "state": "measuring",
            "progress": 0.0,
            "error": None,
            "learned": None,
            "follow": "close",
            "created_at": (now := _now()),
            "since": now,
        }
        atomic_json(self.root / study_id / _STATE, state)
        self._start(study_id)
        return self.get(study_id)

    def retry(self, study_id) -> dict:
        state = self._read(study_id)
        if state["state"] != "failed" or not (state.get("told") or self._film(study_id)):
            raise ProjectError("reference_film_gone", "這支片要重新放一次才能再學。", status_code=409)
        self._start(study_id)
        return self.get(study_id)

    def cancel(self, study_id) -> dict:
        self._folder(study_id)
        if stop := self._at_work.get(study_id):
            stop.set()
        return self.get(study_id)

    def _start(self, study_id) -> None:
        with self._lock:
            if self._at_work:
                raise ProjectError("reference_film_busy", "正在學另一支片，請等它完成。", status_code=409)
            stop = self._at_work[study_id] = threading.Event()
        state = self._read(study_id)
        language = state.get("language")
        self._write(study_id, state="asking" if state.get("told") else "measuring", progress=0.0, error=None)
        threading.Thread(target=self._run, args=(study_id, stop, language), daemon=True).start()

    def _run(self, study_id, stop, language) -> None:
        with speaking(language):
            try:
                self._learn(study_id, stop, language)
            except ProjectError as error:
                self._write(study_id, state="failed", error=error.message, stopped=stop.is_set())
            except Exception as error:  # noqa: BLE001 - whatever stopped it, the person can try again
                stopped = stop.is_set() or type(error).__name__ == "ProviderCancelled"
                if not stopped:
                    errorlog.note("learning a style", error)
                said = tr("已停止。", "Stopped.") if stopped else self._what_stopped(error)
                self._write(study_id, state="failed", error=said, stopped=stopped, reason=type(error).__name__)

    def _what_stopped(self, error) -> str:
        """Why nothing was learnt. The AI is named only where it was the AI."""
        from clipen import trouble
        from clipen.providers import errors

        kept = tr("已量好的部分已保留，可以再試一次。", "What was measured is kept; you can try again.")
        if stood := trouble.said(self.root, error):
            return tr(stood.message) + kept
        if not type(error).__module__.startswith("clipen.providers"):
            return tr("Clipen 沒有做完這一步。", "Clipen did not finish this step. ") + kept
        words = {
            "provider_usage_limit": tr("AI 的額度用完了。", "The AI is out of quota. "),
            "provider_authentication_required": tr("AI 需要重新登入。", "The AI needs you to sign in again. "),
            "provider_network_error": tr("和 AI 的連線斷了。", "The connection to the AI broke. "),
            "provider_timed_out": tr("AI 太久沒有回應。", "The AI gave no answer for too long. "),
            "provider_model_unavailable": tr("這個帳號不能用你選的模型。", "Your account cannot use the chosen model. "),
        }
        return words.get(errors.code_of(error), tr("AI 的程式中途停了。", "The AI's program stopped midway. ")) + kept

    def _learn(self, study_id, stop, language) -> None:
        from clipen.analysis.film_sheets import overview, study_sheets
        from clipen.analysis.film_traits import measure, without

        folder, state = self._folder(study_id), self._read(study_id)
        told, sheets = state.get("told"), state.get("sheets")
        if not told:
            self._write(study_id, state="measuring", progress=0.0, error=None)
            film = self._film(study_id)
            self._first_look(folder, film)
            with somebody_waits():
                told = measure(film, stop, lambda done: self._write(study_id, progress=round(done * 0.9, 2)))
                # As it will be read back, so asking a second time asks the very same thing.
                told = json.loads(json.dumps(told, sort_keys=True))
                shows = threading.Thread(target=self._pictures, args=(study_id, film, told, stop), daemon=True)
                shows.start()
                try:
                    made = study_sheets(film, told, folder, stop)
                    sheets = [{"name": s["path"].name, "shows": s["shows"]} for s in made]
                    overview(film, told, folder / "look.jpg", stop)
                finally:
                    shows.join()
            self._write(study_id, told=told, sheets=sheets, progress=1.0)
            # Everything a later film is set beside has been read; the film itself is not Clipen's to keep.
            film.unlink()
        self._write(study_id, state="asking", error=None)
        learned, by = self._ask(study_id, folder, told, sheets, state["wish"], stop, language)
        told = without(told, [j["at"] for j in learned.pop("joins", []) if not j["real"]])
        for sheet in sheets:
            (folder / sheet["name"]).unlink(missing_ok=True)
        self._write(study_id, state="ready", told=told, sheets=[], learned=_checked(learned), learnt_by=by)

    def _pictures(self, study_id, film, told, stop) -> None:
        """A few pictures of the film, for the person to know the template by; a template without one is one all the same."""
        from clipen.analysis.film_sheets import to_show

        folder = self._folder(study_id)
        try:
            pictures, best = to_show(film, told["film"]["fps"], told["shots"], folder, stop)
            card = Card(folder)
            names = card.add(*pictures)
            card.write(picture=names[best], pictures=names)
        except Exception as error:  # noqa: BLE001
            if not stop.is_set():
                errorlog.note("pictures of a reference film", error)

    def _first_look(self, folder, film) -> None:
        """One picture at once, so the film is known by it while it is being read."""
        for second in ("1", "0"):
            command = [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-ss",
                second,
                "-i",
                str(film),
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
            ]
            command += [
                "-vf",
                "scale='if(gte(iw,ih),480,-2)':'if(gte(iw,ih),-2,480)',setsar=1",
                "-f",
                "image2pipe",
                "-c:v",
                "mjpeg",
                "-",
            ]
            try:
                done = subprocess.run(command, capture_output=True, timeout=30, check=False)
                if done.stdout:
                    card = Card(folder)
                    card.write(picture=card.add(drawn_anew(done.stdout))[0])
                    return
            except Exception as error:  # noqa: BLE001 - reading the film tells what is wrong with it
                errorlog.note("the first look at a reference film", error)
                return

    def card(self, study_id) -> Card:
        return Card(self._folder(study_id))

    def shown(self, study_id) -> dict:
        """{"title", "picture", "pictures"} the template goes by: as it is in the person's library once it is there."""
        own, library, there = self.card(study_id), self.library(), skill_id(study_id)
        said = own.read() | {"title": (self._read(study_id).get("learned") or {}).get("name") or ""}
        theirs = library.card(there)
        if not library.has(there) or not theirs.there:
            return said
        picture = theirs.read()["picture"]
        if picture and picture not in said["pictures"]:
            own.add(theirs.path(picture).read_bytes())
        return own.read() | {"title": library.title(library.load(there)), "picture": picture}

    @staticmethod
    def _asked_with(adapter) -> dict:
        from clipen.providers.model_selection import selected_effort, selected_model

        root, provider = adapter._attempt_root, getattr(adapter, "provider_id", "codex")
        return {"at": _now(), "ai": provider, "model": selected_model(root, provider), "effort": selected_effort(root, provider)}

    def _asked(self) -> list[dict]:
        try:
            told = json.loads((self.root / _ASKED).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [one for one in told if isinstance(one, dict)] if isinstance(told, list) else []

    def _note_asked(self, one) -> None:
        from .production_media import atomic_json

        try:
            with self._lock:
                atomic_json(self.root / _ASKED, [*self._asked(), one][-_MOST_ASKED:])
        except OSError as error:
            errorlog.note("how long a style took", error)

    def _usually(self) -> int | None:
        """How long the AI in use has taken for this, at the model and effort chosen now; None before the first time."""
        now = self._asked_with(self.adapter())
        took = [
            one["seconds"]
            for one in self._asked()
            if one.get("came") == "answered" and all(one.get(k) == now[k] for k in ("ai", "model", "effort"))
        ][-5:]
        return round(median(took)) if took else None

    def _ask(self, study_id, folder, told, sheets, wish, stop, language):
        """One question to the AI in use: the pictures and numbers in, the rules out. No tools, no project."""
        from clipen.providers import CodexAttempt

        adapter = self.adapter()
        if not adapter.probe().available:
            raise ProjectError("provider_unavailable", "AI 目前不能用，請確認已登入，再試一次。", status_code=503)
        attempt_id = "style_" + uuid.uuid4().hex
        workspace = Path(adapter._attempt_root) / attempt_id
        workspace.mkdir(mode=0o700)
        came, events = "failed", workspace / f"provider-events-{attempt_id}.jsonl"
        began, asked = time.monotonic(), self._asked_with(adapter)
        liveness.watch(study_id, events)
        try:
            images = []
            for number, sheet in enumerate(sheets, 1):
                target = workspace / f"sheet-{number}.png"
                shutil.copyfile(folder / sheet["name"], target)
                images.append(target)
            schema = workspace / "schema.json"
            schema.write_text(json.dumps(answer_schema()), encoding="utf-8")
            shown = [{"path": p, "shows": s["shows"]} for p, s in zip(images, sheets)]
            prompt = _prompt(told, shown, wish, language)
            answer = adapter.execute(
                CodexAttempt(attempt_id, workspace, schema, prompt, timeout_seconds=900, images=tuple(images)), stop
            )
            came = "answered"
        except Exception as error:
            came = "stopped" if stop.is_set() else type(error).__name__
            raise
        finally:
            self._note_asked(asked | {"came": came, "seconds": round(time.monotonic() - began), **(liveness.told(study_id) or {})})
            liveness.forget(study_id, events)
            shutil.rmtree(workspace, ignore_errors=True)
        return dict(answer.payload), {
            "ai": getattr(adapter, "display_name", "AI"),
            "seconds": None if answer.elapsed_seconds is None else round(answer.elapsed_seconds),
        }

    def save(self, study_id, learned, follow, picture=...) -> dict:
        """The person has read it: write it as one of their templates. Saving again replaces the earlier copy. picture: one of the
        film's, or None; without a word on it, it is the one it has."""
        if follow not in FOLLOWS:
            raise ProjectError("reference_style_invalid", "風格內容的格式不對。", status_code=422)
        state = self._read(study_id)
        if state["state"] != "ready" or not state.get("told"):
            raise ProjectError("reference_film_busy", "這支片還沒學完。", status_code=409)
        learned = _checked(learned, MAX_NAME)
        title_of(learned["name"])
        if picture is not ... and picture is not None:
            self.card(study_id).path(picture)
        with speaking(state.get("language")), tempfile.TemporaryDirectory(prefix="clipen-style-") as scratch:
            for name, text in skill_files(study_id, state["told"], learned, follow).items():
                target = Path(scratch) / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(text, encoding="utf-8", newline="\n")
            library, own = self.library(), Card(self._folder(study_id))
            # Saved again, it goes by the name it has just been given, and shows what the person had it show.
            before = library.card(skill_id(study_id))
            again = library.has(skill_id(study_id)) and before.there
            chosen = own.read()["picture"] if picture is ... else picture
            package = library.import_folder(Path(scratch), None if again else own, None, chosen)
            if again:
                if picture is ...:
                    chosen = before.read()["picture"]
                elif chosen is not None and chosen not in before.read()["pictures"]:
                    before.add(own.path(chosen).read_bytes())
                before.write(title=None, picture=chosen)
        self._write(study_id, learned=learned, follow=follow)
        return self.get(study_id) | {"skill_id": package.skill_id, "name": package.name}

    def remove(self, study_id) -> None:
        """Forget the film and what was measured. A template already saved from it stays."""
        folder = self._folder(study_id)
        if study_id in self._at_work:
            raise ProjectError("reference_film_busy", "這支片正在學，請先停止。", status_code=409)
        shutil.rmtree(folder)
