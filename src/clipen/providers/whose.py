"""Whether an AI's program is signed in to the account it was signed in to before. People change accounts outside Clipen, and what was read
of the one's plan says nothing of the other's. The program is asked who it is signed in as, never for what it signs in with, and the answer
is not kept: only a mark that tells whether the next one is the same. Antigravity's program does not tell."""

from __future__ import annotations

import hashlib
import json
import secrets
from pathlib import Path

_KEPT = "signed-in-as.json"
_MOST = 6  # accounts of one AI that are known again


def number(attempt_root: Path, provider_id: str, who: str | None) -> str | None:
    """Clipen's own number for an account, the same each time somebody signs in to it; it says nothing of the account. None where the
    program does not tell who it is."""
    from clipen.editing.production_media import atomic_json

    if not who:
        return None
    path = attempt_root / _KEPT
    try:
        kept = json.loads(path.read_text(encoding="utf-8")) if path.is_file() and not path.is_symlink() else {}
        known = [one for one in kept.get(provider_id) or () if isinstance(one, list) and len(one) == 3]
    except (OSError, ValueError, AttributeError):
        kept, known = {}, []
    mark = lambda salt: hashlib.sha256(f"{salt}:{who}".encode()).hexdigest()
    for salt, digest, name in known:
        if mark(salt) == digest:
            return name
    salt, name = secrets.token_hex(16), secrets.token_hex(8)
    try:
        atomic_json(path, {**(kept if isinstance(kept, dict) else {}), provider_id: [*known, [salt, mark(salt), name]][-_MOST:]})
    except OSError:
        pass  # It is then another number the next time, which only has the plan read anew.
    return name


def of_codex(answer: object) -> str | None:
    """`account/read` of its app server."""
    account = answer.get("account") if isinstance(answer, dict) else None
    return _said(account, "email") if isinstance(account, dict) else None


def of_claude(cli) -> str | None:
    """`claude auth status --json`."""
    try:
        status = json.loads(cli._probe_command("auth", "status", "--json").stdout.decode("utf-8", "replace")[: 64 * 1024])
    except Exception:  # noqa: BLE001 - it is then not known
        return None
    return _said(status, "email", "orgId") if isinstance(status, dict) else None


def _said(value: dict, *names: str) -> str | None:
    parts = [value[name] for name in names if isinstance(value.get(name), str) and value[name]]
    return " ".join(parts).lower() or None
