"""Carry on a draft by itself once the AI plan's usage is back.

When an AI run stops at a usage limit, the draft is kept. This watcher works out when the plan's
usage comes back and then continues the draft, but only once the person turned that on for it: it is
off for every draft until they do, and a choice they made for a draft is kept. It never
makes up a time: a provider that says when its limit resets gets a countdown to that moment, and one
that does not is checked again every few minutes.

What each provider tells Clipen:
- Codex answers `account/rateLimits/read` with each window's `resetsAt`, so the time is exact.
- Antigravity answers `agy usage --json` with each bucket's `reset_time`, so the time is exact.
- Claude Code has no usage query; the `rate_limit_event` of the run that stopped carries `resetsAt`,
  so the time is exact when that run reported it and unknown otherwise.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from clipen import usage_data
from clipen.projects import ProjectError

from . import one_film

# How often the plan's usage is looked at again when nobody knows when it resets.
CHECK_SECONDS = 10 * 60
# A provider's limit can take a little while to roll over after the moment it names.
GRACE_SECONDS = 60
# Never start the same draft again sooner than this, whatever the provider says.
MIN_GAP_SECONDS = 5 * 60
# The usage reading is cached for a minute; one taken right after the stop may predate it.
SETTLE_SECONDS = 90
EVENT = "auto_resume"


def reset_time(quota: object, now: float) -> tuple[str, int | None]:
    """('ready', None) when usage is back, ('exact', epoch) when the provider says when, else ('unknown', None)."""
    if not isinstance(quota, dict):
        return "unknown", None
    if quota.get("source") == "last_run":
        at = quota.get("resets_at")
        if quota.get("limited") and type(at) is int and at > now:
            return "exact", at
        return "unknown", None
    windows = [w for w in quota.get("windows") or [] if isinstance(w, dict)]
    full = [w for w in windows if isinstance(w.get("used_percent"), (int, float)) and w["used_percent"] >= 100]
    if not full and not quota.get("limited"):
        return ("ready", None) if windows else ("unknown", None)
    # Every window that ran out has to come back before the AI can work again.
    times = [w.get("resets_at") for w in (full or windows)]
    if times and all(type(at) is int for at in times) and max(times) > now:
        return "exact", max(times)
    return "unknown", None


@dataclass
class _Plan:
    failed_at: str
    next_check: float
    since: float = 0.0
    resume_at: float | None = None
    exact: bool = False
    attempted_at: float | None = None
    error: str | None = None
    # The account whose usage this was worked out from.
    whose: str | None = None


def _epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class AutoResume:
    def __init__(
        self,
        coordinator,
        account: Callable[[], dict] | None,
        *,
        clock: Callable[[], float] = time.time,
        interval: float = 15.0,
    ) -> None:
        self.coordinator = coordinator
        self.repository = coordinator.repository
        self.provider_id = coordinator.provider.provider_id
        self._account = account
        self._clock = clock
        self._interval = interval
        self._plans: dict[tuple[str, str], _Plan] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def use(self, provider_id: str, account: Callable[[], dict] | None) -> None:
        """Another AI edits from now on: only drafts of its own are carried on, by its own usage."""
        with self._lock:
            self.provider_id, self._account = provider_id, account
            self._plans.clear()

    # The person's choice, kept with the run so it outlives the page and Clipen itself.
    def enabled(self, project_id: str, run_id: str) -> bool:
        with self.repository.projects.connect(project_id) as db:
            row = db.execute(
                "SELECT json_extract(payload_json,'$.enabled') AS enabled,json_extract(payload_json,'$.whose') AS whose FROM edit_agent_events WHERE run_id=? AND event_type=? ORDER BY sequence DESC LIMIT 1",
                (run_id, EVENT),
            ).fetchone()
        # Off until the person turns it on, so nobody's usage is spent without their say.
        # What they turned on was for the account that was signed in then: with another one they press for it.
        return row is not None and bool(row["enabled"]) and not self._other(row["whose"])

    def set_enabled(self, project_id: str, run_id: str, enabled: object) -> dict | None:
        if not isinstance(enabled, bool):
            raise ProjectError("auto_resume_invalid", "自動繼續的設定格式不正確。", status_code=422)
        self.repository.get(project_id, run_id)
        who = self._whose()
        self.repository.record_run_event(project_id, run_id, EVENT, {"enabled": enabled, **({"whose": who} if enabled and who else {})})
        if enabled:
            usage_data.used("auto_resume")
        return self.plan(project_id)

    def _whose(self) -> str | None:
        """The account the AI's program is signed in to, as last seen (providers/whose.py)."""
        ask = getattr(self._account, "whose", None)
        return ask() if ask else None

    def _other(self, who: str | None) -> bool:
        return bool(who and (now := self._whose()) and now != who)

    def _waiting(self, project_id: str):
        run = self.repository.latest(project_id)
        if run is None or run.state != "failed" or run.error_code != "provider_usage_limit":
            return None
        if run.provider != self.provider_id or self.repository.production_session(project_id, run.run_id) is None:
            return None
        if not one_film.is_one(self.repository, project_id, run.run_id):
            return None  # Only a film one conversation made can be gone on with.
        return run

    def _quota(self) -> object:
        if self._account is None:
            return None
        try:
            return (self._account() or {}).get("quota")
        except Exception:
            return None

    def _plan_for(self, project_id: str, run, now: float) -> _Plan:
        key = (project_id, run.run_id)
        plan = self._plans.get(key)
        if plan is None or plan.failed_at != run.completed_at or self._other(plan.whose):
            # A new stop, or another account: look at the plan's usage at once.
            last = plan.attempted_at if plan else None
            settled = 0 if plan is not None and self._other(plan.whose) else (_epoch(run.completed_at) or now) + SETTLE_SECONDS
            stopped = _epoch(run.completed_at) or now
            plan = _Plan(
                failed_at=run.completed_at or "", next_check=max(now, settled), since=stopped, attempted_at=last, whose=self._whose()
            )
            self._plans[key] = plan
        return plan

    def plan(self, project_id: str) -> dict | None:
        """What the page shows: whether it carries on by itself, and when it will or when it looks again."""
        run = self._waiting(project_id)
        if run is None:
            return None
        now = self._clock()
        with self._lock:
            plan = self._plan_for(project_id, run, now)
            if plan.next_check <= now and plan.resume_at is None:
                self._look(plan, now)
            resume_at, exact, next_check, since = plan.resume_at, plan.exact, plan.next_check, plan.since
        return {
            "run_id": run.run_id,
            "enabled": self.enabled(project_id, run.run_id),
            "exact": exact,
            "resets_at": int(resume_at - GRACE_SECONDS) if exact and resume_at is not None else None,
            "resume_at": int(resume_at) if resume_at is not None else None,
            "next_check_at": None if exact else int(next_check),
            "stopped_at": int(_epoch(run.completed_at) or now),
            # Where the countdown on the page starts from: the stop, or the last look at the usage.
            "counting_from": int(since),
            "provider": self.provider_id,
        }

    def _look(self, plan: _Plan, now: float) -> None:
        quota = self._quota()
        plan.whose = self._whose() or plan.whose
        kind, at = reset_time(quota, now)
        if kind == "ready":
            plan.resume_at, plan.exact, plan.next_check = now, False, now
        elif kind == "exact":
            plan.resume_at, plan.exact = at + GRACE_SECONDS, True
            plan.next_check = plan.resume_at
        else:
            plan.resume_at, plan.exact, plan.since = None, False, now
            # Without a live usage reading, the only way to find out is to try the draft again.
            if not isinstance(quota, dict) or quota.get("source") != "live":
                plan.resume_at = now + CHECK_SECONDS
            plan.next_check = now + CHECK_SECONDS

    def tick(self) -> list[tuple[str, str]]:
        """One pass over every project; returns the drafts it started again."""
        started = []
        for project in self.repository.projects.list_projects():
            try:
                run = self._waiting(project.project_id)
                if run is None or not self.enabled(project.project_id, run.run_id):
                    continue
                now = self._clock()
                with self._lock:
                    plan = self._plan_for(project.project_id, run, now)
                    if plan.resume_at is None and plan.next_check <= now:
                        self._look(plan, now)
                    due = plan.resume_at is not None and plan.resume_at <= now
                    if due and plan.attempted_at is not None and now - plan.attempted_at < MIN_GAP_SECONDS:
                        plan.next_check = plan.resume_at = plan.attempted_at + MIN_GAP_SECONDS
                        due = False
                    if not due:
                        continue
                    plan.attempted_at = now
                try:
                    self.coordinator.resume(project.project_id, run.run_id, True)
                    started.append((project.project_id, run.run_id))
                except ProjectError as error:
                    # Busy or no longer resumable: look again on the next pass.
                    with self._lock:
                        plan.error = error.code
                        plan.resume_at = None
                        plan.next_check = now + self._interval
            except ProjectError:
                continue
        return started

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.tick()
            except Exception:
                pass

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="clipen-auto-resume", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
