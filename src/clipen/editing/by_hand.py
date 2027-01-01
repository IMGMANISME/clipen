"""What a person does by hand to the things on the timeline of a film made as one file, all of it at once: the film's document as it is
afterwards, and what was done, for whoever changes the film next and for the person's own list of changes."""

from __future__ import annotations

import math

from clipen.i18n import tr
from clipen.onefilm import captions, elements, hand, kept, letters, paper
from clipen.post.ways import Unclear
from clipen.projects import ProjectError

from . import one_film

_whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
_number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
_FACTS = {
    "zoom": ("推近", "the zoom"), "closer": ("推近", "the closer framing"), "slide": ("平移", "the slide"), "turn": ("轉動", "the turn"), "shake": ("晃動", "the shake"), "steady": ("防手震", "the steadying"),
    "hold": ("固定", "the hold"), "depth": ("前後景", "the depth"), "speed": ("變速", "the speed change"), "still": ("定格", "the still"), "look": ("調色", "the colour"), "camera": ("鏡頭效果", "the camera move"),
}  # fmt: skip


class ByHand:
    def __init__(self, text, known, inside, frames, job):
        self.known, self.inside, self.frames, self.job = known, inside, frames, job
        self.maker, self.told = job.maker(), []
        # A shot is told by its item in the version on the page, or by its name, which every version has it under.
        self.shots = {key: one["name"] for one in known["shots"] for key in (one["item_id"], one["name"])}
        self.at = {}  # {(an element, "layer" or "heard"): where its tag stands now}
        self._now(text)

    def _now(self, text):
        self.text, self.film = text, self.maker.read(text)

    def _lists(self):
        return {"layer": [layer.at for _, layer in kept._all(self.film)], "heard": [one.tag for one in self.film.sounds], "song": paper.tags(self.text, "music")}

    def _became(self, text, at=None, gone=False):
        """The document is another, in which one thing was changed: where all the others stand is known all the same. A layer that left
        its shot, and a sound, is the last of its kind now."""
        before = self._lists()
        was = self.film
        self._now(text)
        after, to = self._lists(), {}
        for kind, had in before.items():
            has = after[kind]
            if at in had:
                own = had.index(at)
                if gone:
                    had = [one for one in had if one != at]
                elif (kind == "layer" and len(self.film.over) > len(was.over)) or (kind == "heard" and was.sounds[own].shot is not None and self.film.sounds[-1].shot is None and sum(o.shot is None for o in self.film.sounds) > sum(o.shot is None for o in was.sounds)):
                    had = [*(one for one in had if one != at), at]
            if len(had) != len(has):
                raise Unclear("what was changed is not to be found again")
            to |= zip(had, has)
        self.at = {one: to[place] for one, place in self.at.items() if place in to}

    def _find(self, element_id):
        one = self.inside.get(element_id) if isinstance(element_id, str) else None
        if one is None:
            raise ProjectError("element_not_found", "找不到這個元件，請重新讀取影片。", status_code=404)
        return one

    def do(self, changes):
        """changes: as film_elements.edit takes them."""
        order, gone_shots, lengths, rows = None, [], {}, []
        for said in changes:
            if "order" in said or "shot" in said:
                if set(said) == {"order"}:
                    order = self._order(said["order"])
                elif set(said) == {"shot", "gone"} and said["gone"] is True and said["shot"] in self.shots:
                    gone_shots.append(self.shots[said["shot"]])
                else:
                    raise ProjectError("command_invalid", "片段的格式不正確。", status_code=422)
                continue
            one = self._find(said.get("id"))
            rows.append((one, self._checked(one, {k: v for k, v in said.items() if k != "id"})))
        self._take_up_captions([one for one, _ in rows if "words" in one["can"]])
        for one, _ in rows:
            if (place := one.get("stands", one.get("tag"))) is not None and one["id"] not in self.at:
                self.at[one["id"]] = place
        # What goes comes last, so that nothing looks for it any more.
        for one, said in sorted(rows, key=lambda row: bool(row[1].get("gone"))):
            if said.get("gone"):
                self._gone(one, said["gone"], lengths)
            else:
                self._changed(one, said)
        self._arrange(order, gone_shots, lengths)

    def _checked(self, one, said):
        """What is asked of one thing, if it is something a person may do to it (elements.CAN)."""
        from .film_elements import _style, _with_html

        can = one["can"]
        facts = {fact["is"] for fact in one.get("facts") or ()} | set(one.get("does") or ()) | ({"camera"} if "camera" in (one.get("does") or ()) else set())
        if "gone" in said:
            if set(said) != {"gone"} or "gone" not in can or not (said["gone"] is True or one["kind"] == "shot" and said["gone"] in facts):
                raise ProjectError("command_invalid", "這個東西不能這樣拿掉。", status_code=422)
            return said
        made, left = {}, set(said)
        if left & {"by", "from", "style"}:
            left -= {"by", "from", "style"}
            if "place" not in can:
                raise ProjectError("element_held", "這個元件沒有固定的位置，不能直接移動。請記一筆注記交給 AI。", status_code=422)
            for pair in (said.get("by"), said.get("from")):
                if not isinstance(pair, list) or len(pair) != 2 or not all(_number(v) and abs(v) <= 20_000 for v in pair):
                    raise ProjectError("command_invalid", "元件的位置格式不正確。", status_code=422)
            style = _style(_with_html(one, self.text), said.get("style"))
            if style.get("type") == (letters.checked(one["type"]) if one.get("type") else {}):
                style.pop("type")
            if any(said["by"]) or style:
                made |= {"by": tuple(said["by"]), "from": said["from"], "style": style}
        if left & {"start_frame", "duration_frames"}:
            left -= {"start_frame", "duration_frames"}
            start, long = said.get("start_frame", one["start_frame"]), said.get("duration_frames", one["duration_frames"])
            if "when" not in can or not _whole(start) or not _whole(long) or not 0 <= start < self.frames or not 1 <= long <= self.frames:
                raise ProjectError("command_invalid", "元件的時間格式不正確。", status_code=422)
            if (start, long) != (one["start_frame"], one["duration_frames"]):
                made["when"] = (start, long)
        if "gain" in left:
            left.remove("gain")
            if "gain" not in can or not _number(said["gain"]) or not -60 <= said["gain"] <= 20:
                raise ProjectError("command_invalid", "聲音的設定格式不正確。", status_code=422)
            if abs(said["gain"] - one.get("gain", 0)) > 0.05:
                made["gain"] = round(float(said["gain"]), 1)
        if "words" in left:
            left.remove("words")
            if "words" not in can or not isinstance(said["words"], str) or not said["words"].strip() or len(said["words"]) > 200:
                raise ProjectError("command_invalid", "字幕不能空白，也不能太長。", status_code=422)
            if said["words"].strip() != one.get("text"):
                made["words"] = said["words"].strip()
        if left or not said:
            raise ProjectError("command_invalid", "這個元件不能這樣改。", status_code=422)
        return made

    def _order(self, items):
        order = [self.shots.get(one) for one in items if isinstance(one, str)] if isinstance(items, list) else []
        if len(order) != len(self.film.shots) or set(order) != {s.name for s in self.film.shots}:
            raise ProjectError("command_invalid", "片段的順序不完整，請重新讀取影片。", status_code=422)
        return order

    def _take_up_captions(self, some):
        """A caption of what is said has no tag of its own: its line stands in its shot from now on, as it was seen."""
        if not some:
            return
        text, found = captions.by_hand(self.text, self.film, self.job.book, [one["start_frame"] / one_film.RATE for one in some])
        self._now(text)
        for one in some:
            near = min(found, key=lambda at: abs(at - one["start_frame"] / one_film.RATE), default=None)
            if near is None or abs(near - one["start_frame"] / one_film.RATE) > 0.1:
                raise ProjectError("element_not_found", "找不到這句字幕，請重新讀取影片。", status_code=404)
            self.at[one["id"]] = next(layer.at for _, layer in kept._all(self.film) if layer.name == found[near])

    def _row(self, one, **more):
        """What was done to a thing, as it is told."""
        name = one["name"]
        if "words" in one["can"]:
            shot, layer = next((s, l) for s, l in kept._all(self.film) if l.at == self.at[one["id"]])
            return {"id": f"in-layer/{shot or 'over'}/{layer.name}", "name": layer.name, "text": one.get("text", ""), "shot": shot, "start_frame": one["start_frame"], "duration_frames": one["duration_frames"], **more}
        return {"id": one["id"], "name": name, "text": one.get("text") or (name if "tag" in one else ""), "shot": one.get("shot"), "start_frame": one["start_frame"], "duration_frames": one["duration_frames"], **({"sound": True} if "tag" in one else {}), **more}

    def _changed(self, one, said):
        if not said:
            return
        at = self.at[one["id"]]
        if "tag" in one:
            row = {}
            if "gain" in said:
                self._became(paper.heard(self.text, at, {"gain": said["gain"]}), at)
                row["gain"] = said["gain"]
            if "when" in said:
                start, long = said["when"]
                file = next((m.get("song") for m, tag in zip(self.film.music, paper.tags(self.text, "music")) if tag == self.at[one["id"]]), None) or next((o.file for o in self.film.sounds if o.tag == self.at[one["id"]]), None)
                long = one["duration_frames"] / one_film.RATE if long == one["duration_frames"] else long / one_film.RATE
                self._became(hand.heard_when(self.text, self.film, self.at[one["id"]], (self.known.get("sounds") or {}).get(file), start / one_film.RATE, long), self.at[one["id"]])
                row["to_frame"] = start
                if said["when"][1] != one["duration_frames"]:
                    row["when"] = [[one["start_frame"], one["duration_frames"]], [start, said["when"][1]]]
            self.told.append(self._row(one, **row))
            return
        row = {}
        if "words" in said:
            source = next(l.html for _, l in kept._all(self.film) if l.at == at)
            fields = letters.fields(source) or ()
            if len(fields) != 1:
                raise ProjectError("command_invalid", "這句字幕的字不能在這裡改，請記一筆注記交給 AI。", status_code=422)
            words = {fields[0]: said["words"]}
            self._became(paper.changed(self.text, {at: {"words": words}}), at)
            row["style"] = {"words": words}
        if "from" in said:
            dx, dy = said["by"]
            self._became(paper.changed(self.text, {self.at[one["id"]]: {**({"by": (dx, dy)} if dx or dy else {}), **said["style"]}}), self.at[one["id"]])
            row |= {"from": said["from"], "to": [said["from"][0] + dx, said["from"][1] + dy], **({"style": said["style"]} if said["style"] else {})}
        before = self._row(one)
        if "when" in said:
            start, long = said["when"]
            self._became(hand.layer_when(self.text, self.film, self.at[one["id"]], start / one_film.RATE, long / one_film.RATE), self.at[one["id"]])
            row["when"] = [[one["start_frame"], one["duration_frames"]], [start, long]]
        shot = next((s for s, l in kept._all(self.film) if l.at == self.at[one["id"]]), None)
        if shot != before["shot"]:
            # It lies over the film from now on, and is made with whatever it lies over.
            row |= {"was_in": before["shot"], "shot": shot}
        self.told.append({**before, **row})

    def _gone(self, one, what, lengths):
        if one["kind"] == "join":
            self._became(hand.joins_gone(self.text, {one["shot"]}))
            self.told.append(self._row(one, gone=True, what="join"))
        elif one["kind"] == "shot":
            facts = [what] if what is not True else [fact["is"] for fact in one.get("facts") or ()] or ["camera", "speed", "look"]
            for fact in facts:
                clip = self.maker.clips.get(next((s.said.get("clip") for s in self.film.shots if s.name == one.get("shot")), None))
                text, long = hand.fact_gone(self.text, self.film, one.get("shot"), fact, clip and (clip.seconds, clip.still))
                if long is not None and abs(long - next(s.seconds for s in self.film.shots if s.name == one["shot"])) > 0.01:
                    lengths[one["shot"]] = long
                    self.whole = getattr(self, "whole", self.film)
                self._became(text)
                self.told.append(self._row(one, gone=True, what=fact))
        elif "tag" in one:
            row = self._row(one, gone=True)
            self._became(paper.heard(self.text, self.at[one["id"]], {"gone": True}), self.at[one["id"]], gone=True)
            self.told.append(row)
        else:
            row = self._row(one, gone=True, what="layer")
            self._became(hand.layer_gone(self.text, self.film, self.at[one["id"]]), self.at[one["id"]], gone=True)
            self.told.append(row)

    def _arrange(self, order, gone, lengths):
        """The shots in their order, without those that go. order: all of them, or None as they are."""
        now = [s.name for s in self.film.shots]
        wanted = [name for name in order or now if name not in gone]
        if not wanted:
            raise ProjectError("command_invalid", "至少要留一個片段。", status_code=422)
        if wanted == now and not lengths:
            return
        # Where a shot is shorter now, what lies over the film is where it was in the film before.
        film = getattr(self, "whole", None)
        if film is not None:
            film = type(film)(**{**film.__dict__, "over": self.film.over, "sounds": self.film.sounds, "music": self.film.music})
        begins = {name: n for n, name in enumerate(now, 1)}
        text, lost = hand.arranged(self.text, film or self.film, wanted, lengths)
        self._now(text)
        went, along = [*lost["names"]], [_went(*one) for one in lost["went"]]
        for name in gone:
            self.told.append({"id": name, "name": name, "text": tr(f"鏡頭 {begins[name]}", f"shot {begins[name]}"), "shot": None, "gone": True, "what": "clip", "went": went, "along": along, "joins": lost["joins"]})
        if [n for n in now if n not in gone] != wanted:
            self.told.append({"id": "order", "name": "order", "text": "", "shot": None, "order": wanted, "was": [n for n in now if n not in gone], "along": along, "joins": lost["joins"]})


