"""What changed between two versions of a film, said the way a person would say it.

Compares stored timeline payloads, so it works for every version ever saved,
whoever made the change.
"""

from clipen.i18n import tr


def _components(payload):
    return {
        item["item_id"]: item
        for track in payload["tracks"]
        if track["track_id"] == "program-components" or track["track_id"].startswith("program-components-")
        for item in track["items"]
    }


def _lanes(payload):
    """Which component lane each graphic is on; a higher lane is drawn on top."""
    tracks = [
        t
        for t in payload["tracks"]
        if t["track_id"] == "program-components" or t["track_id"].startswith("program-components-")
    ]
    return {item["item_id"]: n for n, track in enumerate(tracks) for item in track["items"]}


def _subtitles(payload):
    return {
        item["item_id"]: item
        for track in payload["tracks"]
        if track["track_id"] == "agent-subtitles"
        for item in track["items"]
    }


def _media(payload, kind):
    return [
        item
        for track in payload["tracks"]
        if track["kind"] == kind
        for item in track["items"]
        if item.get("kind") == "media"
    ]


def _name(item):
    first = (item.get("text") or "").split("\n", 1)[0].strip()
    if not first:
        return tr("一個畫面效果", "a graphic")
    shown = f"{first[:18]}{'…' if len(first) > 18 else ''}"
    return tr(f"「{shown}」", f"“{shown}”")


def _clock(frames, payload):
    rate = payload["frame_rate"]
    seconds = round(frames * rate["den"] / rate["num"])
    return f"{seconds // 60}:{seconds % 60:02d}"


def _graphic_change(before, after, styles, recut=False):
    """One sentence for one graphic that is in both versions, or None when it did not change."""
    if before.get("text") != after.get("text"):
        old, new = (item.get("text", "").split("\n", 1)[0] for item in (before, after))
        if old != new:
            return tr(f"把「{old}」改成「{new}」", f"Changed “{old}” to “{new}”")
        return tr(f"改了{_name(after)}的補充文字", f"Changed the supporting text of {_name(after)}")
    if before.get("style_id") != after.get("style_id"):
        old, new = styles.get(before.get("style_id"), {}), styles.get(after.get("style_id"), {})
        old_look, new_look = old.get("look") or {}, new.get("look") or {}
        design = lambda profile: profile.get("html") or profile.get("drawing")
        if new_look and old_look.get("look_id") != new_look.get("look_id") and old.get("html") == new.get("html"):
            return tr(
                f"把{_name(after)}換成「{new_look['name']}」外觀", f"Gave {_name(after)} the “{new_look['name']}” look"
            )
        if new_look and old_look != new_look and old.get("html") == new.get("html"):
            # Said once per look, not once per graphic that follows it.
            return (
                "look",
                new_look["name"],
                old_look.get("fonts") != new_look.get("fonts"),
                old_look.get("colors") != new_look.get("colors"),
            )
        if design(old) != design(new) and design(new):
            return tr(f"重新設計{_name(after)}", f"Redesigned {_name(after)}")
        if old.get("edits") != new.get("edits") and design(new):
            before_edits, after_edits = old.get("edits") or {}, new.get("edits") or {}
            named = {
                "texts": tr("文字", "text"),
                "fonts": tr("字型", "typeface"),
                "sizes": tr("大小", "size"),
                "colors": tr("顏色", "colours"),
            }
            changed = [
                word for kind, word in named.items() if (before_edits.get(kind) or {}) != (after_edits.get(kind) or {})
            ]
            what = (
                tr("、", ", ").join(changed[:-1]) + tr("和", " and ") + changed[-1]
                if len(changed) > 1
                else (changed or [named["colors"]])[0]
            )
            return tr(f"改了{_name(after)}的{what}", f"Changed the {what} of {_name(after)}")
        if (old.get("x"), old.get("y")) != (new.get("x"), new.get("y")) and old and new:
            return tr(f"移動{_name(after)}", f"Moved {_name(after)}")
        if old.get("scale", 1) != new.get("scale", 1):
            larger = new.get("scale", 1) > old.get("scale", 1)
            return tr(
                f"{'放大' if larger else '縮小'}{_name(after)}",
                f"Made {_name(after)} {'larger' if larger else 'smaller'}",
            )
        if old.get("colors") != new.get("colors"):
            return tr(f"換了{_name(after)}的顏色", f"Changed the colours of {_name(after)}")
        if old.get("visual_style_id") != new.get("visual_style_id"):
            return tr(f"{_name(after)}換了樣式", f"Changed the style of {_name(after)}")
        if old.get("font_style_id") != new.get("font_style_id"):
            return tr(f"{_name(after)}換了字體", f"Changed the fonts of {_name(after)}")
        if (old.get("start_offset_frames"), old.get("anchor_item_id")) == (
            new.get("start_offset_frames"),
            new.get("anchor_item_id"),
        ) and not recut:
            return tr(f"調整{_name(after)}", f"Adjusted {_name(after)}")
    # After a new cut every graphic shifts with its shot; that is part of the cut, not news of its own.
    if not recut and (before["start_frame"], before["duration_frames"]) != (
        after["start_frame"],
        after["duration_frames"],
    ):
        return tr(f"調整{_name(after)}出現的時間", f"Retimed {_name(after)}")
    return None


