"""An independent check of a new film's graphics before delivery.

The designer judges its own effects knowing what it meant them to be. Before a new film is
delivered, a fresh turn that did not make them looks only at each effect's frame sheet and
says whether it passes. A final turn fixes the effects marked revise; a fresh turn checks
those fixes once more, and the final turn then settles what still fails, renders and reviews
the whole film once and delivers it.
"""

from clipen.projects import ProjectError

from .agent_models import ToolResult

REVIEW_PAGE = 4
# One checklist for the designer's own frame sheets and the independent reviewer: when both ask
# the same questions, an effect the designer passes is one the reviewer can pass.
EFFECT_QUESTIONS = (
    "does every in-between frame hold up, with edges on the real outline and moving with it",
    "does whatever should sit on a moving object or a moving camera (words, light, a frame, a "
    "magnifier) stay on it in every frame, without sliding off or floating",
    "is there a ghost, a doubled object, a black or empty strip, a floating cut-out piece or a "
    "sudden jump to full frame",
    "does text sit inside the real scene, behind people and moving things, and clear of faces and hands",
    "does it look stitched into the footage or laid on top, such as a drawn frame, a ringed label "
    "or a flat colour panel",
    "can a viewer see what changes at normal speed, or is it too faint or too quick to read",
    "is every word crisp at its edges, or softened by a blur, a wide glow or a heavy shadow",
)
EFFECT_CHECKLIST = "; ".join(f"({n}) {question}" for n, question in enumerate(EFFECT_QUESTIONS, 1))
# What the reviewer may use: the frame sheets, the selected Skills' standards and the run status.
REVIEW_TOOLS = frozenset({"get_edit_status", "read_production_skill", "review_effect_sheets", "record_effect_review"})
_REVIEW_ONLY = frozenset({"review_effect_sheets", "record_effect_review"})


