"""What Clipen wrote of a version when it was made, said again in the language the page is in now.

The list of versions keeps a line of what was done, in the language of that day. Only Clipen's own lines are known here: what an AI
wrote, and what a person did, stays as it was written, and so does a line that is not known."""

from __future__ import annotations

import re
from functools import cache

from clipen.i18n import english

from .by_hand import _FACTS

_PARTS = (
    ("時間", "time"),
    ("位置", "place"),
    ("大小聲", "volume"),
    ("大小", "size"),
    ("顏色", "colours"),
    ("字", "words"),
)
# Whole lines; {0} is a name or a number and stays as it is.
_LINES = (
    ("沒做出來的鏡頭再做了一次", "Shots that had not come out were made once more"),
    ("講話字幕換成{0}", "Captions of what is said: {0}"),
    ("補上字幕：「{0}」", "Caption written: “{0}”"),
    ("還在製作：先看順序和長度。", "Still being made: the order and the lengths."),
    (
        "剪好了：算好的鏡頭已經是最後的樣子，其他的還是粗剪，算好就換上。",
        "The cut is done: shots that are made are as they will be; the others are still a rough cut and are replaced as they are made.",
    ),
    ("這一版做好了，但 AI 沒有留下說明就停了。", "The film is made, but the AI stopped without an account of it."),
    ("照你的要求", "As you asked"),
    ("程式量到、這一版沒改的：{0}", "Measured by Clipen and left as it is: {0}"),
    ("這一輪拿掉的元件：{0}", "Taken out of the film this time: {0}"),
    (
        "你選的封面那一格被剪掉了，換了一格。",
        "The picture you chose for the cover was cut away, so another one is the cover now.",
    ),
    (
        "這台 Mac 沒有開成系統層的毛片保護，這次只靠 Clipen 自己的限制。",
        "This Mac did not switch on its own protection of the footage, so only Clipen's limits held this time.",
    ),
    (
        "這台 Mac 沒有開成系統層的毛片保護，這次只靠 Clipen 自己的限制。剪完比對過，毛片的大小和時間都沒變。",
        "This Mac did not switch on its own protection of the footage, so only Clipen's limits held this time. Compared afterwards, the footage has the size and dates it had.",
    ),
    (
        "AI 工作的時候，有毛片檔案變了或不見了。請先檢查原檔，再繼續剪。",
        "While the AI worked, a footage file changed or went away. Look at your originals before going on.",
    ),
    ("沒畫出來，還留在時間軸上：{0}", "Not drawn, and still on the timeline: {0}"),
    (
        "第 {0} 顆鏡頭的效果沒做出來，先放原本的畫面。在時間軸點它，可以再做一次。",
        "What was drawn in shot {0} could not be made: the bare footage stands there. Press it on the timeline to make it once more.",
    ),
    (
        "配樂還沒找到，這一版先沒有配樂。找到後在「配樂」裡選。",
        "The music is still being looked for, so this version has none. Choose it under Music once it is there.",
    ),
    ("沒有找到能用的配樂，這一版沒有配樂。", "No usable music was found, so this version has none."),
    (
        "找到 {0} 首配樂，AI 沒有用。在「配樂」裡可以選。",
        "{0} songs were found and the AI used none. You can choose one under Music.",
    ),
    ("聲音沒有全部接上，畫面都在。", "Not all of the sound could be put together; the picture is all there."),
    ("AI 沒有在時間內交片，這是它停下時的樣子。", "The AI ran out of time; this is the film as it stood."),
    ("AI 沒有交片就停了，這是它停下時的樣子。", "The AI stopped without handing over; this is the film as it stood."),
    (
        "配樂{0}的授權狀態未確認。公開影片前，請到歌曲的來源頁確認可不可以用；連結在「影片資訊與配樂來源」。",
        "The licence of {0} is not confirmed. Before publishing, check on the song's own page that you may use it; the link is under Film details.",
    ),
)
# How a list of names is written in the lines whose names stand in one.
_LISTED = {"沒畫出來", "第 {0} 顆", "配樂{0}的"}


@cache
def _known(to_english):
    found = []
    for zh, en in _LINES:
        old, new = (zh, en) if to_english else (en, zh)
        found.append(
            (
                re.compile(re.escape(old).replace(re.escape("{0}"), "(.+)"), re.DOTALL),
                new,
                any(zh.startswith(one) for one in _LISTED),
            )
        )
    return found


def _names(text, to_english):
    if to_english:
        text = re.sub(r"」、「", "”, “", text) if "」、「" in text else text
        text = re.sub(r" 等 (\d+) 個$", lambda m: f" and {int(m[1]) - 6} more", text)
        return text.replace("「", "").replace("」", "").replace("”, “", ", ").replace("、", ", ")
    text = re.sub(r" and (\d+) more$", lambda m: f" 等 {int(m[1]) + 6} 個", text)
    return text.replace(", ", "、")