def _went(what, name, words):
    """Something that went because all of the film it belonged to did, as the person knows it."""
    if what == "music":
        return tr("配樂", "the music")
    words = " ".join((words or name).split())[:20]
    return tr(f"聲音「{words}」", f"the sound “{words}”") if what == "sound" else tr(f"「{words}」", f"“{words}”")


def along(told):
    """What went along with what a person took out or moved, though nobody asked for that."""
    return list(dict.fromkeys(one for row in told for one in row.get("along") or ()))


def said_of(told):
    """What was done, in a line, for the list of versions."""
    return _done(told) + _with_it(told)


def said_at_once(told):
    """What the person is told right away where more went than they took out themselves, else None."""
    if not along(told):
        return None
    done = tr("調整順序", "Put the shots in another order") if all("order" in one for one in told) else _done(told)
    return tr(f"已{done}{_with_it(told)}，可復原。", f"{done}{_with_it(told)}. You can undo this.")


def _with_it(told):
    """What went along, as the end of the line of what was done; "" where nothing did."""
    if not (with_it := along(told)):
        return ""
    others = tr("、", ", ").join(with_it[:3]) + (tr(f"等 {len(with_it)} 項", f" and {len(with_it) - 3} more") if len(with_it) > 3 else "")
    # "Took out shot 1 and the music", but "Put the shots in another order and took out the music".
    if all(one.get("gone") or one.get("what") == "join" for one in told):
        return tr(f" 和{others}", f" and {others}")
    return tr(f"並移除{others}", f" and took out {others}")


