"""Read-only skill packages. Source footage and project facts never enter them.

A production skill is composed from three layers and frozen per session:

- the Clipen production core (``builtin/SKILL.md`` and ``builtin/references``),
  always read first and never overridden;
- the built-in design library (components, visual styles, fonts, previews)
  that the renderer can actually draw;
- a chain of instruction skills: a built-in genre or template skill, or a
  user's custom skill optionally extending one of them;
- the arsenal of built-in editing Skills (``builtin/editing-skills``): one
  technique each, cited by the style Skills that use it and open to the AI.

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
    "references/delivery.md",
    "components/design.md",
)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _root():
    return files("clipen.skills").joinpath("builtin")


EDITING_FOLDER = "editing-skills/"


def _arsenal(root):
    """The built-in editing Skills: their files by path and a summary of each."""
    resources, summaries = {}, []
    folder = root.joinpath(EDITING_FOLDER)
    for skill_id in sorted(child.name for child in folder.iterdir() if child.is_dir()):
        base = f"{EDITING_FOLDER}{skill_id}/"
        files = {base + name: root.joinpath(base + name).read_text(encoding="utf-8") for name in _files(root, base)}
        manifest = json.loads(files[base + "manifest.json"])
        if manifest["skill_id"] != skill_id or base + "SKILL.md" not in files:
            raise ProjectError("editing_skill_invalid", "內建剪輯 Skill 的資料夾與 manifest 不一致。", status_code=409)
        resources.update(files)
        summaries.append(
            {k: manifest[k] for k in ("skill_id", "version", "name", "description")} | {"resource": base + "SKILL.md"}
        )
    return resources, summaries


def _cited(manifest, arsenal):
    """The editing Skills a style Skill cites, each one that exists in the arsenal."""
    cited = manifest.get("editing_skills", [])
    known = {e["skill_id"] for e in arsenal}
    if not isinstance(cited, list) or not set(cited) <= known or len(set(cited)) != len(cited):
        raise ProjectError("editing_skill_invalid", "風格 Skill 引用了不存在的剪輯 Skill。", status_code=409)
    return cited


def _core():
    """The production core and the design library every skill shares."""
    root = _root()
    resources = {name: root.joinpath(name).read_text(encoding="utf-8") for name in _CORE_PATHS}
    arsenal_resources, arsenal = _arsenal(root)
    resources.update(arsenal_resources)
    styles = json.loads(resources["visual_styles.json"])
    fonts = json.loads(resources["font_styles.json"])
    templates = json.loads(resources["templates.json"])
    samples = {
        t["sample_resource"]: {
            "mime_type": "video/mp4",
            "sha256": hashlib.sha256(root.joinpath(t["sample_resource"]).read_bytes()).hexdigest(),
        }
        for t in templates
    }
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
        "samples": samples,
        "visual_styles": styles,
        "font_styles": fonts,
        "templates": templates,
        "editing_skills": arsenal,
        "content_hash": _digest({"resources": resources, "assets": assets, "samples": samples}),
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
        resources = {
            folder + name: root.joinpath(folder + name).read_text(encoding="utf-8") for name in _files(root, folder)
        }
        manifest = json.loads(resources[folder + "manifest.json"])
        skills[skill_id] = {
            **{k: manifest[k] for k in ("skill_id", "version", "name", "description")},
            "kind": "genre",
            "resource": folder + "SKILL.md",
            "resources": resources,
            "binding": {},
            "delivery": manifest.get("delivery", []),
            "editing_skills": _cited(manifest, core["editing_skills"]),
            "content_hash": _digest(resources),
        }
    for template in core["templates"]:
        resource = template["skill_resource"]
        manifest_resource = resource.rsplit("/", 1)[0] + "/manifest.json"
        resources = {
            resource: root.joinpath(resource).read_text(encoding="utf-8"),
            manifest_resource: root.joinpath(manifest_resource).read_text(encoding="utf-8"),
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
            | ({"duration_seconds": binding["duration_seconds"]} if "duration_seconds" in binding else {}),
            "delivery": binding.get("delivery", []),
            "editing_skills": _cited(binding, core["editing_skills"]),
        }
    return skills


def _chain_entry(entry, source):
    return (
        {k: entry[k] for k in ("skill_id", "version", "resource", "content_hash")}
        | {"source": source, "delivery": entry.get("delivery", [])}
        | ({"editing_skills": entry["editing_skills"]} if entry.get("editing_skills") else {})
    )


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
        "core": {"skill_id": CORE_ID, "version": core["manifest"]["version"], "content_hash": core["content_hash"]},
        "skill_chain": [_chain_entry(e, e.get("source", "builtin")) for e in chain],
        # Every built-in editing Skill, for the AI to read when one fits.
        "editing_arsenal": core["editing_skills"],
        # What the film must have to be delivered: only what a selected Skill asks for.
        "delivery": deliveries(chain),
        "resources": resources,
        "assets": merged_assets,
        "samples": core["samples"],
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
    frozen copy is kept. Built-in files a newer Clipen moved or removed go with the old version.
    """
    core, skills = builtin_skills()
    chain = skill.get("skill_chain") or []
    builtin = [e for e in chain if e.get("source", "builtin") == "builtin" and e["skill_id"] in skills]
    custom = [e for e in chain if e not in builtin]
    # Sessions frozen before the chain was recorded name only the skill they were made with.
    anchor = builtin[-1]["skill_id"] if builtin else None if custom else skill.get("skill_id", BUILTIN_SKILL)
    lineup = lineage(anchor if anchor in skills else BUILTIN_SKILL, skills) if builtin or not custom else []
    resources = {k: v for k, v in skill["resources"].items() if k.startswith("custom/")}
    resources.update(core["resources"])
    for entry in lineup:
        resources.update(entry["resources"])
    if resources == skill["resources"] and skill.get("editing_arsenal") == core["editing_skills"]:
        return skill
    return {
        **skill,
        "resources": resources,
        "core": {**skill["core"], "version": core["manifest"]["version"], "content_hash": core["content_hash"]},
        "skill_chain": [_chain_entry(e, "builtin") for e in lineup] + custom,
        "editing_arsenal": core["editing_skills"],
        "delivery": deliveries(lineup + custom),
    }


