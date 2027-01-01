"""Read-only skill packages. Source footage and project facts never enter them.

A production skill is composed from three layers and frozen per session:

- the Clipen production core (``builtin/SKILL.md`` and ``builtin/references``),
  always read first and never overridden;
- the built-in design library (components, visual styles, fonts, previews)
  that the renderer can actually draw;
- a chain of instruction skills: a built-in genre or template skill, or a
  user's custom skill optionally extending one of them;
- the built-in judgement Skills (``builtin/editing-skills``): how to look at
  footage, listen to a song, cut, carry one shot into the next and place words. They
  teach how to do it well, never how much of it; every film has all of them.

Every provider reads the same composition through the Clipen MCP tools.
"""

import base64
import hashlib
import json
from copy import deepcopy
from importlib.resources import files
from pathlib import Path

from clipen.projects import ProjectError

CORE_ID = "clipen-core"
BUILTIN_SKILL = "clipen-basic"
GENRE_SKILLS = ("clipen-basic",)
# Earlier versions named the no-template skill after a travel show; skills that extend it still load.
RENAMED_SKILLS = {"travel-program": BUILTIN_SKILL}
_CORE_PATHS = (
    "SKILL.md",
    "manifest.json",
    "visual_styles.json",
    "font_styles.json",
    "font_sources.json",
    "templates.json",
    "references/font-chenyu-OFL.txt",
    "references/font-iansui-OFL.txt",
    "references/footage.md",
    "references/captions.md",
    "references/delivery.md",
    "components/post.md",
    "components/design.md",
    "components/paint.md",
    "components/letters.md",
    # What an AI that makes a film in one conversation reads, and who looks at its first cut (clipen.onefilm).
    "one-film/SKILL.md",
    "one-film/brand.md",
    "one-film/cutouts.md",
    "one-film/format.md",
    "one-film/photos.md",
    "one-film/cover.md",
    "one-film/second.md",
    "one-film/sounds.md",
)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _root():
    return files("clipen.skills").joinpath("builtin")


def updates():
    """The Skill update on this computer. Where it is kept is known before the library is read."""
    from .updates import SkillUpdates

    if _library is not None:
        return SkillUpdates(_library.root.parent / "skill-updates")
    from clipen.bootstrap import clipen_data_root

    return SkillUpdates(clipen_data_root() / "skill-updates")


def builtin_text(name):
    """One built-in text as films started now read it: the update's, when one is in use."""
    update = updates().in_use()
    if update and name in update["files"]:
        return update["files"][name]
    return _root().joinpath(name).read_text(encoding="utf-8")


def skill_text(skill, name):
    """One built-in text as this film reads it: the one it was started with."""
    kept = ((skill or {}).get("resources") or {}).get(name)
    return kept if isinstance(kept, str) else builtin_text(name)


EDITING_FOLDER = "editing-skills/"
# The judgement Skills by where they are read from; each turn reads the ones its work needs.
SEE, HEAR, JOIN, CARRY, WORDS = (
    f"{EDITING_FOLDER}{name}/SKILL.md"
    for name in ("see-the-picture", "hear-the-song", "join-shots", "carry-the-eye", "place-words")
)
# Techniques Clipen carried up to 0.5: a film that named one keeps what it made, and asks for it no more.
RETIRED = frozenset(
    """beat-punch-ramp behind-the-subject chapter-timeline-bar chat-bubble-pop clone-multiply-entry
    color-splash-focus counter-verdict-card echo-trail-clone film-reel-cut freeze-pop glitch-rgb-cut
    handwritten-scribble kinetic-type-card letterbox-cinema magazine-page-flip marquee-ribbon-tape
    mirror-kaleidoscope out-of-frame paper-tear-wipe peel-subject-sticker photo-shutter pin-callout
    portal-zoom-through price-receipt-list route-map-trace shape-wipe sky-backdrop-replace split-collage
    spotlight-magnifier sticker-bounce-burst subject-across-cut surface-track-text whip-pan-blur
    wipe-behind-passer""".split()
)


def _arsenal(root):
    """The built-in judgement Skills: their files by path and a summary of each."""
    resources, summaries = {}, []
    folder = root.joinpath(EDITING_FOLDER)
    for skill_id in sorted(child.name for child in folder.iterdir() if child.is_dir()):
        base = f"{EDITING_FOLDER}{skill_id}/"
        files = {base + name: builtin_text(base + name) for name in _files(root, base)}
        manifest = json.loads(files[base + "manifest.json"])
        if manifest["skill_id"] != skill_id or base + "SKILL.md" not in files:
            raise ProjectError("editing_skill_invalid", "內建 Skill 的資料夾與 manifest 不一致。", status_code=409)
        resources.update(files)
        summaries.append(
            {k: manifest[k] for k in ("skill_id", "version", "name", "description")} | {"resource": base + "SKILL.md"}
        )
    return resources, summaries