def _done(told):
    name = lambda one: tr(f"「{(one['text'] or one['name'])[:20]}」", f"“{(one['text'] or one['name'])[:20]}”")
    lines, changed = [], {}  # changed: {a thing: what of it}, told where it was first changed.
    for one in told:
        if one.get("what") == "clip":
            lines.append(tr(f"刪除{one['text']}", f"Took out {one['text']}"))
        elif "order" in one:
            lines.append(tr("換了片段順序", "Put the shots in another order"))
        elif one.get("what") == "join":
            lines.append(tr("刪除轉場", "Took out a transition"))
        elif one.get("what") in _FACTS:
            zh, en = _FACTS[one["what"]]
            lines.append(tr(f"刪除{zh}", f"Took out {en}"))
        elif one.get("gone"):
            lines.append(tr(f"刪除{name(one)}", f"Took out {name(one)}"))
        else:
            did = [
                *([tr("時間", "time")] if one.get("when") or "to_frame" in one else []),
                *([tr("位置", "place")] if one.get("from") != one.get("to") else []),
                *([tr("大小", "size")] if "scale" in (one.get("style") or {}) else []),
                *([tr("顏色", "colours")] if "colours" in (one.get("style") or {}) else []),
                *([tr("字", "words")] if {"type", "words"} & set(one.get("style") or {}) else []),
                *([tr("大小聲", "volume")] if "gain" in one else []),
            ]
            if name(one) not in changed:
                lines.append((name(one),))
            changed[name(one)] = list(dict.fromkeys([*changed.get(name(one), ()), *did]))
    of = lambda who: tr(f"調整{who}的{'、'.join(changed[who])}", f"Changed {who}: {', '.join(changed[who])}")
    lines = list(dict.fromkeys(of(*one) if isinstance(one, tuple) else one for one in lines))
    more = tr(f" 等 {len(lines)} 項", f" and {len(lines) - 3} more") if len(lines) > 3 else ""
    return tr("；" if any("、" in one for one in lines[:3]) else "、", "; ").join(lines[:3]) + more


