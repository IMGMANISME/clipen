"""A new film's effects: planned once, then made by several designers at the same time.

One turn looks at the whole cut and records which effects go where and why. Each designer then
gets a few of them in a fresh context and builds only those, so the effects are made side by side
instead of one after another. Designers share the timeline: each change to an effect is merged onto
the newest revision under one lock, and a designer can touch nothing but its own effects.
"""

from contextlib import contextmanager

from clipen import file_lock
from clipen.projects import ProjectError

from .agent_models import ToolResult

# What a designer may use: look at the cut and the footage, read the Skills, and make its own effects.
DESIGNER_TOOLS = frozenset(
    {
        "get_edit_status",
        "list_editing_tools",
        "inspect_sequence",
        "inspect_clip",
        "read_story_plan",
        "read_effect_plan",
        "sample_source",
        "inspect_cut",
        "list_production_skills",
        "read_production_skill",
        "list_program_components",
        "get_font",
        "prepare_local_cutout",
        "add_custom_component",
        "update_custom_component",
        "remove_program_component",
        "read_mutation_receipt",
    }
)
# What the effect plan turn may use: read the cut and the plan as words, read the Skills, set up what
# the graphics share and record the plan. The cut was checked in the cut turn; looking at the footage
# again here cost a new film more stills than any other turn (test 16: 202), and the designers look
# at their own shots anyway.
PLANNER_TOOLS = frozenset(
    {
        "get_edit_status",
        "list_editing_tools",
        "inspect_sequence",
        "read_story_plan",
        "read_effect_plan",
        "record_effect_plan",
        "list_production_skills",
        "read_production_skill",
        "list_program_components",
        "list_transcripts",
        "get_font",
        "set_component_look",
        "set_caption_design",
        "read_mutation_receipt",
    }
)
# The changes a designer makes, each to one effect named by element_id.
OWN_EFFECT_TOOLS = frozenset({"add_custom_component", "update_custom_component", "remove_program_component"})


class EffectPlanTools:
    def _production_record_effect_plan(self, args):
        order = {i.item_id: n for n, i in enumerate(self._video().items)}
        taken = {i.item_id for t in self._timeline().tracks for i in t.items} - {
            i.item_id for i in self._graphic_elements()
        }
        effects = args["effects"]
        names = [e["element_id"] for e in effects]
        if len(set(names)) != len(names):
            raise ProjectError("effect_plan_duplicate", "每個畫面效果的 element_id 要不一樣。", status_code=422)
        for effect in effects:
            if effect["item_id"] not in order:
                raise ProjectError(
                    "effect_plan_shot_missing", "畫面效果計畫指定的鏡頭不在目前的剪輯裡。", status_code=422
                )
            if effect["element_id"] in taken:
                raise ProjectError(
                    "component_identity_conflict", "畫面效果計畫的 element_id 已經是剪輯裡的其他項目。", status_code=409
                )
        self._check_plan_gaps(effects)
        # Kept in film order, so sharing them out gives each designer some of every part.
        effects = sorted(effects, key=lambda e: order[e["item_id"]])
        plan = {"direction": args.get("direction", ""), "effects": effects}
        self.repository.record_run_event(self.project_id, self.run_id, "effect_plan_recorded", plan)
        return ToolResult(
            {
                "recorded": len(effects),
                "next": "End your turn now with a short note. Several designers now build these effects at the same "
                "time, each from its entry in this plan; a final turn renders the film and delivers it.",
            }
        )

    def _check_plan_gaps(self, effects):
        """Before designers start, name the stretches the plan leaves without a designed moment, once."""
        import json

        from .film_checks import declared, designed_moments, standards

        standard = standards(self._skill_value())
        if standard is None or self.repository.run_event(self.project_id, self.run_id, "effect_plan_gaps_shown"):
            return
        timeline = self._timeline()
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        shots = {
            i.item_id: (i.start_frame / fps, (i.start_frame + i.duration_frames) / fps) for i in self._video().items
        }
        path = self._workdir("analysis") / "story-plan.json"
        plan = json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else None
        if "gap" in declared(plan):
            return
        spans = sorted(designed_moments(timeline, standard) + [shots[e["item_id"]] for e in effects])
        film, longest, covered, gaps = (
            timeline.duration_frames / fps,
            float(standard.get("max_gap_seconds", 8)),
            0.0,
            [],
        )
        for start, end in spans + [(film, film)]:
            if start - covered > longest:
                gaps.append(f"{covered:.1f}–{start:.1f} 秒")
            covered = max(covered, end)
        if gaps:
            self.repository.record_run_event(self.project_id, self.run_id, "effect_plan_gaps_shown", {"gaps": gaps})
            raise ProjectError(
                "effect_plan_gaps",
                f"這份計畫在 {'、'.join(gaps)} 超過 {longest:g} 秒沒有設計過的視覺時刻。"
                "依 Skill 在這些段落補上適合的畫面效果後重新記錄；若刻意留白，照原樣再記錄一次即可。",
                status_code=422,
            )

    def _production_read_effect_plan(self, args):
        plan = self.repository.run_event(self.project_id, self.run_id, "effect_plan_recorded")
        if plan is None:
            raise ProjectError("effect_plan_missing", "這次製作還沒有畫面效果計畫。", status_code=404)
        made = {i.item_id for i in self._graphic_elements()}
        mine = getattr(self, "assigned_effects", None)
        return ToolResult(
            {
                "direction": plan.get("direction", ""),
                "effects": [
                    {**e, "made": e["element_id"] in made}
                    | ({"yours": e["element_id"] in mine} if mine is not None else {})
                    for e in plan["effects"]
                ],
            }
        )

    def _guard_designer(self, name, arguments):
        """A designer works only on the effects it was given; everything else belongs to other turns."""
        mine = getattr(self, "assigned_effects", None)
        if mine is None:
            self._guard_planner(name)
            return
        if name not in DESIGNER_TOOLS:
            raise ProjectError(
                "designer_tool_not_allowed",
                "這一回合只做分到的畫面效果；剪輯、聲音、外觀與其他效果由別的回合處理。",
                status_code=409,
            )
        if name in OWN_EFFECT_TOOLS and arguments.get("element_id") not in mine:
            raise ProjectError(
                "designer_effect_not_assigned",
                "這一回合只做分到的畫面效果；用 read_effect_plan 看哪些是你的。",
                status_code=409,
            )

    def _guard_planner(self, name):
        """The effect plan turn plans from the cut and the story plan; it does not cut or look again."""
        if name in PLANNER_TOOLS or getattr(self, "_user_edit", False):
            return
        if self.repository.new_film_stage(self.project_id, self.run_id) != "effects":
            return
        if self.repository.run_event(self.project_id, self.run_id, "effect_plan_recorded") is not None:
            return
        raise ProjectError(
            "planner_tool_not_allowed",
            "這一回合只排畫面效果計畫：剪輯已經定好，鏡頭內容寫在 read_story_plan 裡；看畫面與製作效果由之後的回合負責。",
            status_code=409,
        )

    @contextmanager
    def _timeline_lock(self):
        """Read, change and save the timeline as one step, even with several designers at work."""
        with open(self._workdir("analysis") / "timeline.lock", "a") as handle:
            file_lock.lock(handle.fileno())
            try:
                yield
            finally:
                file_lock.unlock(handle.fileno())


def assignments(plan, made, designers):
    """The planned effects not made yet, dealt out in film order so each designer gets some of each part."""
    waiting = [e for e in plan["effects"] if e["element_id"] not in made]
    groups = [waiting[n::designers] for n in range(designers)]
    return [group for group in groups if group]