def _core():
    """The production core and the design library every skill shares."""
    from .updates import built_in_hash

    root, update = _root(), updates().in_use()
    resources = {name: builtin_text(name) for name in _CORE_PATHS}
    arsenal_resources, arsenal = _arsenal(root)
    resources.update(arsenal_resources)
    styles = json.loads(resources["visual_styles.json"])
    fonts = json.loads(resources["font_styles.json"])
    templates = json.loads(resources["templates.json"])
    assets = {}
    names = [s["preview_resource"] for s in styles if "preview_resource" in s]
    for name in names:
        data = root.joinpath(name).read_bytes()
        assets[name] = {
            "mime_type": "image/png",
            "sha256": hashlib.sha256(data).hexdigest(),
            "data": base64.b64encode(data).decode("ascii"),
        }
    return {
        "manifest": json.loads(resources["manifest.json"]),
        "resources": resources,
        "assets": assets,
        "visual_styles": styles,
        "font_styles": fonts,
        "templates": templates,
        "editing_skills": arsenal,
        "content_hash": _digest({"resources": resources, "assets": assets}),
        # Which built-in Skills these are, and the update over them; a film remembers both.
        "origin": {
            "built_in": built_in_hash(),
            **({"update": {k: update[k] for k in ("name", "version")}} if update else {}),
        },
    }


def _files(root, folder):
    """Every text file a built-in Skill carries, by its path inside the Skill."""
    found = []

    def walk(node, prefix):
        for child in sorted(node.iterdir(), key=lambda c: c.name):
            if child.is_dir():
                walk(child, prefix + child.name + "/")
            elif child.name.endswith((".md", ".json")):
                found.append(prefix + child.name)

    walk(root.joinpath(folder), "")
    return found


# What a Skill may require a film to have before it is delivered.
DELIVERIES = ("captions", "editing", "graphics", "music", "transitions")


def deliveries(chain):
    return sorted({d for e in chain for d in e.get("delivery", [])})


def lineage(skill_id, skills):
    """The built-in Skills one selection stands on: a template is built on the default Skill."""
    skill_id = RENAMED_SKILLS.get(skill_id, skill_id)
    entry = skills[skill_id]
    return [skills[BUILTIN_SKILL], entry] if entry.get("kind") == "template" else [entry]


def _builtin_skills(core):
    """Built-in instruction skills: genres plus one standalone skill per template."""
    root = _root()
    skills = {}
    for skill_id in GENRE_SKILLS:
        folder = f"skills/{skill_id}/"
        resources = {folder + name: builtin_text(folder + name) for name in _files(root, folder)}
        manifest = json.loads(resources[folder + "manifest.json"])
        skills[skill_id] = {
            **{k: manifest[k] for k in ("skill_id", "version", "name", "description")},
            "kind": "genre",
            "resource": folder + "SKILL.md",
            "resources": resources,
            "binding": {},
            "delivery": manifest.get("delivery", []),
            "content_hash": _digest(resources),
        }
    for template in core["templates"]:
        resource = template["skill_resource"]
        manifest_resource = resource.rsplit("/", 1)[0] + "/manifest.json"
        resources = {
            resource: builtin_text(resource),
            manifest_resource: builtin_text(manifest_resource),
        }
        binding = json.loads(resources[manifest_resource])
        style = next((s for s in core["visual_styles"] if s["visual_style_id"] == binding["visual_style_id"]), None)
        font = next((f for f in core["font_styles"] if f["font_style_id"] == binding["font_style_id"]), None)
        if (
            binding["template_id"] != template["template_id"]
            or binding["visual_style_id"] != template["visual_style_id"]
            or binding["font_style_id"] != template["font_style_id"]
            or style is None
            or font is None
        ):
            raise ProjectError("template_skill_invalid", "模板的 Skill 與畫面設定不一致。", status_code=409)
        content_hash = _digest({"instructions": resources[resource], "manifest": binding, "style": style, "font": font})
        template["skill"] = {**binding, "resource": resource, "content_hash": content_hash}
        skills[binding["skill_id"]] = {
            "skill_id": binding["skill_id"],
            "version": binding["version"],
            "name": template["name"],
            "description": template["description"],
            "kind": "template",
            "resource": resource,
            "resources": resources,
            "content_hash": content_hash,
            "template": template,
            "binding": {"visual_style_id": binding["visual_style_id"], "font_style_id": binding["font_style_id"]}
            # A template may set its own default length; no other measured floor is a template's to change.
            | {k: binding[k] for k in ("duration_seconds", "speech") if k in binding},
            "delivery": binding.get("delivery", []),
        }
    return skills