def together(before, now):
    """What a person did by hand so far: a thing that is changed again keeps the place and the time it first had; one that is out of the
    film is only told to be out."""
    key = lambda one: ("sound", one["id"]) if one.get("sound") else ("fact", one.get("shot"), one["what"], one["name"]) if one.get("what") not in (None, "layer") else (one.get("shot"), one["name"])
    found = {key(one): one for one in before}
    for one in now:
        first = found.pop(key(one), None) or found.pop((one["was_in"], one["name"]) if one.get("was_in") else None, None) or {}
        if one.get("gone") or "order" in one:
            found[key(one)] = {k: v for k, v in one.items() if k not in ("was_in", "was")}
            if one.get("what") == "clip":
                # What was done to things in it went with it.
                found = {k: v for k, v in found.items() if v.get("shot") != one["name"]}
            continue
        style = {**(first.get("style") or {}), **(one.get("style") or {})}
        row = {**{k: v for k, v in first.items() if k in ("from", "to", "when", "to_frame", "gain")}, **one}
        if first.get("from") and one.get("from"):
            row["from"] = first["from"]
        if first.get("when") and one.get("when"):
            row["when"] = [first["when"][0], one["when"][1]]
        row.pop("was_in", None)
        found[key(one)] = {**row, **({"style": style} if style else {})}
    return list(found.values())


