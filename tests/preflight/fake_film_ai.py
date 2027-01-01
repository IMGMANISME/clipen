#!/usr/bin/env python3
"""Stands in for codex, claude or agy when one film is written (clipen.onefilm): it is started as Clipen starts them, connects to
the tools it is given and makes the calls listed in the file named in the request (SCRIPT:<file>) or in CLIPEN_FILM_SCRIPT, whose calls may
differ for a new film and a change ({"new": [...], "change": [...]}). Two calls are not the tools': ["think", {"seconds": 3}] does nothing for as
long, and ["end", {"says": "...", "code": 1}] stops there as a program does that has nothing more to give. What it did and how long each call took it by its
own clock goes to CLIPEN_FILM_TIMES. No AI, no quota."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

FIRST_LINE = time.time()
for asked, answer in {"--version": "9.9.9", "--help": "--print --output-format --json-schema --disable-slash-commands --settings --model --effort"}.items():
    if sys.argv[1:2] == [asked]:
        print(answer)
        sys.exit(0)
if sys.argv[1:2] == ["usage"]:
    print('{"status": "SUCCESS", "command": {"data": {"groups": []}}}')
    sys.exit(0)


def note(*words):
    if log := os.environ.get("CLIPEN_PREFLIGHT_LOG"):
        with open(log, "a", encoding="utf-8") as out:
            print(*words, file=out)


said, own = sys.argv[1:], Path(".agents/mcp_config.json")
if "--mcp-config" in said:
    kind, server = "claude", json.loads(said[said.index("--mcp-config") + 1])["mcpServers"]["clipen"]
elif own.is_file():
    kind, server = "agy", json.loads(own.read_text())["mcpServers"]["clipen"]
elif not any(v.startswith("mcp_servers.clipen.") for v in said):
    # The second look: pictures and no tools.
    kind = "claude" if "--strict-mcp-config" in said else "codex" if "--output-last-message" in said or "-o" in said else "agy"
    said_of_it = {"says": ["b: 停太久"]}
    shape = " ".join(said) + "".join(p.read_text(encoding="utf-8") for p in Path(".").rglob("*.json") if p.stat().st_size < 20_000)
    if '"designs"' in shape:
        # The style of a finished film, asked for on its own.
        time.sleep(3)
        said_of_it = json.loads(Path(os.environ["CLIPEN_FILM_SCRIPT"]).read_text(encoding="utf-8"))["style"]
        note("wrote a style", len(list(Path(".").rglob("film-*.png"))))
        if kind == "agy" and (pages := sorted(Path(".").rglob("page-*-*.png"))):
            from clipen.providers import seen_pictures

            named = [re.fullmatch(r"page-(\d+)-(.+)", p.stem) for p in pages]
            said_of_it = {seen_pictures.FIELD: [{"page": int(m[1]), "number": str(seen_pictures.number(m[2], int(m[1]))), "shows": "x"} for m in named], **said_of_it}
    else:
        note("looked at the bare cut", len(list(Path(".").rglob("cut-*.png"))))
    if kind == "codex":
        sys.stdin.read()
        Path(next(b for a, b in zip(said, said[1:]) if a in ("-o", "--output-last-message"))).write_text(json.dumps(said_of_it), encoding="utf-8")
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "cached_input_tokens": 0, "output_tokens": 2}}))
    elif kind == "claude":
        sys.stdin.read()
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": said_of_it, "usage": {"input_tokens": 5, "output_tokens": 2}}))
    else:
        print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "structured_output": said_of_it, "usage": {"input_tokens": 5, "output_tokens": 2}}}))
    sys.exit(0)
else:
    set_ = dict(v.split("=", 1) for v in said if v.startswith("mcp_servers.clipen."))
    kind = "codex"
    server = {k: json.loads(set_[f"mcp_servers.clipen.{k}"]) for k in ("command", "args")}
asked = " ".join(said) + "".join(p.read_text(encoding="utf-8", errors="ignore") for p in Path(".").glob("provider-prompt-*"))
if kind != "agy":
    asked += sys.stdin.read()
calls = json.loads(Path((re.search(r"SCRIPT:([\w./-]+)", asked) or [0, os.environ.get("CLIPEN_FILM_SCRIPT")])[1]).read_text(encoding="utf-8"))
if isinstance(calls, dict):
    calls = calls["change" if "The film is there already" in asked else "new"]
note("started", kind)
tools = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def timed(**told):
    if times := os.environ.get("CLIPEN_FILM_TIMES"):
        with open(times, "a", encoding="utf-8") as out:
            print(json.dumps(told), file=out)


def ask(number, method, params):
    tools.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}).encode() + b"\n")
    tools.stdin.flush()
    return json.loads(tools.stdout.readline())["result"]


def started():
    """When the system started this program, which is before Python was ready for its first line."""
    try:
        ticks, up = int(Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]), float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return FIRST_LINE
    return time.time() - (up - ticks / os.sysconf("SC_CLK_TCK"))


began = started()
timed(what="began", at=began)
ask(1, "initialize", {})
there = [t["name"] for t in ask(2, "tools/list", {})["tools"]]
for n, (name, arguments) in enumerate(calls, 3):
    if name == "think":
        time.sleep(arguments["seconds"])
        continue
    if name == "end":
        timed(what="ended", seconds=time.time() - began)
        print(arguments["says"], file=sys.stderr)
        sys.exit(arguments["code"])
    assert name in there, name
    asked_at = time.time()
    result = ask(n, "tools/call", {"name": name, "arguments": arguments})
    timed(what="call", tool=name, at=asked_at, seconds=time.time() - asked_at, refused=result["isError"])
    size = sum(len(c.get("data", "")) for c in result["content"])
    note("refused" if result["isError"] else "ok", name, size, result["content"][0].get("text", "")[:400])
    print(json.dumps({"type": "item.completed", "item": {"type": "note", "text": f"{name} {size} {result['isError']}"}}), flush=True)
tools.stdin.close()
tools.wait()
timed(what="ended", seconds=time.time() - began)
if kind == "codex":
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 9, "cached_input_tokens": 1, "output_tokens": 3}}))
elif kind == "claude":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "done", "usage": {"input_tokens": 9, "output_tokens": 3}}))
else:
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "usage": {"input_tokens": 9, "output_tokens": 3}}}))