def describe(before, after, styles=None, effects=frozenset()):
    """effects: the added sounds that are sound effects and no song. Short sentences, most noticeable first. Empty when the pictures are the same."""
    styles = styles or {}
    changes = []
    old_cut, new_cut = _media(before, "video"), _media(after, "video")
    recut = [(i["start_frame"], i["duration_frames"], i.get("source")) for i in old_cut] != [
        (i["start_frame"], i["duration_frames"], i.get("source")) for i in new_cut
    ]
    if [(i["start_frame"], i["duration_frames"], i.get("source")) for i in old_cut] != [
        (i["start_frame"], i["duration_frames"], i.get("source")) for i in new_cut
    ]:
        if before["duration_frames"] != after["duration_frames"]:
            lengths = f"{_clock(before['duration_frames'], before)} → {_clock(after['duration_frames'], after)}"
            changes.append(tr(f"重新剪輯，片長 {lengths}", f"Recut, length {lengths}"))
        else:
            changes.append(tr("調整剪輯", "Adjusted the cut"))
    elif [[e for e in i.get("effects", []) if not e.get("effect_id", "").startswith("audio.")] for i in old_cut] != [
        [e for e in i.get("effects", []) if not e.get("effect_id", "").startswith("audio.")] for i in new_cut
    ]:
        changes.append(tr("調整畫面效果或轉場", "Adjusted effects or transitions"))

    def music(cut, of_effects=False):
        return sorted(
            {
                layer.get("asset_id")
                for i in cut
                for e in i.get("effects", [])
                if e.get("effect_id") == "audio.layers"
                for layer in e.get("parameters", {}).get("layers", [])
                if (layer.get("asset_id") in effects) == of_effects
            }
            - {None}
        )

    def sound(cut):
        return [
            [
                e
                for e in i.get("effects", [])
                if e.get("effect_id", "").startswith("audio.") and e.get("effect_id") != "audio.layers"
            ]
            for i in cut
        ]

    # A new cut moves the music with it; only a different song, or new levels on the same cut, is news.
    if music(old_cut) != music(new_cut):
        changes.append(tr("換了配樂", "Changed the music"))
    elif music(old_cut, True) != music(new_cut, True):
        changes.append(tr("換了音效", "Changed the sound effects"))
    elif not changes and (
        sound(old_cut) != sound(new_cut)
        or [e for i in old_cut for e in i.get("effects", []) if e.get("effect_id") == "audio.layers"]
        != [e for i in new_cut for e in i.get("effects", []) if e.get("effect_id") == "audio.layers"]
    ):
        changes.append(tr("調整配樂或聲音", "Adjusted the music or sound"))
    old, new = _components(before), _components(after)
    for key in new.keys() - old.keys():
        changes.append(tr(f"新增{_name(new[key])}", f"Added {_name(new[key])}"))
    for key in old.keys() - new.keys():
        changes.append(tr(f"刪除{_name(old[key])}", f"Removed {_name(old[key])}"))
    looks = {}
    for key in sorted(old.keys() & new.keys(), key=lambda k: new[k]["start_frame"]):
        sentence = _graphic_change(old[key], new[key], styles, recut)
        if isinstance(sentence, tuple):
            _, name, fonts, colours = sentence
            if name not in looks:
                looks[name] = True
                what = (
                    tr("字型和配色", "fonts and colours")
                    if fonts and colours
                    else tr("字型", "fonts")
                    if fonts
                    else tr("配色", "colours")
                )
                changes.append(tr(f"換了「{name}」外觀的{what}", f"Changed the {what} of the “{name}” look"))
            continue
        if sentence is None and not recut and _lanes(before)[key] != _lanes(after)[key]:
            sentence = tr(f"把{_name(new[key])}移到另一軌", f"Moved {_name(new[key])} to another lane")
        if sentence:
            changes.append(sentence)
    old_subtitles, new_subtitles = _subtitles(before), _subtitles(after)
    if old_subtitles != new_subtitles:
        changed = len(old_subtitles.keys() ^ new_subtitles.keys()) + sum(
            old_subtitles[k] != new_subtitles[k] for k in old_subtitles.keys() & new_subtitles.keys()
        )
        changes.append(
            tr(f"修改 {changed} 句字幕", f"Changed {changed} {'caption' if changed == 1 else 'captions'}")
            if changed
            else tr("調整字幕", "Adjusted the captions")
        )
    return changes


