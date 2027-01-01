"""The tools for what is done to a film after it is cut: what they keep, and what they answer with.

Each takes a few numbers, puts them on the shot, the join or the drawn thing, and brings back pictures of what came out.
Whether it is any good is for whoever asked to see; only what can be measured is said."""

from __future__ import annotations

from dataclasses import replace

from clipen import post
from clipen.domain import EffectRequest, MediaClip
from clipen.post.ways import Unclear, read
from clipen.projects import ProjectError

from .post_catalog import _KNOWN, FIELDS, _is_way


def refuse(message, code="post_not_done"):
    raise ProjectError(code, message, status_code=422)


class PostTools:
    # What is common to all of them

    def _post_recipe(self, timeline=None, styles=None):
        from clipen.post.recipe import Recipe

        from .production_media import load_text_styles

        styles = load_text_styles(self.repository.projects, self.project_id) if styles is None else styles
        return Recipe(
            self._paint_renderer(), self.project_id, timeline or self._timeline(), styles, self._cancel_event()
        )

    def _post_crew(self):
        from clipen.post.crew import Crew, hands

        crew = getattr(self, "_drawing_crew", None)
        if crew is None:
            crew = self._drawing_crew = Crew(min(4, hands(0)), self._cancel_event())
        return crew

    def _close_post(self):
        crew, self._drawing_crew = getattr(self, "_drawing_crew", None), None
        if crew is not None:
            crew.close()

    def _post_shot(self, item_id):
        item = self._item(item_id)
        if not isinstance(item, MediaClip) or item not in self._video().items:
            refuse("item_id 要指一顆鏡頭，例如 #3。")
        return item

    def _with_shot(self, item):
        timeline, main = self._timeline(), self._video()
        clips = tuple(item if i.item_id == item.item_id else i for i in main.items)
        return replace(
            timeline,
            tracks=tuple(
                replace(t, items=clips) if t is main or t.track_id == main.track_id else t for t in timeline.tracks
            ),
        )

    def _post_values(self, tool, args):
        """What was given of the tool's own settings, every way in the one form that is kept."""
        known, given = _KNOWN[tool], {}
        for name in FIELDS[tool]:
            if name not in args:
                continue
            value = args[name]
            if _is_way(known[name]):
                value = self._read(value, name)
            elif known[name].get("type") == "object":
                inner = known[name]["properties"]
                value = {k: self._read(v, f"{name}.{k}") if _is_way(inner.get(k, {})) else v for k, v in value.items()}
            given[name] = value
        return given

    @staticmethod
    def _read(value, name):
        try:
            return read(value, name)
        except Unclear as error:
            refuse(str(error))

    @staticmethod
    def _merged(old, given, args):
        """What was set before with only what is named now changed."""
        made = {**(old or {}), **given}
        for name in args.get("take_off") or ():
            made.pop(name, None)
        return made

    def _new_and_lost(self, recipe, n, scale):
        """Stops a change that names a thing this shot does not have; what was missing before it does not."""
        if not recipe.lost:
            return
        kept = self._post_recipe()
        if n < len(kept.items):
            kept.film(n, scale)
        same = lambda one: (getattr(one[0], "item_id", None), *one[1:])
        missing = {same(one) for one in kept.lost}
        if new := [one for one in recipe.lost if same(one) not in missing]:
            raise Unclear("；".join(f"#{n + 1} {_lost(*one)}" for one in new))

    def _pictures(self, recipe, frames, scale, strict=False):
        """The film's pictures at these frames, as the engine draws them; other shots as they were filmed.
        strict: what a change names and is not there stops it; what was missing before the change does not."""
        import numpy as np

        from clipen.post.recipe import fonts

        films, asked, faces, crew = {}, [], fonts(), self._post_crew()
        by_shot = {}
        for frame in frames:
            by_shot.setdefault(recipe._shot_under(frame), []).append(frame)
        for n, wanted in by_shot.items():
            said, clips = recipe.film(n, scale)
            if strict:
                self._new_and_lost(recipe, n, scale)
            zero = recipe.items[n].start_frame
            recipe.ready(said, clips, [f - zero for f in wanted])
            films[n] = crew.film(said, faces), zero
        for frame in frames:
            path, zero = films[recipe._shot_under(frame)]
            asked.append((path, frame - zero))
        W, H = (round(v * scale / 2) * 2 for v in (recipe.timeline.width, recipe.timeline.height))
        return [np.frombuffer(data, np.uint8).reshape(H, W, 3) for data in crew.draw(asked, scale)]

    def _scale(self, across):
        """How large the film has to be drawn to be so wide (an upright one so high)."""
        timeline = self._timeline()
        return min(1.0, across / max(timeline.width, timeline.height))

    def _can_be_drawn(self, recipe, frames, scale):
        """Refuses what the engine cannot make, from one picture of each shot it is in: kept, it would spoil the whole film."""
        by_shot = {}
        for frame in frames:
            by_shot.setdefault(recipe._shot_under(frame), []).append(frame)
        try:
            self._pictures(recipe, [f[len(f) // 2] for f in by_shot.values()], scale, strict=True)
        except Unclear as error:
            refuse(f"沒有做，片子還是原來的：{error}")

    # Marks

    # Speed, camera, look, join

    def _join_made(self, first, args):
        """(the shot after this one, how it comes in when these are set, the film with that)."""
        from clipen.post.recipe import effect

        main = self._video()
        n = main.items.index(first)
        if n + 1 >= len(main.items):
            refuse("這是最後一顆，後面沒有鏡頭可以接。")
        following = main.items[n + 1]
        given = self._post_values("join_shots", args)
        before = effect(following, post.JOIN) or {}
        for name in ("pieces", "bend"):
            if name in given and name in before and name not in (args.get("take_off") or ()):
                given[name] = {**before[name], **given[name]}
        made = (
            None
            if args.get("remove")
            else self._merged(before, given, {"take_off": [k for k in args.get("take_off") or () if k not in given]})
        )
        if made is not None:
            made.setdefault("seconds", 0.6)
            # What only one way of opening knows goes with it when another is asked for.
            for name, opened in (
                ("pieces", ("pieces",)),
                ("to", ("become",)),
                ("of", ("inside", "behind", "passed", "become")),
            ):
                if (
                    "open" in given
                    and name not in given
                    and made.get("open") not in opened
                    and (name != "of" or made.get("zoom", 1) == 1)
                ):
                    made.pop(name, None)
        changed = _put(following, post.JOIN, made)
        changed = replace(changed, effects=tuple(e for e in changed.effects if e.effect_id != "video.transition"))
        return n, following, made, self._with_shot(changed)

    def _join_tried(self, item_id, settings):
        """The film as it would be with a join a person is still changing by hand: only these settings, nothing kept."""
        from .post_catalog import FIELDS, tidy

        first, main = self._post_shot(item_id), self._video()
        n = main.items.index(first)
        given = {k: v for k, v in tidy("join_shots", settings).items() if k in FIELDS["join_shots"]}
        if not given or n + 1 >= len(main.items):
            refuse("接法的設定無效。")
        return self._with_shot(
            _put(main.items[n + 1], post.JOIN, {"seconds": 0.6, **self._post_values("join_shots", given)})
        )

    def _join_shots(self, args):
        """A person changes how one shot becomes the next, or takes that away: what the engine cannot make is not kept."""
        from . import post_catalog

        self._require_keys(args, {"item_id", "summary"}, optional={"remove", *post_catalog.FIELDS["join_shots"]})
        first = self._post_shot(args["item_id"])
        given = {k: v for k, v in args.items() if k in post_catalog.FIELDS["join_shots"]}
        post_catalog.check("join_shots", given)
        _, following, made, after = self._join_made(first, args)
        if made is not None:
            self._can_be_drawn(self._post_recipe(after), [following.start_frame], self._scale(480))
        return self._save(after, args["summary"])


def _lost(item, what, name):
    return f'{what}: there is no mark or drawn thing "{name}" in this shot. Use mark first, on the shot itself'


def _put(item, effect_id, value):
    """The shot with one of these set, or without it."""
    kept = tuple(e for e in item.effects if e.effect_id != effect_id)
    if not value:
        return replace(item, effects=kept)
    try:
        return replace(item, effects=(*kept, EffectRequest(effect_id, value)))
    except ValueError as error:
        refuse(f"設定太長或太深，存不下：{error}")


def _early(shot, rate):
    """How many frames before its cut a shot begins to show."""
    from clipen.post.recipe import effect

    join = effect(shot, post.JOIN)
    return round(float(join.get("seconds", 0.6)) * float(rate) / 2) if join else 0