class EffectReviewTools:
    def _reviewable_effects(self):
        """Graphics the AI designed itself; only those have a frame sheet to judge."""
        return sorted(
            (i for i in self._graphic_elements() if (i.style_id or "").startswith("agent.component.")),
            key=lambda i: (i.start_frame, i.item_id),
        )

    def _rechecked_effects(self):
        """After the fixes: the effects the reviewer sent back, and any made to replace them."""
        review = self.repository.run_event(self.project_id, self.run_id, "effect_review_recorded") or {}
        verdicts = review.get("verdicts", ())
        judged = {v["element_id"] for v in verdicts}
        revised = {v["element_id"] for v in verdicts if v["verdict"] == "revise"}
        return [i for i in self._reviewable_effects() if i.item_id in revised or i.item_id not in judged]

    def _effects_under_review(self):
        if self.repository.in_recheck_turn(self.project_id, self.run_id):
            return self._rechecked_effects()
        return self._reviewable_effects()

    def _review_before_delivery(self):
        """Who sees a new film's effects before it is delivered: "review" for every effect, then
        "recheck" for the fixed ones, once each; None when it can be delivered."""
        if self._session_value()["intent"].get("latest_revision_request"):
            return None
        run = (self.project_id, self.run_id)
        if self.repository.run_event(*run, "cut_turn_started") is None:
            return None
        if self.repository.run_event(*run, "effect_review_recorded") is None:
            return "review" if self._reviewable_effects() else None
        if self.repository.run_event(*run, "recheck_requested") is not None:
            return None
        return "recheck" if self._rechecked_effects() else None

    def _hand_to_review(self, arguments, kind="review"):
        current = self.repository.get(self.project_id, self.run_id).current_revision_id
        event = "finish_requested" if kind == "review" else "recheck_requested"
        self.repository.record_run_event(
            self.project_id, self.run_id, event, {"arguments": dict(arguments), "revision_id": current}
        )
        after = (
            "An independent reviewer now checks every effect in a fresh turn, then a final turn renders and "
            "delivers the film."
            if kind == "review"
            else "The reviewer now checks the effects you fixed in a fresh turn, then a final turn settles what "
            "still fails, renders and delivers the film."
        )
        return ToolResult(
            {"handed_to_review": True, "next": after + " End your turn now with a short note; do not call more tools."}
        )

    def _guard_review_turn(self, name):
        reviewing = self.repository.in_review_turn(self.project_id, self.run_id)
        if reviewing and name not in REVIEW_TOOLS:
            raise ProjectError(
                "review_turn_read_only",
                "審查回合只能看檢查圖、讀 Skill 並記錄判定，不能修改影片。",
                status_code=409,
            )
        if not reviewing and name in _REVIEW_ONLY:
            raise ProjectError("review_turn_only", "只有獨立審查回合能使用這個工具。", status_code=409)

    def _production_review_effect_sheets(self, args):
        effects = self._effects_under_review()
        offset = args.get("offset", 0)
        page = effects[offset : offset + REVIEW_PAGE]
        timeline = self._timeline()
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        revision_id = self.repository.get(self.project_id, self.run_id).current_revision_id
        images, listed = [], []
        from clipen.rendering.custom_components import CustomRenderError

        for item in page:
            try:
                (_, frames), preview = self._custom_still(revision_id, item)
            except CustomRenderError as error:
                # An effect that cannot be drawn fails review on that alone.
                listed.append({"element_id": item.item_id, "sheet_unavailable": error.code})
                continue
            images.append(frames)
            listed.append(
                {
                    "element_id": item.item_id,
                    "name": (item.text or "").split("\n", 1)[0][:40],
                    "start_seconds": round(item.start_frame / fps, 2),
                    "end_seconds": round((item.start_frame + item.duration_frames) / fps, 2),
                    "crossed_cut_seconds": None
                    if preview["crossed_cut_frame"] is None
                    else round(preview["crossed_cut_frame"] / fps, 2),
                }
            )
        following = offset + REVIEW_PAGE
        return ToolResult(
            {
                "effects": listed,
                "total": len(effects),
                "next_offset": following if following < len(effects) else None,
                "how_to_read": "One sheet per effect, in the order listed (an effect marked sheet_unavailable could "
                "not be drawn and has none; mark it revise): the footage just before, frames stepping "
                "through the whole effect, both sides of any cut it crosses, and the footage just after. "
                "Each frame is labelled with its time.",
            },
            tuple(images),
        )

    def _production_record_effect_review(self, args):
        effects = [i.item_id for i in self._effects_under_review()]
        verdicts = args["verdicts"]
        judged = [v["element_id"] for v in verdicts]
        if sorted(judged) != sorted(effects):
            missing = sorted(set(effects) - set(judged))
            raise ProjectError(
                "effect_review_incomplete",
                f"每個畫面效果都要判定一次，不能重複或多出。還沒判定：{', '.join(missing) or '無'}。",
                status_code=422,
            )
        rechecking = self.repository.in_recheck_turn(self.project_id, self.run_id)
        event = "effect_recheck_recorded" if rechecking else "effect_review_recorded"
        self.repository.record_run_event(self.project_id, self.run_id, event, {"verdicts": verdicts})
        revise = [v["element_id"] for v in verdicts if v["verdict"] == "revise"]
        return ToolResult(
            {
                "recorded": True,
                "revise": revise,
                "next": "End your turn now; a final turn fixes the effects marked revise, renders the film and delivers it.",
            }
        )


def review_notes(verdicts, recheck=False):
    """The reviewer's findings, written for the final turn."""
    lines = []
    for verdict in verdicts:
        if verdict["verdict"] != "revise":
            continue
        frames = ", ".join(f"{second:.2f}s" for second in verdict.get("frames_seconds", ()))
        lines.append(f"- {verdict['element_id']}{f' (frames {frames})' if frames else ''}: {verdict['observation']}")
    if recheck:
        intro = (
            "This was the second and last check, of the effects fixed after the first review. Fix or remove "
            "each one listed; no reviewer looks again, so remove one you cannot make hold up.\n"
        )
        return intro + ("\n".join(lines) or "None: every fixed effect passed; change no graphics.")
    return "\n".join(lines) or "None: every effect passed; change no graphics."
