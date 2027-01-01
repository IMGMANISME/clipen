#!/usr/bin/env python3
"""Stands in for an AI's own program: it is started as Clipen starts `agy`, connects to the tools Clipen gives it, and
makes a small film with them, or changes the one there. No AI, no quota. tests/preflight/start_to_finish.py uses it."""

import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

# What Clipen asks of the program before it gives it anything to do.
ANSWERS = {
    "--version": "9.9.9",
    "--help": "--print --output-format --json-schema --disable-slash-commands --settings --model --effort",
    "usage": '{"status": "SUCCESS", "command": {"data": {"groups": []}}}',
}
if sys.argv[1:2] and sys.argv[1] in ANSWERS:
    print(ANSWERS[sys.argv[1]])
    sys.exit(0)
LOG = Path(os.environ["CLIPEN_PREFLIGHT_LOG"])


def note(*words):
    with LOG.open("a", encoding="utf-8") as out:
        print(*words, file=out)


CONFIG = Path(".agents/mcp_config.json")
if not CONFIG.is_file():
    # Asked one question apart from the edit, with no tools: whoever is shown the bare cut.
    asked = " ".join(sys.argv) + "".join(
        p.read_text(encoding="utf-8", errors="ignore") for p in Path(".").glob("provider-prompt-*")
    )
    point = {"about": "too_long", "shots": [2], "why": "第二顆停太久", "instead": "剪短"}
    answer = {"seems_to_be": "三個測試畫面", "points": [point], "keep": [1], "stands": True}
    # The number printed on each page, as seen_pictures makes it: this stand-in cannot read a picture.
    pages = sorted({(int(n), of) for n, of in re.findall(r"page-(\d+)-([\w-]+)\.png", asked)})
    digits = lambda of, n: str(1000 + int(hashlib.sha256(f"{of}:{n}".encode()).hexdigest()[:8], 16) % 9000)
    if pages:
        answer["pictures"] = [{"page": n, "number": digits(of, n), "shows": "測試"} for n, of in pages]
    note(
        "bare cut",
        "asked" if "film that is only cut" in asked else "NOT ASKED",
        len(list(Path(".").glob("film-*.png"))),
    )
    done = {"status": "SUCCESS", "structured_output": answer, "usage": {"input_tokens": 10, "output_tokens": 5}}
    print(json.dumps({"event": "result", "result": done}), flush=True)
    sys.exit(0)
server = json.loads(CONFIG.read_text())["mcpServers"]["clipen"]
REVIEWS = "clipen.mcp_editing.review" in server["args"]
note("reviewer" if REVIEWS else "started", json.dumps(sys.argv[2:4]))
tools = subprocess.Popen(
    [server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
)
count = 0


def ask(method, params):
    global count
    count += 1
    tools.stdin.write(json.dumps({"jsonrpc": "2.0", "id": count, "method": method, "params": params}) + "\n")
    tools.stdin.flush()
    while True:
        said = json.loads(tools.stdout.readline())
        if said.get("id") == count:
            return said


def call(tool, /, **arguments):
    if tool in CHANGES:
        arguments |= {"expected_revision_id": revision(), "mutation_id": uuid.uuid4().hex}
        arguments.setdefault("summary", "測試")
    said = ask("tools/call", {"name": tool, "arguments": arguments})
    result = said.get("result") or {}
    text = (result.get("content") or [{}])[0].get("text", json.dumps(said.get("error")))
    wrong = bool(result.get("isError") or said.get("error"))
    note("refused" if wrong else "ok", tool, text[:600] if wrong else "")
    print(json.dumps({"event": "tool", "name": tool}), flush=True)
    try:
        return json.loads(text) if not wrong else {}
    except ValueError:
        return {}


def revision():
    status = json.loads(ask("tools/call", {"name": "get_edit_status", "arguments": {}})["result"]["content"][0]["text"])
    return (status.get("run") or status)["current_revision_id"]


CHANGES = {"replace_sequence", "trim_clip", "finish_edit", "reorder_clips"}
CHANGES |= {"mark", "set_speed", "set_camera", "join_shots", "set_look", "draw"}
ask(
    "initialize",
    {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "preflight", "version": "1"}},
)
note("tools", len(ask("tools/list", {})["result"]["tools"]))


def over(said):
    tools.stdin.close()
    tools.wait(20)
    done = {"status": "SUCCESS", "response": said, "usage": {"input_tokens": 10, "output_tokens": 5}}
    print(json.dumps({"event": "result", "result": done | ({"structured_output": {}} if REVIEWS else {})}), flush=True)
    note("ended")
    sys.exit(0)


if REVIEWS:
    # The AI that says whether the finished film may go out: it has these few tools and no others.
    film = call("watch_film")
    seen = {
        "story": "三個測試畫面",
        "feels": "輕鬆",
        "remembers": ["地名"],
        "would_finish": True,
        "leaves_at_seconds": -1,
    }
    seen |= {"trouble": [], "works": [], "words": [], "made": "finished"}
    handed = call("say_what_you_saw", **seen)
    call("check_film", what=["footage", "words", "sound"])
    places = [
        {"number": p["number"], "holds": "yes", "why": "他要的就是測試片", "their_words": "", "short": ""}
        for p in handed.get("to_answer") or ()
    ]
    asks = [
        {
            "their_words": handed.get("asked_for") or "剪一支測試片",
            "holds": "yes",
            "evidence": "整支都是測試畫面",
            "short": "",
        }
    ]
    call("give_verdict", asked="一支測試片", asks=asks, measured=places, lacking=[], passes=True)
    over("done")