def with_editing_skills(skill, wanted):
    """The film's Skills with exactly these editing Skills on top, in this order.

    An editing Skill is a technique or style that stacks on any template. Ones already on the film
    keep their frozen copy; new ones come from Clipen's own techniques or the person's library.
    """
    wanted = list(dict.fromkeys(wanted))
    if not all(isinstance(i, str) for i in wanted):
        raise ProjectError("editing_skills_invalid", "剪輯 Skill 要用它的 id 指定。", status_code=422)
    chain = skill.get("skill_chain") or []
    kept = {e["skill_id"]: e for e in chain if e.get("kind") == "editing"}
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
    # Clipen's own techniques (the arsenal) can be chosen too; their files are already part of the core.
    arsenal = {e["skill_id"]: e for e in skill.get("editing_arsenal") or []}
    entries = []
    for skill_id in wanted:
        if skill_id in kept:
            entries.append(kept[skill_id])
            continue
        if skill_id in arsenal and arsenal[skill_id]["resource"] in resources:
            technique = arsenal[skill_id]
            entries.append(
                {
                    "skill_id": skill_id,
                    "version": technique["version"],
                    "resource": technique["resource"],
                    "content_hash": hashlib.sha256(resources[technique["resource"]].encode("utf-8")).hexdigest(),
                    "source": "builtin",
                    "kind": "editing",
                    "name": technique["name"],
                    "delivery": [],
                }
            )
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
        if e.get("kind") == "editing"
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
    return compose_custom_skill(package, core, skills)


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
        for reference in template.get("references", []):
            for key in ("title", "takeaway"):
                reference[key] = display["references"].get(reference.get(key), reference.get(key))
    return skill


def list_editing_techniques():
    """Clipen's own editing techniques, as the person picks them: id, name and what each does."""
    from clipen.i18n import english

    core = _core()
    display = (
        json.loads(_root().joinpath("display.en.json").read_text(encoding="utf-8")).get("editing_skills", {})
        if english()
        else {}
    )
    return [
        {
            "skill_id": e["skill_id"],
            "name": display.get(e["skill_id"], {}).get("name", e["name"]),
            "description": display.get(e["skill_id"], {}).get("description", e["description"]),
            "source": "builtin",
        }
        for e in core["editing_skills"]
    ]


def list_skills():
    from clipen.i18n import english

    core, skills = builtin_skills()
    listed = [_public(compose(lineage(skill_id, skills), core=core)) for skill_id in skills]
    if english():
        listed = [_english(skill) if skill["source"] == "builtin" else skill for skill in listed]
    library = skill_library()
    for item in library.list():
        if item["state"] == "ready":
            listed.append(_public(compose_custom_skill(library.load(item["skill_id"]), core, skills)))
    return listed
