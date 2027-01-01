"""The account the AI gives of each change: what it changed and why, how it handled each review note,
and what it left undone. finish_edit refuses to close a change without one."""



OUTCOMES = {"done": "已處理", "partly": "部分處理", "not_done": "沒有處理", "kept": "照你說的保留"}
# Work may be left only for one of these: the person has to decide or supply something,
# or no Clipen tool can do it. A film may also be delivered with something it could have had but does not,
# and then says so plainly (left), rather than leave the person to find it.
REASONS = {"needs_you": "需要你決定或提供", "cannot": "Clipen 目前做不到", "left": "這次沒有做"}
_OUTCOMES_EN = {"done": "Done", "partly": "Partly done", "not_done": "Not done", "kept": "Kept as you said"}
_REASONS_EN = {
    "needs_you": "Needs your decision or a file",
    "cannot": "Clipen can't do this yet",
    "left": "Left out this time",
}


def outcome_label(outcome):
    """How an answer to a note reads to the person, in their language."""
    from clipen.i18n import english

    return (_OUTCOMES_EN if english() else OUTCOMES).get(outcome, "")


def reason_label(reason):
    from clipen.i18n import english

    return (_REASONS_EN if english() else REASONS).get(reason, "")


def carried(report):
    """What the last change left for the person, handed to the next request."""
    return [
        {"what": i["what"], "reason": i["reason"], "detail": i["detail"]}
        for i in report.get("not_done", [])
        if isinstance(i, dict) and i.get("reason") in REASONS
    ]