def _chain_entry(entry, source):
    return {k: entry[k] for k in ("skill_id", "version", "resource", "content_hash")} | {
        "source": source,
        "delivery": entry.get("delivery", []),
    }


def _core_of(core):
    return {"version": core["manifest"]["version"], "content_hash": core["content_hash"], **core["origin"]}


def compose(chain, *, core=None, binding=None, assets=None, source="builtin"):
    """Freeze the core, design library and an instruction chain into one skill.

    The last chain entry names the skill; the default SKILL.md read returns the
    core followed by every chain entry in order.
    """
    core = deepcopy(core or _core())
    selected = chain[-1]
    resources = core["resources"]
    for entry in chain:
        resources.update(entry["resources"])
    merged_assets = {**core["assets"], **(assets or {})}
    binding = {**{k: v for e in chain for k, v in e.get("binding", {}).items()}, **(binding or {})}
    skill = {
        **{k: v for k, v in core["manifest"].items() if k not in {"skill_id", "version", "name", "description"}},
        "skill_id": selected["skill_id"],
        "version": selected["version"],
        "name": selected["name"],
        "description": selected["description"],
        "source": source,
        "kind": selected.get("kind", "custom"),
        "core": {"skill_id": CORE_ID, **_core_of(core)},
        "skill_chain": [_chain_entry(e, e.get("source", "builtin")) for e in chain],
        # The judgement Skills, for the AI to read when its work needs one.
        "editing_arsenal": core["editing_skills"],
        # What the film must have to be delivered: only what a selected Skill asks for.
        "delivery": deliveries(chain),
        "resources": resources,
        "assets": merged_assets,
        "visual_styles": core["visual_styles"],
        "font_styles": core["font_styles"],
        # Only the travel genre offers the template gallery in the UI.
        "templates": core["templates"] if selected["skill_id"] == BUILTIN_SKILL else [],
        "selected_visual_style_id": binding.get("visual_style_id", "open"),
        "selected_font_style_id": binding.get("font_style_id", "default"),
    }
    if "template" in selected:
        skill["template"] = deepcopy(selected["template"])
    if "duration_seconds" in binding and isinstance(skill.get("film_checks"), dict):
        checks = skill["film_checks"]
        skill["film_checks"] = {
            **checks,
            "duration_seconds": {**checks.get("duration_seconds", {}), **binding["duration_seconds"]},
        }
    # What people's voices are for in this kind of film; the story plan has the last word.
    if "speech" in binding:
        skill["speech"] = binding["speech"]
    if "default_duration_seconds" in binding:
        skill["default_duration_seconds"] = binding["default_duration_seconds"]
    skill["content_hash"] = _digest(
        {
            "core": core["content_hash"],
            "chain": skill["skill_chain"],
            "binding": binding,
            "assets": sorted(a["sha256"] for a in (assets or {}).values()),
        }
    )
    return skill


def with_current_core(skill):
    """A frozen skill with Clipen's current built-in parts; Skills the person added stay as frozen.

    The core, the default Skill and the built-in templates are Clipen's own, maintained with its
    tools, so a revision reads today's versions of them. A custom Skill is the person's, and its
    frozen copy is kept. Built-in files a newer Clipen moved or removed go with the old version,
    and so do the techniques and the measured standards it no longer holds films to.

    A Skill update is another matter: the tools are the same, so a film keeps the Skills it was started with, and
    applying one or going back never changes a film that is being made. Only a test version has updates: in one that is
    out, a film started with one goes on with the built-in Skills from its next change.
    """
    from clipen import trial

    from .updates import built_in_hash

    begun = skill.get("core") or {}
    if begun.get("built_in") == built_in_hash() and (trial.TRIAL or not begun.get("update")):
        return skill
    core, skills = builtin_skills()
    chain = skill.get("skill_chain") or []
    builtin = [e for e in chain if e.get("source", "builtin") == "builtin" and e["skill_id"] in skills]
    custom = [e for e in chain if e not in builtin and not _retired(e)]
    # Sessions frozen before the chain was recorded name only the skill they were made with.
    anchor = builtin[-1]["skill_id"] if builtin else None if custom else skill.get("skill_id", BUILTIN_SKILL)
    lineup = lineage(anchor if anchor in skills else BUILTIN_SKILL, skills) if builtin or not custom else []
    resources = {k: v for k, v in skill["resources"].items() if k.startswith("custom/")}
    resources.update(core["resources"])
    for entry in lineup:
        resources.update(entry["resources"])
    checks = skill.get("film_checks")
    if isinstance(checks, dict):
        # How long the film runs was settled when it was made; what counts as broken is Clipen's to say today.
        kept = {k: checks[k] for k in ("duration_seconds",) if k in checks}
        checks = {**core["manifest"]["film_checks"], **kept}
    if (
        resources == skill["resources"]
        and skill.get("editing_arsenal") == core["editing_skills"]
        and checks == skill.get("film_checks")
    ):
        return skill
    return {
        **skill,
        **({"film_checks": checks} if checks is not None else {}),
        "resources": resources,
        "core": {**{k: v for k, v in skill["core"].items() if k not in ("built_in", "update")}, **_core_of(core)},
        "skill_chain": [_chain_entry(e, "builtin") for e in lineup] + custom,
        "editing_arsenal": core["editing_skills"],
        "delivery": deliveries(lineup + custom),
    }