status = call("get_edit_status")
again = "latest_revision_request" in json.dumps(status)
if not again:
    seen = call("survey_source_media")
    note("speech", json.dumps([s.get("speech") for s in seen["sources"]], ensure_ascii=False))
    made = call(
        "register_source_range",
        ranges=[
            {
                "version_id": s["version_id"],
                "stream_index": s["stream_index"],
                "start_offset_seconds": 1,
                "duration_seconds": 6,
                "description": "測試畫面",
            }
            for s in seen["sources"]
        ],
    )
    ids = [c["candidate"]["candidate_id"] for c in made["candidates"]]
    call("watch_footage", shots=[{"candidate_id": i, "to_seconds": 5} for i in ids])
    call("recognise_speech")
    step = lambda tool, **given: {"tool": tool, "arguments": {"summary": "測試", **given}}  # noqa: E731
    go = lambda *calls: call("run_together", calls=list(calls), back="film")  # noqa: E731
    bare = go(
        step(
            "replace_sequence",
            clips=[{"candidate_id": i, "start_offset_seconds": 0, "duration_seconds": 5} for i in ids],
        )
    )
    if song := re.search(r'"asset_id": "(fa_\w+)"', json.dumps(status)):
        quiet = step("set_source_audio", item_ids=["#1", "#2", "#3"], mode="mute", gain_db=0)
        song = {"item_id": "#1", "asset_id": song[1], "layer_id": "music", "start_frame": 0, "duration_frames": 450}
        bare = go(quiet, step("place_audio", **song, source_offset_seconds=0, gain_db=-5, duck=False, fade_seconds=0.5))
    note(
        "bare cut back",
        json.dumps({k: bare.get(k) for k in ("steps", "before_delivery", "pictures")}, ensure_ascii=False)[:500],
    )
    card = {"name": "地名 1", "item_id": "#1", "text": "地名一", "font": "Clipen Chenyu", "room": [0.1, 0.1, 0.5, 0.3]}
    card |= {"from_seconds": 0.5, "seconds": 2.5, "enter": {"by": "letter", "opacity": 0}}
    early = go(step("draw", **card))
    note("drawn too early", json.dumps([r["error"] for r in early["steps"].get("failed", ())]))
    note("cut looked at", json.dumps(call("show_to_fresh_viewer", of="cut"), ensure_ascii=False)[:400])
    corners = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
    mark = {
        "tool": "mark",
        "arguments": {"item_id": "#1", "name": "格子", "kind": "surface", "points": corners, "at": 1},
    }
    second = card | {"name": "地名 2", "item_id": "#3", "text": "地名二"}
    under = {
        "name": "小字",
        "item_id": "#3",
        "text": "SECOND",
        "size": "0.05",
        "beside": {"name": "地名 2", "side": "below"},
    }
    made = go(
        step("draw", **second),
        step("draw", **under, from_seconds=0.5, seconds=2.5),
        step("draw", **card | {"stick": "格子", "blend": "0.4"}),
        step("join_shots", item_id="#1", seconds=0.6, x=-1, open="cut"),
        step("set_look", item_id="#2", contrast="0.1", glow="0.2"),
        step("set_camera", item_id="#2", zoom="1 -> 1.15"),
        step("set_speed", item_id="#2", speed="0: 1, 1: 0.6, end: 1.2"),
        mark,
    )
    note(
        "made",
        json.dumps({k: made.get(k) for k in ("steps", "drawn", "before_delivery", "fix_first")}, ensure_ascii=False)[
            :1500
        ],
    )
    fixed = go(step("draw", name="小字", colour="#ffcc00"))
    note("mended", json.dumps(fixed, ensure_ascii=False)[:700])
else:
    call(
        "trim_clip",
        item_id="#1",
        start_offset_frames=0,
        duration_frames=int(os.environ.get("CLIPEN_PREFLIGHT_FRAMES", 120)),
    )
    there = call("inspect_graphics")
    note("graphics", json.dumps(there, ensure_ascii=False)[:200])
    cards = re.findall(r'"(?:element|item)_id": "([^"]+)"', json.dumps(there))
if again:
    call("validate_sequence")
    rendered = call("render_preview")
    identifier = (rendered.get("render") or {}).get("render_id")
    call("inspect_preview", render_id=identifier, watch={"from_seconds": 0, "to_seconds": 2})
    page = 0
    while page is not None and page < 10:
        page = call("inspect_preview", render_id=identifier, coverage_page=page).get("next_page")
    shots = [f"#{n + 1}" for n in range(3)]
    call("inspect_cut", item_ids=shots, render_id=identifier)
    call("inspect_mix", render_id=identifier)
report = {"changes": [{"what": "剪好一支測試片", "why": "確認從頭到尾走得完"}]}
note("too early:")
call("finish_edit", summary="測試片", **report)
if not again:
    call("keep_on_purpose", holds=[{"from_seconds": 0, "to_seconds": 15, "reason": "測試畫面"}])
    shown = call("show_to_fresh_viewer")
    note("reached the viewer" if shown.get("shown") else "nobody watched", json.dumps(shown, ensure_ascii=False)[:300])
if again:
    call("inspect_graphics")
    call(
        "review_cut",
        shots=[{"item_id": i, "observation": "看過了", "decision": "keep"} for i in shots],
        text_checks=[{"item_id": i, "evidence": "字看得清楚", "matches": True} for i in cards],
        story_assessment="測試",
        moments=[],
        memorable="測試畫面",
        audio_limitations="測試",
    )
call("validate_sequence")
call("finish_edit", summary="測試片", **report)
over("測試片剪好了。")
