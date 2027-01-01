"""Read-only account details for the status bar: which model runs and how much quota is left.

Nothing here invokes a model or spends quota. Codex answers live through its
local app server, Claude Code through a question its program is asked without
being given a message, Antigravity through a command of its own.
"""

from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Mapping

from .model_selection import offered, valid_model_id
from .windows import terminate_tree

_SNAPSHOT = "claude-account.json"
_WINDOWS = {300: "five_hour", 10080: "weekly"}


def _rpc(
    binary: str, environment: Mapping[str, str], requests: list[tuple[str, dict | None]], timeout: float
) -> dict[int, dict]:
    """Ask `codex app-server` a few JSON-RPC questions and return the answers by request id."""
    process = subprocess.Popen(
        [binary, "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=dict(environment),
        text=True,
        bufsize=1,
        # Installed through npm, `codex` is a script that starts the real program: a group of its own lets
        # both be stopped, and stopping only the script left the program running for good.
        start_new_session=os.name == "posix",
    )
    lines: queue.Queue[str | None] = queue.Queue()

    def read() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    answers: dict[int, dict] = {}
    deadline = time.monotonic() + timeout
    try:

        def send(message: dict) -> None:
            assert process.stdin is not None
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            process.stdin.flush()

        def wait(identifier: int) -> dict | None:
            while (left := deadline - time.monotonic()) > 0:
                try:
                    line = lines.get(timeout=left)
                except queue.Empty:
                    return None
                if line is None:
                    return None
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if message.get("id") == identifier:
                    return message
            return None

        send({"id": 0, "method": "initialize", "params": {"clientInfo": {"name": "clipen", "version": "1"}}})
        if wait(0) is None:
            return answers
        send({"method": "initialized"})
        for identifier, (method, params) in enumerate(requests, 1):
            send({"id": identifier, "method": method, **({} if params is None else {"params": params})})
            answer = wait(identifier)
            if answer is not None and isinstance(answer.get("result"), dict):
                answers[identifier] = answer["result"]
    except (OSError, ValueError):
        pass
    finally:
        _stop(process, environment)
    return answers


def _stop(process: subprocess.Popen, environment: Mapping[str, str]) -> None:
    """Ends an app server and whatever it started, however it was installed."""
    try:
        # No more questions: the server ends by itself when its input closes.
        process.stdin.close()
    except OSError:
        pass
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            process.kill()
    else:
        terminate_tree(process.pid, environment)
        process.kill()
    process.wait(timeout=5)


def _let_end(process: subprocess.Popen, environment: Mapping[str, str], wait: float = 3.0) -> None:
    """The program ends by itself once nobody asks it any more. Claude Code first notes when it read the figures it gave: ended the
    moment it answers, it never does, and figures of just now are taken for those of its last note, however long ago that was."""
    try:
        process.stdin.close()
        process.wait(timeout=wait)
    except (OSError, subprocess.TimeoutExpired):
        pass
    _stop(process, environment)


def _window(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    used, minutes, resets = value.get("usedPercent"), value.get("windowDurationMins"), value.get("resetsAt")
    number = lambda one: isinstance(one, (int, float)) and not isinstance(one, bool)
    if not number(used):
        return None
    return {
        # A minute more or less than five hours is still that window.
        "kind": next((kind for length, kind in _WINDOWS.items() if number(minutes) and abs(minutes - length) <= length / 100), "other"),
        "minutes": round(minutes) if number(minutes) else None,
        **percent(used),
        "resets_at": round(resets) if number(resets) and resets > 0 else None,
    }


def percent(used: float) -> dict:
    """What the page shows, and what was told where that is finer: a round is measured by the difference."""
    shown, exact = max(0, min(100, round(used))), max(0.0, min(100.0, round(float(used), 3)))
    return {"used_percent": shown, **({"exact": exact} if exact != shown else {})}


def _codex_limits(answer: dict | None, model: str | None) -> tuple[dict | None, list[dict]]:
    """The plan's own limit, and the windows of the one that the running model has beside it. Codex tells every limit it counts by
    its name (`rateLimitsByLimitId`); `rateLimits` alone is what older ones tell, and it may be any of them."""
    single, named = (answer or {}).get("rateLimits"), (answer or {}).get("rateLimitsByLimitId")
    limits = {key: one for key, one in named.items() if isinstance(one, dict)} if isinstance(named, dict) else {}
    own = limits.get("codex") or next((one for one in limits.values() if one.get("limitId") == "codex"), None)
    if own is None and isinstance(single, dict):
        own = single
    plain = lambda name: re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    windows = []
    for one in limits.values():
        name = one.get("limitName")
        if one is not own and one.get("limitId") != (own or {}).get("limitId", "codex") and name and model and plain(name) == plain(model):
            windows += [{**w, "model": name} for w in (_window(one.get("primary")), _window(one.get("secondary"))) if w]
    return own, windows


_MODELS: dict[str, tuple[float, list[dict]]] = {}
_MODELS_LOCK = threading.Lock()


def _models(data: object) -> list[dict]:
    if not isinstance(data, list):
        return []
    return [
        {
            "model": m.get("model") or m.get("id"),
            "name": m.get("displayName") or m.get("model"),
            "default": bool(m.get("isDefault")),
            "default_effort": m.get("defaultReasoningEffort"),
            "efforts": [
                e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts") or [] if isinstance(e, dict)
            ],
        }
        for m in data
        if isinstance(m, dict) and isinstance(m.get("model") or m.get("id"), str)
    ]


def available_models(binary: str | Path, environment: Mapping[str, str], ttl: float = 600.0) -> list[dict]:
    """Models this Codex account can run, cached for a few minutes."""
    key = str(binary)
    with _MODELS_LOCK:
        cached = _MODELS.get(key)
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
    models = _models((_rpc(key, environment, [("model/list", {})], 10.0).get(1) or {}).get("data"))
    with _MODELS_LOCK:
        # An empty answer is kept briefly too, so a slow app server delays one run, not each one.
        _MODELS[key] = (time.monotonic() - (ttl - 60 if not models else 0), models)
    return models


def resolve_codex_model(
    preferences: tuple[str | None, str | None], models: list[dict], chosen_effort: str | None = None
) -> dict | None:
    """The model and effort a run will use: the user's choice when the account offers it, else the default.
    chosen_effort: picked in Clipen; it goes before the one in Codex's own settings."""
    if not models:
        return None
    wanted, effort = preferences
    default = next((m for m in models if m["default"]), models[0])
    chosen = next((m for m in models if m["model"] == wanted), None)
    model = chosen or default
    applied_effort = next((e for e in (chosen_effort, effort) if e and e in model["efforts"]), None)
    return {
        "id": model["model"],
        "name": model["name"],
        "effort": applied_effort or model["default_effort"],
        "apply_model": chosen is not None,
        "apply_effort": applied_effort is not None,
        "source": "codex_config" if chosen is not None or (applied_effort and applied_effort == effort) else "default",
        "efforts": offered(model["efforts"]),
        "unavailable": wanted if wanted and chosen is None else None,
    }


def codex_account(
    binary: str | Path,
    environment: Mapping[str, str],
    timeout: float = 10.0,
    *,
    model_override: str | None = None,
    effort_override: str | None = None,
    include_models: bool = False,
) -> dict:
    """The model Clipen runs (see resolve_codex_model) and live usage limits."""
    from .codex import codex_preferences

    from .whose import of_codex

    answers = _rpc(str(binary), environment, [("account/rateLimits/read", None), ("model/list", {}), ("account/read", {"refreshToken": False})], timeout)
    models = _models((answers.get(2) or {}).get("data"))
    configured, effort = codex_preferences(environment)
    resolved = resolve_codex_model((model_override or configured, effort), models, effort_override)
    model = (
        None if resolved is None else {key: resolved[key] for key in ("id", "name", "effort", "source", "unavailable")}
    )
    if model_override:
        if model and model["id"] == model_override:
            model["source"] = "clipen"
        else:
            model = {
                "id": model_override,
                "name": model_override,
                # Without the list nothing says it cannot be had, and it is asked for.
                "effort": None if models else effort_override,
                "source": "clipen",
                "unavailable": model_override if models else None,
            }
    quota = None
    limits, of_model = _codex_limits(answers.get(1), model and model["id"])
    if limits is not None:
        windows = [w for w in (_window(limits.get("primary")), _window(limits.get("secondary"))) if w] + of_model
        quota = {
            "source": "live",
            "plan": limits.get("planType") if isinstance(limits.get("planType"), str) else None,
            "windows": windows,
            "limited": bool(limits.get("rateLimitReachedType")),
        }
    result = {"model": model, "quota": quota, **({"whose": who} if (who := of_codex(answers.get(3))) else {})}
    if include_models:
        result["models"] = [{"id": entry["model"], "name": entry["name"] or entry["model"]} for entry in models]
        known = resolved is not None and (not model_override or resolved["id"] == model_override)
        result["efforts"] = resolved["efforts"] if known else []
    return result


def forget(attempt_root: Path) -> None:
    """Somebody else is signed in to an AI now: which models there are, and what Claude said of its limit while it worked, was the one before's."""
    with _MODELS_LOCK:
        _MODELS.clear()
    _CLAUDE_LISTS.clear()
    try:
        (attempt_root / _SNAPSHOT).unlink(missing_ok=True)
    except OSError:
        pass


def record_claude_account(attempt_root: Path, events: list[dict], requested: str | None = None) -> None:
    """Keep the model and limit status Claude reported during the last attempt."""
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    info = next((e.get("rate_limit_info") for e in reversed(events) if e.get("type") == "rate_limit_event"), None)
    model = init.get("model") if isinstance(init, dict) and isinstance(init.get("model"), str) else None
    if model is None and not isinstance(info, dict):
        return
    snapshot = {"model": model, "requested": requested, "observed_at": int(time.time())}
    if isinstance(info, dict):
        if windows := claude_told(info):
            snapshot["windows"] = windows
        snapshot["limit"] = {
            key: info.get(key)
            for key in ("status", "resetsAt", "rateLimitType")
            if isinstance(info.get(key), (str, int)) and not isinstance(info.get(key), bool)
        }
    path = attempt_root / _SNAPSHOT
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(snapshot), encoding="utf-8")
    os.replace(temporary, path)


_CLAUDE_WINDOWS = {"five_hour": (300, "five_hour"), "seven_day": (10080, "weekly")}


_WHY = {"claude": "not asked"}


def claude_why() -> str:
    """Why Claude's own figures were not there the last time they were asked for, for a problem report."""
    return _WHY["claude"]


def claude_quota(binary: str | Path, environment: Mapping[str, str], timeout: float = 12.0) -> dict | None:
    """What is left of a Claude plan, as Claude Code's own /usage tells it (`get_usage`, which its SDK marks as one that may change).
    The program is started and asked that alone: it is given no message, so no model answers and nothing is used up. None where
    there is no plan, or it does not tell."""
    # With everything not needed for an answer turned off, Claude Code asks nobody and tells what it was told last, however long ago.
    # So only what is really not wanted is turned off here.
    asking = {k: v for k, v in environment.items() if k != "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"} | {"DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1"}
    told = _claude_usage(binary, asking, timeout)
    limits = (told or {}).get("rate_limits")
    _WHY["claude"] = "it gave no answer" if told is None else "it says there are none for this sign-in" if not told.get("rate_limits_available") else "it answered without them"
    if not isinstance(limits, dict):
        return None
    windows = claude_windows(limits)
    if not windows:
        return None
    plan, seen, unsure = told.get("subscription_type"), _claude_seen(asking), False
    if seen is not None and any(w["resets_at"] and seen < w["resets_at"] - 60 * w["minutes"] <= time.time() < w["resets_at"] for w in windows):
        # Its note is older than a window it tells of: these figures were read after it.
        seen = None
    elif seen is None:
        unsure = True
    old = seen is not None and time.time() - seen > OLD
    if old:
        _WHY["claude"] = f"it gave the figures of {round((time.time() - seen) / 60)} minutes ago"
    return {
        "source": "earlier" if old else "live",
        "plan": plan if isinstance(plan, str) else None,
        "windows": windows,
        "limited": any(w["used_percent"] >= 100 and not w.get("model") for w in windows),
        **({"observed_at": int(seen)} if seen is not None else {}),
        # It gives what it had where it is turned away, and here nothing says whether it was.
        **({"unsure": True} if unsure else {}),
    }


# Figures older than this are said to be from then.
OLD = 180


def _claude_seen(environment) -> float | None:
    """When the figures Claude Code gives were read, by its own note of them: turned away, it gives what it had."""
    folder = environment.get("CLAUDE_CONFIG_DIR") or environment.get("HOME") or environment.get("USERPROFILE")
    try:
        path = Path(folder) / ".claude.json"
        if path.stat().st_size > 32 * 1024 * 1024:
            return None
        at = json.loads(path.read_text(encoding="utf-8"))["cachedUsageUtilization"]["fetchedAtMs"]
        return at / 1000 if isinstance(at, (int, float)) and not isinstance(at, bool) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def claude_told(info: dict) -> list[dict]:
    """The windows Claude tells of while it works (`rate_limit_event`), where one that is used up is worth 1."""
    if isinstance(info.get("unifiedWindows"), dict):
        return claude_windows(info["unifiedWindows"], 100)
    kind = info.get("rateLimitType")
    return claude_windows({kind: info}, 100) if isinstance(kind, str) else []


def claude_windows(limits: dict, share: float = 1) -> list[dict]:
    """The windows as Clipen tells them, shortest first. A weekly one of its own that a model has says which (model).
    share: what the whole of one is worth where it comes: 1 for percent, 100 for a share."""
    from datetime import datetime

    windows = []

    def add(window, minutes, kind, model=None):
        used = window.get("utilization") if isinstance(window, dict) else None
        if not isinstance(used, (int, float)) or isinstance(used, bool):
            return
        when = window.get("resets_at", window.get("resetsAt"))
        try:
            # It may come a moment before the hour (04:59:59.9): cut off it would be told as a minute too early.
            resets = round(when) if isinstance(when, (int, float)) else round(datetime.fromisoformat(str(when).replace("Z", "+00:00")).timestamp())
        except ValueError:
            resets = None
        windows.append({"kind": kind, "minutes": minutes, **percent(used * share), "resets_at": resets, **({"model": model} if model else {})})

    for name, (minutes, kind) in _CLAUDE_WINDOWS.items():
        add(limits.get(name), minutes, kind)
    for name, window in limits.items():
        if isinstance(name, str) and name.startswith("seven_day_") and (model := name.removeprefix("seven_day_")).isalpha():
            add(window, 10080, "weekly", model)
    for one in limits.get("model_scoped") or () if isinstance(limits.get("model_scoped"), list) else ():
        if isinstance(one, dict) and isinstance(name := one.get("display_name") or one.get("model"), str) and re.fullmatch(r"[\w .-]{1,40}", name):
            add(one, 10080, "weekly", name.lower())
    return windows


def _claude_usage(binary, environment, timeout) -> dict | None:
    return _ask_claude(binary, environment, {"subtype": "get_usage", "skip_behaviors": True}, timeout)


_CLAUDE_LISTS: dict[tuple, tuple[float, list[dict]]] = {}


def claude_models(binary: str | Path, environment: Mapping[str, str], timeout: float = 8.0) -> list[dict]:
    """The models this Claude Code offers this account, as its own /model list has them: {id, name, latest, resolved, efforts}.
    `opus` and the like stand for the newest of their family (latest) and say which that is now (resolved, name). Asked as
    the usage is: no message, so no model answers. [] where it does not tell; an older Claude Code knows no such question."""
    try:
        about = Path(binary).stat()
        key = (str(binary), about.st_mtime_ns, about.st_size, environment.get("CLAUDE_CONFIG_DIR"), environment.get("HOME"))
    except OSError:
        return []
    when, known = _CLAUDE_LISTS.get(key, (0.0, []))
    if known and time.monotonic() - when < 600:
        return known
    told = None
    for question in ("list_models", "initialize"):
        told = _ask_claude(binary, environment, {"subtype": question}, timeout)
        if isinstance(told, dict) and isinstance(told.get("models"), list):
            break
    found = []
    for entry in told.get("models") or () if isinstance(told, dict) else ():
        if not isinstance(entry, dict) or not valid_model_id(entry.get("value")):
            continue
        value, resolved = entry["value"], entry.get("resolvedModel")
        resolved = resolved if valid_model_id(resolved) else None
        efforts = entry.get("supportedEffortLevels")
        found.append(
            {
                "id": value,
                "latest": not value.startswith("claude-") and bool(resolved),
                "resolved": resolved,
                "name": short_name(resolved or value),
                "family": entry["displayName"] if isinstance(entry.get("displayName"), str) else short_name(value),
                "efforts": offered([e for e in efforts if isinstance(e, str)]) if isinstance(efforts, list) else None,
            }
        )
    if found:
        _CLAUDE_LISTS[key] = time.monotonic(), found
    return found


def _ask_claude(binary, environment, request: dict, timeout: float) -> dict | None:
    """The answer of the Claude Code program itself to one question of its SDK; no message is given, so no model is asked."""
    question = {"type": "control_request", "request_id": "clipen", "request": request}
    try:
        process = subprocess.Popen(
            [str(binary), "--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
             "--strict-mcp-config", "--tools", "", "--setting-sources", "", "--disable-slash-commands"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(environment), text=True, encoding="utf-8",
            # A folder of nobody's: no project is read in it.
            cwd=tempfile.gettempdir(), start_new_session=os.name == "posix",
        )
    except OSError:
        return None
    ending = threading.Timer(timeout, _stop, (process, environment))
    ending.start()
    try:
        process.stdin.write(json.dumps(question) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            answer = message.get("response") if isinstance(message, dict) and message.get("type") == "control_response" else None
            if isinstance(answer, dict) and answer.get("request_id") == "clipen":
                return answer.get("response") if isinstance(answer.get("response"), dict) else None
        return None
    except (OSError, ValueError):
        return None
    finally:
        ending.cancel()
        try:
            _let_end(process, environment)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        process.stdout.close()


def short_name(model: str) -> str:
    """claude-opus-5-6 reads as Opus 5.6, where it is plain whose it is."""
    return claude_name(model).removeprefix("Claude ")


def claude_name(model: str) -> str:
    """claude-sonnet-5-20261001 reads as Claude Sonnet 5, claude-sonnet-5-5 as Claude Sonnet 5.5, and the same with [1m]
    behind it, the one with room for a million tokens, as Claude Sonnet 5.5 1M."""
    model, _, more = model.partition("[")
    words: list[str] = []
    for word in model.split("-"):
        if word.isdigit() and len(word) == 8:
            continue  # a release date
        if word.isdigit() and words and words[-1].replace(".", "").isdigit():
            words[-1] += "." + word  # the parts of one version number
        else:
            words.append(word.capitalize())
    return " ".join([*words, *([more.rstrip("]").upper()] if more else [])]) or model


def claude_account(
    attempt_root: Path,
    environment: Mapping[str, str] | None = None,
    *,
    model_override: str | None = None,
    effort_override: str | None = None,
    binary: str | Path | None = None,
) -> dict:
    """The model that will run, by Claude Code's settings or the last run, and what is left of the plan: live where binary is given and
    tells it, or else what the last run said of it."""
    from .claude import claude_preferences

    wanted, effort = claude_preferences(environment)
    source = "claude_config" if wanted or effort else "default"
    if model_override:
        wanted, source = model_override, "clipen"
    effort = effort_override or effort
    path = attempt_root / _SNAPSHOT
    try:
        if path.is_symlink() or path.stat().st_size > 4096:
            raise ValueError
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict):
            raise ValueError
    except (OSError, ValueError):
        snapshot = {}
    model = snapshot.get("model")
    # A model chosen after the last run is what the next run uses.
    if wanted and (not isinstance(model, str) or snapshot.get("requested") != wanted):
        model = wanted
    elif not wanted and snapshot.get("requested"):
        model = None
    limit = snapshot.get("limit") if isinstance(snapshot.get("limit"), dict) else {}
    reset = limit.get("resetsAt")
    resets_at = reset if type(reset) is int and reset > 0 else None
    observed = snapshot.get("observed_at") if isinstance(snapshot.get("observed_at"), int) else None
    quota = (
        None
        if not limit or (resets_at is not None and resets_at <= time.time())
        else {
            "source": "last_run",
            "observed_at": observed,
            "plan": None,
            "windows": [w for w in snapshot.get("windows") or () if isinstance(w, dict) and (not w.get("resets_at") or w["resets_at"] > time.time())],
            "limited": limit.get("status") not in (None, "allowed", "allowed_warning"),
            "warning": limit.get("status") == "allowed_warning",
            "resets_at": resets_at,
            "kind": limit.get("rateLimitType") if isinstance(limit.get("rateLimitType"), str) else None,
        }
    )
    told = claude_quota(binary, environment or os.environ) if binary else None
    if (told is None or told["source"] == "earlier") and quota and quota["windows"] and (observed or 0) > ((told or {}).get("observed_at") or 0):
        # What Claude said while it worked is newer than what its program can tell now.
        told = {**quota, "source": "live" if time.time() - observed <= OLD else "earlier"}
    return {
        "model": None
        if not isinstance(model, str)
        else {"id": model, "name": short_name(model), "effort": effort, "source": source, "unavailable": None},
        "quota": told or quota,
    }


_AGY_MODELS: dict[str, tuple[float, list[dict]]] = {}


def _kept_models(cli, timeout) -> list[dict]:
    """The models Antigravity lists, which change with its version and not from minute to minute."""
    when, models = _AGY_MODELS.get(str(cli.binary), (0.0, []))
    if not models or time.monotonic() - when > 600:
        models = cli.models(timeout=timeout)
        if models:
            _AGY_MODELS[str(cli.binary)] = time.monotonic(), models
    return models


def antigravity_account(
    binary: str | Path,
    environment: Mapping[str, str],
    timeout: float = 15.0,
    *,
    model_override: str | None = None,
    include_models: bool = False,
) -> dict:
    """The Antigravity model Clipen will run and live account quota from `agy usage --json`."""
    from .antigravity import AntigravityCliAdapter, antigravity_preferences, effort_names, named_effort, quota_for_model

    cli = AntigravityCliAdapter(binary, environment)
    with ThreadPoolExecutor(2) as pool:
        listed, left = pool.submit(_kept_models, cli, timeout), pool.submit(cli.usage_data, timeout=timeout)
        models, usage = listed.result(), left.result()
    configured, effort = antigravity_preferences(environment)
    by_id = {entry["id"]: entry["name"] for entry in models}
    wanted = model_override or configured
    if wanted:
        source = "clipen" if model_override else "antigravity_config"
        unavailable = wanted if models and wanted not in by_id else None
        model = {
            "id": wanted,
            "name": by_id.get(wanted, wanted),
            "effort": effort,
            "source": source,
            "unavailable": unavailable,
        }
    elif models:
        first = models[0]
        model = {"id": first["id"], "name": first["name"], "effort": effort, "source": "default", "unavailable": None}
    else:
        model = None
    active_id = model["id"] if model else None
    if model:
        model["effort"] = named_effort(model["id"]) or effort
    result: dict = {"model": model, "quota": quota_for_model(usage, active_id)}
    if include_models:
        result["models"] = models
        # Here how hard a model thinks is part of its name: choosing it is choosing the model of that name.
        result["effort_models"] = effort_names(active_id, [entry["id"] for entry in models])
        result["efforts"] = list(result["effort_models"])
    return result