def _retired(entry):
    return (
        entry.get("kind") == "editing" and entry.get("source", "builtin") == "builtin" and entry["skill_id"] in RETIRED
    )


def with_editing_skills(skill, wanted):
    """The film's Skills with exactly these editing Skills on top, in this order.

    An editing Skill is the person's own way of working or look, which stacks on any template. Ones already
    on the film keep their frozen copy; new ones come from the person's library.
    """
    wanted = list(dict.fromkeys(wanted))
    if not all(isinstance(i, str) for i in wanted):
        raise ProjectError("editing_skills_invalid", "剪輯 Skill 要用它的 id 指定。", status_code=422)
    chain = skill.get("skill_chain") or []
    kept = {e["skill_id"]: e for e in chain if e.get("kind") == "editing" and not _retired(e)}
    dropped = tuple(f"custom/{i}/" for i in kept if i not in wanted)
    resources = (
        {k: v for k, v in skill["resources"].items() if not k.startswith(dropped)}
        if dropped
        else dict(skill["resources"])
    )
    assets = (
        {k: v for k, v in skill.get("assets", {}).items() if not k.startswith(dropped)}
        if dropped
        else dict(skill.get("assets", {}))
    )
    entries = []
    for skill_id in wanted:
        if skill_id in kept:
            entries.append(kept[skill_id])
            continue
        if skill_id in RETIRED and not skill_library().has(skill_id):
            continue
        package = skill_library().load(skill_id)
        if package.binding.get("kind") != "editing":
            raise ProjectError("editing_skill_invalid", "這個 Skill 是樣板，不是剪輯 Skill。", status_code=422)
        prefix = f"custom/{skill_id}/"
        resources.update({prefix + path: text for path, text in package.resources.items()})
        assets.update({prefix + path: asset for path, asset in package.assets.items()})
        entries.append(
            {
                "skill_id": package.skill_id,
                "version": package.version,
                "resource": prefix + "SKILL.md",
                "content_hash": package.content_hash,
                "source": "custom",
                "kind": "editing",
                "name": package.name,
                "delivery": package.binding.get("delivery", []),
            }
        )
    chain = [e for e in chain if e.get("kind") != "editing"] + entries
    return {**skill, "resources": resources, "assets": assets, "skill_chain": chain, "delivery": deliveries(chain)}


def editing_skills(skill):
    """The editing Skills a film uses, in the order they apply."""
    return [
        {"skill_id": e["skill_id"], "name": e.get("name", e["skill_id"])}
        for e in skill.get("skill_chain") or []
        if e.get("kind") == "editing" and not _retired(e)
    ]


def builtin_skills():
    core = _core()
    return core, _builtin_skills(core)


def design_library(core=None):
    """Built-in design a custom skill may bind by id; renderers stay in Clipen."""
    core = core or _core()
    return {
        "visual_styles": tuple(s["visual_style_id"] for s in core["visual_styles"]),
        "font_styles": tuple(s["font_style_id"] for s in core["font_styles"]),
    }


def reserved_skill_ids(skills=None):
    skills = skills if skills is not None else builtin_skills()[1]
    return frozenset({CORE_ID, *skills, *RENAMED_SKILLS})


_library = None


def configure_library(root):
    """Point the catalog at a skill library; the Controller and tests call this."""
    global _library
    from .library import SkillLibrary

    core, skills = builtin_skills()
    _library = SkillLibrary(
        Path(root), {**design_library(core), "extends": (*skills, *RENAMED_SKILLS)}, reserved_skill_ids(skills)
    )
    return _library


def skill_library():
    if _library is None:
        from clipen.bootstrap import clipen_data_root

        return configure_library(clipen_data_root() / "skills")
    return _library