def summary(changes, limit=2):
    if not changes:
        return None
    said = changes[:limit]
    # Each is a sentence of its own; in one line only the first keeps its capital.
    shown = tr("、".join(said), ", ".join(said[:1] + [one[:1].lower() + one[1:] for one in said[1:]]))
    more = len(changes) - limit
    return shown + (tr(f"，還有 {more} 處", f", and {more} more") if more > 0 else "")


def by_hand(before, after, styles, touched):
    """The graphics a person changed themselves since the AI's last version, as the AI should re-check them:
    what they set (place, timing, lane, words, colours, look), before and after. Only graphics in both
    versions and among touched (the ones the person edited) are listed."""
    old, new = _components(before), _components(after)
    old_lanes, new_lanes = _lanes(before), _lanes(after)

    def state(item, lane):
        style = styles.get(item.get("style_id"), {})
        return {
            "x": style.get("x", 0),
            "y": style.get("y", 0),
            "start_frame": item["start_frame"],
            "duration_frames": item["duration_frames"],
            "lane": lane,
            "texts": (style.get("edits") or {}).get("texts") or {},
            "colors": (style.get("edits") or {}).get("colors") or {},
            "look_id": (style.get("look") or {}).get("look_id"),
        }

    edits = []
    for key in sorted(touched & old.keys() & new.keys(), key=lambda k: new[k]["start_frame"]):
        was, now = state(old[key], old_lanes[key]), state(new[key], new_lanes[key])
        changed = [
            name
            for name, fields in (
                ("position", ("x", "y")),
                ("timing", ("start_frame", "duration_frames")),
                ("lane", ("lane",)),
                ("words", ("texts",)),
                ("colours", ("colors",)),
                ("look", ("look_id",)),
            )
            if any(was[f] != now[f] for f in fields)
        ]
        if not changed:
            continue
        entry = {
            "element_id": key,
            "element_text": (new[key].get("text") or "").split("\n", 1)[0][:60],
            "changed": changed,
            "before": {k: was[k] for k in was if k not in ("texts", "colors")},
            "after": {k: now[k] for k in now if k not in ("texts", "colors")},
        }
        if "position" in changed:
            dx, dy = now["x"] - was["x"], now["y"] - was["y"]
            # Which way it went on the picture, in plain words, so motion can be checked against it.
            entry["moved"] = (
                " ".join(
                    word
                    for word, amount in ((("right" if dx > 0 else "left"), dx), (("down" if dy > 0 else "up"), dy))
                    if abs(amount) >= 0.01
                )
                or "slightly"
            )
        edits.append(entry)
    return edits