def still(row, film, now, frames):
    """What a person did as it stands in the film an AI made of theirs, or None where nothing of it is left there. now: {(shot, name)
    before: (shot, layer) now}. frames(layer, its shot): (its first frame, how many)."""
    if row.get("gone"):
        return row
    if "order" in row:
        there = [s.name for s in film.shots if s.name in row["order"]]
        return row if there == [name for name in row["order"] if name in there] else None
    shot, one, two = now.get((row.get("shot"), row["name"])) or (None, None, None)
    if two is None:
        return None
    words = (row.get("style") or {}).get("words") and elements.words(one.html) == elements.words(two.html)
    if not words and not {"move", "type", "scale", "colours", "designed"} & set(two.said):
        return None
    first, count = frames(two, shot)
    when = {"when": [row["when"][0], [first, count]]} if row.get("when") else {}
    return {**row, **when, "start_frame": first, "duration_frames": count, "shot": shot, "name": two.name, "text": elements.words(two.html)[:200]}


def told_an_ai(rows):
    """What a person did by hand, as whoever changes the film next is told it."""
    where = lambda one: f'{one["name"]} ({one.get("shot") or "over"})'
    out = {"join": "the join into {}", "clip": "the shot {}", "layer": "{}"}
    gone = [out.get(one.get("what"), f"the {one.get('what')} of {{}}").format(one["name"] if one.get("what") == "clip" else one.get("shot") or "the film" if one.get("what") not in (None, "layer") else where(one)) for one in rows if one.get("gone")]
    placed = [one for one in rows if not one.get("gone") and "order" not in one]
    value = {}
    if placed:
        how = "their from, seconds, move, scale, colours, type and designed attributes and what they say stay unless the person asks for something else; fit the rest to them"
        value["placed_by_hand"] = {"what": [where(one) for one in placed], "how": how + ("; so do the at, from, seconds and gain of a sound" if any(one.get("sound") for one in placed) else "")}
    if gone:
        value["taken_out_by_hand"] = {"what": gone, "how": "they stay out, and nothing stands in for them, unless the person asks for them"}
    if any("order" in one for one in rows):
        value["order_by_hand"] = "the shots stand in the order the person gave them; it stays unless they ask for another"
    return value
