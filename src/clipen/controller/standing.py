"""Whether the AI Clipen edits with can be used right now.

People install an AI, sign in to it and are signed out again while Clipen stays open, so this is asked again when it
matters: while the page shows that something is missing, and the moment an AI is about to be asked. Whatever needs no AI
(watching, editing by hand, exporting) never waits for the answer."""

import shutil
import threading
import time

from clipen import places
from clipen.i18n import tr
from clipen.projects import ProjectError

from .app import ProviderState, ProviderStatus

# What a person runs or opens where Clipen has no button for it. The app's own are in desktop/app/programs.cjs.
_COMMANDS = {
    "claude": ("claude", "claude auth login", "claude update", "https://claude.com/claude-code"),
    "codex": ("codex", "codex login", "codex update", "https://github.com/openai/codex"),
    "antigravity": ("agy", "agy", "agy update", "https://antigravity.google"),
}
# The page asks again every few seconds while something is missing.
_AGAIN_SECONDS = 4.0


def next_step(status: ProviderStatus) -> str:
    """What the person does about it, in a sentence or two; empty when the AI can be used."""
    name, state = status.name, status.state
    _, sign_in, update, guide = _COMMANDS[status.provider_id]
    if state is ProviderState.READY:
        return ""
    if state is ProviderState.CONFINEMENT_FAILED:
        return tr(
            "Clipen 不會把作品資料交給它，可以換別的 AI。看片、手動修改和匯出不受影響。",
            "Clipen will not give it any project data; use another AI. Watching, editing by hand and exporting still work.",
        )
    if places.desktop_app():
        steps = {
            ProviderState.LOGIN_REQUIRED: ("按右上角的「登入 AI」。", "Press “Sign in to AI” at the top right."),
            ProviderState.UNSUPPORTED: (f"按右上角的「登入 AI」更新 {name}。", f"Press “Sign in to AI” at the top right to update {name}."),
            ProviderState.UNAVAILABLE: (
                f"按右上角的「登入 AI」安裝 {name}，或換別的 AI。",
                f"Press “Sign in to AI” at the top right to install {name}, or use another AI.",
            ),
        }
    else:
        others = [other for other in _COMMANDS if other != status.provider_id]
        zh = " 或 ".join(f"clipen {other}" for other in others)
        en = " or ".join(f"clipen {other}" for other in others)
        steps = {
            ProviderState.LOGIN_REQUIRED: (
                f"在終端機執行 {sign_in} 登入，好了會自己接上，不用重開 Clipen。",
                f"Run {sign_in} in a terminal. This page notices by itself; no need to restart Clipen.",
            ),
            ProviderState.UNSUPPORTED: (
                f"在終端機執行 {update} 更新，好了會自己接上，不用重開 Clipen。",
                f"Run {update} in a terminal. This page notices by itself; no need to restart Clipen.",
            ),
            ProviderState.UNAVAILABLE: (
                f"照 {guide} 裝好並登入，這裡會自己接上。要換別的 AI，先關掉 Clipen，再執行 {zh}。",
                f"Install it from {guide} and sign in; this page notices by itself. For another AI, quit Clipen and run {en}.",
            ),
        }
    return tr(*steps[state]) + tr("看片、手動修改和匯出不受影響。", " Watching, editing by hand and exporting still work.")


class Standing:
    """`probe(provider_id)` looks at one AI; `changed(status)` hears of every change."""

    def __init__(self, status: ProviderStatus, probe, changed=lambda status: None) -> None:
        self._status, self._probe, self._changed = status, probe, changed
        self._looked = 0.0
        self._looking = threading.Lock()

    @property
    def now(self) -> ProviderStatus:
        return self._status

    def ready(self) -> bool:
        return self._status.state is ProviderState.READY

    def use(self, status: ProviderStatus) -> None:
        """Another AI, looked at a moment ago."""
        self._status = status

    def look(self, *, surely: bool = False) -> ProviderStatus:
        """Ask again. Not `surely`: only while something is missing, not too often, and only what is quick to ask."""
        with self._looking:
            before = self._status
            if not surely and (
                self.ready() or time.monotonic() - self._looked < _AGAIN_SECONDS or not self._may_have_changed(before)
            ):
                return before
            found = self._probe(before.provider_id)
            self._looked = time.monotonic()
            # Another AI may have been picked meanwhile.
            if self._status is before and found != before:
                self._status = found
                self._changed(found)
            return self._status

    @staticmethod
    def _may_have_changed(status: ProviderStatus) -> bool:
        program = shutil.which(_COMMANDS[status.provider_id][0])
        if program is None:
            return status.state is not ProviderState.UNAVAILABLE
        if status.provider_id == "antigravity" and status.state is ProviderState.LOGIN_REQUIRED:
            # Its full look asks the maker's service for the quota.
            from clipen.providers.antigravity import signed_in_quietly

            return signed_in_quietly(program)
        return True

    def need(self) -> None:
        """Called right before an AI is asked for something. The person may have put it right since the last look."""
        if self.ready() or self.look(surely=True).state is ProviderState.READY:
            return
        status = self._status
        raise ProjectError("provider_not_ready", tr(status.message) + tr("。", ". ") + next_step(status), status_code=503)