def _by_hand(text, to_english):
    """A line of what a person did (by_hand.said_of), or None where it is none."""
    a, b = ("「", "」") if to_english else ("“", "”")
    name = lambda words: f"“{words}”" if to_english else f"「{words}」"
    facts = (
        {zh: en for zh, en in _FACTS.values()} | {"推近": "the zoom"}
        if to_english
        else {en: zh for zh, en in _FACTS.values()}
    )
    parts = dict(_PARTS) if to_english else {en: zh for zh, en in _PARTS}
    end = r"(?=[、；]| 等 \d+ 項| 和|並移除|$)" if to_english else r"(?=; | and |$)"
    some = "|".join(map(re.escape, sorted(parts, key=len, reverse=True)))
    # [(what it is written as, what is made of it)]
    kinds = (
        (rf"刪除轉場{end}", lambda m: "Took out a transition")
        if to_english
        else (rf"Took out a transition{end}", lambda m: "刪除轉場"),
        (rf"換了片段順序{end}", lambda m: "Put the shots in another order")
        if to_english
        else (rf"Put the shots in another order{end}", lambda m: "換了片段順序"),
        (rf"刪除鏡頭 (\d+){end}", lambda m: f"Took out shot {m[1]}")
        if to_english
        else (rf"Took out shot (\d+){end}", lambda m: f"刪除鏡頭 {m[1]}"),
        (
            ("刪除" if to_english else "Took out ") + f"({'|'.join(map(re.escape, facts))}){end}",
            lambda m: f"Took out {facts[m[1]]}" if to_english else f"刪除{facts[m[1]]}",
        ),
        (
            ("刪除" if to_english else "Took out ") + f"{a}(.*?){b}{end}",
            lambda m: f"Took out {name(m[1])}" if to_english else f"刪除{name(m[1])}",
        ),
        (
            rf"調整{a}(.*?){b}的((?:{some})(?:、(?:{some}))*){end}",
            lambda m: f"Changed {name(m[1])}: {', '.join(parts[one] for one in m[2].split('、'))}",
        )
        if to_english
        else (
            rf"Changed {a}(.*?){b}: ((?:{some})(?:, (?:{some}))*){end}",
            lambda m: f"調整{name(m[1])}的{'、'.join(parts[one] for one in m[2].split(', '))}",
        ),
    )
    at, lines = 0, []
    while True:
        for pattern, made in kinds:
            if found := re.compile(pattern, re.DOTALL).match(text, at):
                lines.append(made(found))
                at = found.end()
                break
        else:
            return None
        if step := re.compile("[、；]" if to_english else r"; ").match(text, at):
            at = step.end()
            continue
        break
    more = re.compile(r" 等 (\d+) 項" if to_english else r" and (\d+) more").match(text, at)
    if more:
        at = more.end()
    with_it = _went(text[at:], to_english)
    if with_it is None:
        return None
    if to_english:
        return "; ".join(lines) + (f" and {int(more[1]) - 3} more" if more else "") + with_it
    return (
        ("；" if any("、" in one for one in lines) else "、").join(lines)
        + (f" 等 {int(more[1]) + 3} 項" if more else "")
        + with_it
    )


def _went(text, to_english):
    """What went along with it (by_hand.along), "" where nothing is said of that, or None where it is something else."""
    if not text:
        return ""
    found = re.fullmatch(
        r"( 和|並移除)(.+?)(?:等 (\d+) 項)?" if to_english else r"( and took out | and )(.+?)(?: and (\d+) more)?",
        text,
        re.DOTALL,
    )
    if found is None:
        return None
    one = r"(配樂)|(聲音)?「(.*?)」(?=、|$)" if to_english else r"(the music)|(the sound )?“(.*?)”(?=, |$)"
    some = [
        ("the music" if to_english else "配樂")
        if m[1]
        else (("the sound " if m[2] else "") + f"“{m[3]}”" if to_english else ("聲音" if m[2] else "") + f"「{m[3]}」")
        for m in re.finditer(one, found[2], re.DOTALL)
    ]
    if to_english:
        begins = " and " if found[1] == " 和" else " and took out "
        return f"{begins}{', '.join(some)}{f' and {int(found[3]) - 3} more' if found[3] else ''}"
    begins = " 和" if found[1] == " and " else "並移除"
    return f"{begins}{'、'.join(some)}{f'等 {int(found[3]) + 3} 項' if found[3] else ''}"


def again(text):
    """The line in the language of whoever reads it now, where it is one of Clipen's own; else as it is."""
    if not isinstance(text, str) or not text:
        return text
    to_english = english()
    for pattern, new, listed in _known(to_english):
        if found := pattern.fullmatch(text):
            return new.format(*(_names(one, to_english) if listed else one for one in found.groups()))
    return _by_hand(text, to_english) or text


def report_again(report):
    """The account of a version, with what Clipen itself added to it said again."""
    said = dict(report)
    for key in ("notices", "lacking", "open", "otherwise"):
        if isinstance(said.get(key), list):
            said[key] = [again(one) for one in said[key]]
    if isinstance(said.get("changes"), list):
        said["changes"] = [
            {**one, **({"why": again(one["why"])} if isinstance(one.get("why"), str) else {})}
            if isinstance(one, dict)
            else one
            for one in said["changes"]
        ]
    return said | {"summary": again(said.get("summary"))}