def compose_custom_skill(package, core=None, skills=None):
    """A custom skill, optionally extending a built-in skill, over the core."""
    if core is None or skills is None:
        core, skills = builtin_skills()
    prefix = f"custom/{package.skill_id}/"
    entry = {
        "skill_id": package.skill_id,
        "version": package.version,
        "name": package.name,
        "description": package.description,
        "kind": "custom",
        "source": "custom",
        "resource": prefix + "SKILL.md",
        "content_hash": package.content_hash,
        "delivery": package.binding.get("delivery", []),
        "resources": {prefix + path: text for path, text in package.resources.items()},
    }
    extends = RENAMED_SKILLS.get(package.binding.get("extends"), package.binding.get("extends"))
    chain = (lineage(extends, skills) if extends else []) + [entry]
    binding = {k: v for k, v in package.binding.items() if k not in {"extends", "delivery", "kind"}}
    skill = compose(
        chain,
        core=core,
        binding=binding,
        source="custom",
        assets={prefix + path: asset for path, asset in package.assets.items()},
    )
    skill["custom_skill"] = package.summary()
    return skill


def get_skill(skill_id=BUILTIN_SKILL):
    core, skills = builtin_skills()
    skill_id = RENAMED_SKILLS.get(skill_id, skill_id)
    if skill_id in skills:
        return compose(lineage(skill_id, skills), core=core)
    package = skill_library().load(skill_id)
    if package.binding.get("kind") == "editing":
        raise ProjectError(
            "editing_skill_not_template", "剪輯 Skill 要疊在樣板上使用，請另外選一個樣板。", status_code=422
        )
    return compose_custom_skill(package, core, skills) | {"name": skill_library().title(package)}


def _public(skill):
    from .visual_styles import public_font_styles, public_styles

    return {
        **deepcopy({key: skill[key] for key in ("skill_id", "version", "name", "description", "content_hash")}),
        "source": skill.get("source", "builtin"),
        "kind": skill.get("kind", "genre"),
        "templates": deepcopy(skill["templates"]),
        "visual_styles": public_styles(skill),
        "font_styles": public_font_styles(skill),
        "selected_visual_style_id": skill.get("selected_visual_style_id"),
        "selected_font_style_id": skill.get("selected_font_style_id"),
        "chain": [e["skill_id"] for e in skill.get("skill_chain", [])],
        # The length a film comes out at when the person leaves it empty, by shape, so the form can say so.
        **(
            {"duration_seconds": deepcopy(skill["film_checks"]["duration_seconds"])}
            if isinstance(skill.get("film_checks"), dict) and skill["film_checks"].get("duration_seconds")
            else {}
        ),
        **(
            {"default_duration_seconds": skill["default_duration_seconds"]}
            if "default_duration_seconds" in skill
            else {}
        ),
        **(
            {"custom": {k: skill["custom_skill"][k] for k in ("binding", "ignored")}} if "custom_skill" in skill else {}
        ),
    }


def _english(skill):
    """The built-in skill and templates as an English reader sees them; their frozen content is unchanged."""
    display = json.loads(_root().joinpath("display.en.json").read_text(encoding="utf-8"))
    # A template's own skill is named after its template.
    template = display["templates"].get(skill["skill_id"].removeprefix("clipen-"), {})
    names = display["skills"].get(skill["skill_id"]) or {
        k: template[k] for k in ("name", "description") if k in template
    }
    if names:
        skill.update(names)
    for template in skill["templates"]:
        template.update(display["templates"].get(template["template_id"], {}))
    return skill


def list_skills():
    from clipen.i18n import english

    core, skills = builtin_skills()
    listed = [_public(compose(lineage(skill_id, skills), core=core)) for skill_id in skills]
    # Clipen's own words for a template's request in either language: the page tells them from the person's words,
    # also in a request put there before the language was changed.
    display = json.loads(_root().joinpath("display.en.json").read_text(encoding="utf-8"))["templates"]
    for template in (t for skill in listed for t in skill["templates"]):
        briefs = (template.get("default_brief"), display.get(template["template_id"], {}).get("default_brief"))
        template["given_briefs"] = [brief for brief in briefs if brief]
    if english():
        listed = [_english(skill) if skill["source"] == "builtin" else skill for skill in listed]
    library = skill_library()
    for item in library.list():
        if item["state"] == "ready":
            package = library.load(item["skill_id"])
            shown = {"name": library.title(package), "picture": library.card(package.skill_id).read()["picture"]}
            listed.append(_public(compose_custom_skill(package, core, skills)) | shown)
    return listed
