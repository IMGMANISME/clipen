"""Selectable templates freeze real renderer settings and original motion samples."""

import asyncio
import base64
import hashlib
import json
import subprocess
import unittest
from importlib.resources import files
from unittest.mock import patch

import test_skill_production as fixtures

from clipen.editing import EditAgentTools
from clipen.projects import ProjectError
from clipen.skills import get_skill, list_skills
from clipen.skills.visual_styles import chosen_font_style, chosen_visual_style


class TemplateLibraryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.repo = self.f.repository
        self.project = self.f.project.project_id
        self.repo.cancel(self.project, self.f.run.run_id)

    def tearDown(self):
        self.f.tearDown()

    def test_all_templates_have_unique_rendered_previews_and_playable_silent_samples(self):
        skill = get_skill()
        templates = skill["templates"]
        self.assertGreaterEqual(len(templates), 9)
        self.assertEqual(len({t["template_id"] for t in templates}), len(templates))
        previews = set()
        palettes = set()
        for template in templates:
            with self.subTest(template=template["template_id"]):
                look = chosen_visual_style(skill, template["visual_style_id"])["overrides"]
                chosen_font_style(skill, template["font_style_id"])
                palettes.add(json.dumps(look["palette"], sort_keys=True))
                asset = skill["assets"][template["preview_resource"]]
                encoded = base64.b64decode(asset["data"])
                self.assertTrue(encoded.startswith(b"\x89PNG"))
                self.assertEqual(hashlib.sha256(encoded).hexdigest(), asset["sha256"])
                previews.add(asset["sha256"])
                path = files("clipen.skills").joinpath("builtin", template["sample_resource"])
                result = json.loads(
                    subprocess.check_output(
                        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
                    )
                )
                self.assertEqual([s["codec_type"] for s in result["streams"]], ["video"])
                self.assertEqual(result["streams"][0]["codec_name"], "h264")
                self.assertAlmostEqual(float(result["format"]["duration"]), 8, delta=0.05)
                self.assertEqual(template["sample_duration_seconds"], 8)
                self.assertTrue(template["references"])
                self.assertEqual(look["appearance"]["identity"], template["template_id"])
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                    skill["samples"][template["sample_resource"]]["sha256"],
                )
        self.assertEqual(len(previews), len(templates))
        self.assertEqual(len(palettes), len(templates))
        self.assertEqual(len(list_skills()[0]["templates"]), len(templates))

    def test_template_selection_freezes_font_style_direction_and_is_idempotent(self):
        options = {"skill_id": "travel-program", "intent": "以真實素材製作旅誌", "template_id": "food-review"}
        run, created = self.repo.create_run(self.project, "food-review-template", production=options)
        self.assertTrue(created)
        session = self.repo.production_session(self.project, run.run_id)
        self.assertEqual(session["intent"]["template"]["template_id"], "food-review")
        self.assertEqual(session["intent"]["visual_style_id"], "tpl-food-review")
        self.assertEqual(session["intent"]["font_style_id"], "rounded-tw")
        self.assertEqual(session["skill"]["selected_template_id"], "food-review")
        self.assertIn("第一口", session["intent"]["template"]["editorial_direction"])
        replay, created = self.repo.create_run(self.project, "food-review-template", production=options)
        self.assertFalse(created)
        self.assertEqual(replay.run_id, run.run_id)
        tools = EditAgentTools(self.repo, self.project, run.run_id)
        tools.activate()
        try:
            self.assertEqual(
                tools.call("get_edit_status", {}).payload["intent"]["template"], session["intent"]["template"]
            )
            tools.call(
                "set_canvas",
                {
                    "width": 640,
                    "height": 360,
                    "summary": "畫布",
                    "expected_revision_id": run.current_revision_id,
                    "mutation_id": "template-canvas",
                },
            )
        finally:
            tools.close_production()
        self.repo.cancel(self.project, run.run_id)
        current = self.repo.current_revision(self.project, run.run_id)
        self.repo.request_refinement(
            self.project, run.run_id, "keep-template", current.revision_id, "保留風格，只修改標題"
        )
        self.assertEqual(
            self.repo.production_session(self.project, run.run_id)["intent"]["template"], session["intent"]["template"]
        )

    def test_a_revision_reads_clipens_current_built_in_skills(self):
        options = {"skill_id": "travel-program", "intent": "以真實素材製作旅誌", "template_id": "food-review"}
        run, _ = self.repo.create_run(self.project, "older-rules", production=options)
        session = self.repo.production_session(self.project, run.run_id)
        template = session["skill"]["template"]["skill_resource"]
        # The film was made under older rules, an older version of its template and a file since moved.
        skill = session["skill"]
        skill["resources"]["components/design.md"] = "舊規則"
        skill["resources"][template] = "舊樣板"
        skill["resources"]["references/story.md"] = "搬走的舊檔"
        with self.repo.projects.connect(self.project) as db:
            db.execute(
                "UPDATE production_sessions SET skill_json=? WHERE run_id=?",
                (json.dumps(skill, ensure_ascii=False), run.run_id),
            )
            db.commit()
        self.repo.cancel(self.project, run.run_id)
        current = self.repo.current_revision(self.project, run.run_id)
        self.repo.request_refinement(self.project, run.run_id, "newer-rules", current.revision_id, "元件改成剪紙風格")
        resources = self.repo.production_session(self.project, run.run_id)["skill"]["resources"]
        self.assertEqual(
            resources["components/design.md"],
            files("clipen.skills").joinpath("builtin/components/design.md").read_text(encoding="utf-8"),
        )
        self.assertEqual(
            resources[template], files("clipen.skills").joinpath("builtin/" + template).read_text(encoding="utf-8")
        )
        self.assertNotIn("references/story.md", resources)
        self.assertIn("skills/clipen-basic/references/story.md", resources)

    def test_unknown_or_conflicting_templates_are_rejected(self):
        for values in ({"template_id": "unknown"}, {"template_id": "travel-vlog", "visual_style_id": "cinema"}):
            with self.assertRaises(ProjectError):
                self.repo.create_run(
                    self.project,
                    "invalid-template",
                    production={"skill_id": "travel-program", "intent": "測試模板", **values},
                )
        run, _ = self.repo.create_run(
            self.project,
            "font-override",
            production={
                "skill_id": "travel-program",
                "intent": "模板換字體",
                "template_id": "travel-vlog",
                "font_style_id": "calligraphy",
            },
        )
        self.assertEqual(
            self.repo.production_session(self.project, run.run_id)["intent"]["font_style_id"], "calligraphy"
        )

    def test_custom_style_selection_also_binds_the_matching_template_skill(self):
        options = {
            "skill_id": "travel-program",
            "intent": "用夜色的節目風格",
            "visual_style_id": "tpl-daily-vlog",
            "font_style_id": "handwriting",
        }
        run, _ = self.repo.create_run(self.project, "custom-style-skill", production=options)
        session = self.repo.production_session(self.project, run.run_id)
        self.assertEqual(session["skill"]["selected_template_id"], "daily-vlog")
        self.assertEqual(session["skill"]["skill_id"], "clipen-daily-vlog")
        self.assertEqual(
            [e["skill_id"] for e in session["skill"]["skill_chain"]], ["clipen-basic", "clipen-daily-vlog"]
        )
        self.assertEqual(session["intent"]["font_style_id"], "handwriting")
        self.assertEqual(session["skill"]["selected_font_style_id"], "handwriting")

    def test_new_style_is_available_to_native_mcp_and_old_frozen_sessions_reject_it(self):
        # The existing session already freezes the newly installed template collection.
        frozen = self.repo.production_session(self.project, self.f.run.run_id)["skill"]
        self.assertIn("tpl-daily-vlog", {s["visual_style_id"] for s in frozen["visual_styles"]})
        skill = get_skill()
        old = {**skill, "visual_styles": [s for s in skill["visual_styles"] if s["visual_style_id"] == "variety"]}
        with self.assertRaises(ProjectError):
            chosen_visual_style(old, "tpl-daily-vlog")

    def test_sample_endpoint_requires_auth_and_supports_range_requests(self):
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator

        static = self.f.root / "static"
        static.mkdir()
        (static / "index.html").write_text("Clipen")
        coordinator = EditAgentCoordinator(self.repo, self.f.root)
        app = create_app(
            ControllerConfig(static),
            ProviderStatus("Codex", ProviderState.READY, "ready"),
            LocalSessionAuthority(),
            edit_agents=coordinator,
        )

        def request(method, path, headers=None):
            return asyncio.run(request_app(app, method, path, headers=headers))

        try:
            url = "/api/production/skills/travel-program/templates/travel-vlog/sample"
            self.assertEqual(request("GET", url)[0], 401)
            _, headers, _ = request(
                "POST", "/api/session/connect", {"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"}
            )
            auth = {"cookie": headers["set-cookie"].split(";", 1)[0]}
            code, headers, body = request("GET", url, {**auth, "range": "bytes=0-63"})
            self.assertEqual(code, 206)
            self.assertEqual(headers["content-type"], "video/mp4")
            self.assertEqual(len(body), 64)
            self.assertEqual(request("GET", url.replace("travel-vlog", "unknown"), auth)[0], 404)
        finally:
            coordinator.close()

    def test_each_template_loads_its_own_skill_through_the_default_mcp_read(self):
        from clipen.skills.catalog import builtin_skills

        skill = get_skill()
        core, builtin = builtin_skills()
        instructions = set()
        for template in skill["templates"]:
            with self.subTest(template=template["template_id"]):
                run, _ = self.repo.create_run(
                    self.project,
                    "own-skill-" + template["template_id"],
                    production={
                        "skill_id": "travel-program",
                        "intent": "照選定模板製作，保留使用者指定內容",
                        "template_id": template["template_id"],
                    },
                )
                session = self.repo.production_session(self.project, run.run_id)
                chain = session["skill"]["skill_chain"]
                selected = chain[-1]
                # Each template is its own skill over the default Skill and the production core.
                self.assertEqual([e["skill_id"] for e in chain[:-1]], ["clipen-basic"])
                self.assertEqual(selected["resource"], template["skill_resource"])
                self.assertEqual(selected["content_hash"], session["intent"]["template"]["skill"]["content_hash"])
                self.assertEqual(template["visual_style_id"], session["intent"]["visual_style_id"])
                self.assertEqual(template["font_style_id"], session["intent"]["font_style_id"])
                tools = EditAgentTools(self.repo, self.project, run.run_id)
                tools.activate()
                try:
                    result = tools.call("read_production_skill", {}).payload
                    own = tools.call("read_production_skill", {"resource": selected["resource"]}).payload["content"]
                    self.assertIn(own, result["content"])
                    self.assertTrue(result["content"].startswith(core["resources"]["SKILL.md"]))
                    self.assertEqual(result["applied_template_skills"], chain)
                    self.assertEqual(result["skill"]["skill_chain"], chain)
                    instructions.add(hashlib.sha256(own.encode()).hexdigest())
                    for other in skill["templates"]:
                        if other["template_id"] != template["template_id"]:
                            other_text = builtin[other["skill"]["skill_id"]]["resources"][other["skill_resource"]]
                            self.assertNotIn(other_text, result["content"])
                finally:
                    tools.close_production()
                self.repo.cancel(self.project, run.run_id)
        self.assertEqual(len(instructions), len(skill["templates"]))

    def test_the_travel_vfx_template_reaches_the_ai_with_its_light_rules(self):
        run, _ = self.repo.create_run(
            self.project,
            "vfx-light-rules",
            production={"skill_id": "clipen-basic", "intent": "東京 Reels", "template_id": "travel-vfx-reels"},
        )
        tools = EditAgentTools(self.repo, self.project, run.run_id)
        tools.activate()
        try:
            content = tools.call("read_production_skill", {"resource": "SKILL.md"}).payload["content"]
            delivery = tools.call("read_production_skill", {"resource": "references/delivery.md"}).payload["content"]
            # Every kind guide the reading map names opens; the AI is told not to guess other names.
            kinds = "title caption transition effect kinetic-type info-card map chart reaction".split()
            for kind in kinds:
                tools.call("read_production_skill", {"resource": f"components/kinds/{kind}.md"})
        finally:
            tools.close_production()
        # Light needs a source in the shot, must look like light rather than a grey mask, and must be seen.
        for rule in ("光影要有來源", "不要做光影", "光影要像真的光", "像遮罩，不像光", "融合不是隱形"):
            self.assertIn(rule, content)
        # Each turn reads only what it needs, and a revision renders the film at most twice.
        self.assertIn("各回合讀什麼", content)
        self.assertIn("一次修改最多輸出整支片兩次", delivery)
        # Planning opens only the techniques it uses, never more than the plan adopts.
        self.assertIn("不超過計畫裡實際採用的手法數量", content)
        self.assertIn("、".join(kinds), content)

    def test_the_first_four_templates_carry_measurable_taste_and_their_own_length(self):
        from clipen.editing.film_checks import duration_range, standards
        from clipen.skills.catalog import builtin_skills

        cases = {
            # template: (16:9 default, 9:16 default, its words for the reaction budget)
            "travel-vlog": ((120.0, 240.0), (45.0, 60.0), "反應大字整支片 2–3 次"),
            "food-review": ((45.0, 60.0), (45.0, 60.0), "反應大字整支片最多 2 次"),
            "product-unboxing": ((90.0, 180.0), (45.0, 60.0), "反應大字整支片最多 2 次"),
            "daily-vlog": ((45.0, 60.0), (45.0, 60.0), "反應大字整支片最多 4 次"),
        }
        for template, (wide, tall, reactions) in cases.items():
            with self.subTest(template=template):
                run, _ = self.repo.create_run(
                    self.project,
                    f"taste-{template}",
                    production={"skill_id": "clipen-basic", "intent": "剪一支", "template_id": template},
                )
                skill = self.repo.production_session(self.project, run.run_id)["skill"]
                standard = standards(skill)
                # The length a person left empty is measured against the template's own range...
                self.assertEqual(duration_range(standard, {"aspect_ratio": "16:9"}), wide)
                self.assertEqual(duration_range(standard, {"aspect_ratio": "9:16"}), tall)
                # ...a length the person set still wins, and no other measured floor moves.
                self.assertEqual(
                    duration_range(standard, {"aspect_ratio": "16:9", "target_duration_seconds": 300}), (270.0, 330.0)
                )
                core = builtin_skills()[0]["manifest"]["film_checks"]
                self.assertEqual(
                    {k: v for k, v in standard.items() if k != "duration_seconds"},
                    {k: v for k, v in core.items() if k != "duration_seconds"},
                )
                tools = EditAgentTools(self.repo, self.project, run.run_id)
                tools.activate()
                try:
                    content = tools.call("read_production_skill", {"resource": "SKILL.md"}).payload["content"]
                finally:
                    tools.close_production()
                    self.repo.cancel(self.project, run.run_id)
                for section in (
                    "## 片長",
                    "## 節奏",
                    "## Hero moment",
                    "## 說話與反應",
                    "## 調色",
                    "## 字的預算",
                    "不整支重看",
                    reactions,
                ):
                    self.assertIn(section, content)
        # Information first: the unboxing designs with spec cards and callouts, not glitch effects.
        unboxing = builtin_skills()[1]["clipen-product-unboxing"]
        self.assertNotIn("glitch-rgb-cut", unboxing["editing_skills"])
        self.assertIn("規格卡、段落標示、引線標註", unboxing["resources"][unboxing["resource"]])
        food = next(t for t in builtin_skills()[0]["templates"] if t["template_id"] == "food-review")
        self.assertEqual(food["category"], "生活")

    def test_the_second_six_templates_carry_measurable_taste_and_their_own_length(self):
        from clipen.editing.film_checks import duration_range, standards
        from clipen.skills.catalog import builtin_skills

        core = builtin_skills()[0]["manifest"]["film_checks"]
        cases = {
            # template: (16:9 default, words each must carry)
            "product-demo": ((60.0, 120.0), ("## 設計畫面（不用特效）", "結果清楚、對焦的畫面至少停 2 秒")),
            "product-review": ((90.0, 180.0), ("## 設計畫面（不用特效）", "結論大字整支片一次")),
            "travel-program": ((120.0, 240.0), ("## 說話與反應", "引言卡整支片最多 3 次")),
            "event-recap": ((60.0, 120.0), ("結尾不要收進黑邊", "致詞、誓詞只留關鍵句時")),
            "shorts-highlight": ((60.0, 120.0), ("照核心的直式預設（45–60 秒）", "整支片最多 6 個")),
            "travel-highlight": ((60.0, 120.0), ("結尾不要收進黑邊", "地點標示整支片最多 4 個")),
        }
        for template, (wide, words) in cases.items():
            with self.subTest(template=template):
                run, _ = self.repo.create_run(
                    self.project,
                    f"taste-{template}",
                    production={"skill_id": "clipen-basic", "intent": "剪一支", "template_id": template},
                )
                standard = standards(self.repo.production_session(self.project, run.run_id)["skill"])
                self.assertEqual(duration_range(standard, {"aspect_ratio": "16:9"}), wide)
                # Vertical keeps the core default; no other measured floor moves.
                self.assertEqual(duration_range(standard, {"aspect_ratio": "9:16"}), (45.0, 60.0))
                self.assertEqual(
                    {k: v for k, v in standard.items() if k != "duration_seconds"},
                    {k: v for k, v in core.items() if k != "duration_seconds"},
                )
                tools = EditAgentTools(self.repo, self.project, run.run_id)
                tools.activate()
                try:
                    content = tools.call("read_production_skill", {"resource": "SKILL.md"}).payload["content"]
                finally:
                    tools.close_production()
                    self.repo.cancel(self.project, run.run_id)
                for section in ("## Hero moment", "## 字的預算", "## 調色", "不整支重看", *words):
                    self.assertIn(section, content)
                # The old whole-film look is gone from every acceptance list.
                self.assertNotIn("靜音看一遍", content)

    def test_every_template_offers_its_own_default_request_in_both_languages(self):
        from clipen.i18n import speaking
        from clipen.skills.catalog import list_skills

        def requests():
            listed = next(s for s in list_skills() if s["skill_id"] == "clipen-basic")["templates"]
            return {t["template_id"]: t["default_brief"] for t in listed}

        with speaking("zh-TW"):
            chinese = requests()
        with speaking("en"):
            english = requests()
        self.assertEqual(len(chinese), 11)
        self.assertEqual(len(set(chinese.values())), 11)
        self.assertTrue(chinese["food-review"].startswith("用素材剪出一支探店影片"))
        self.assertTrue(english["food-review"].startswith("Cut the footage into a food spot video"))
        self.assertEqual(set(english), set(chinese))
        # Speech needs captions at an event; information films still carry music.
        self.assertIn("加上字幕和配樂", chinese["event-recap"])
        for template in ("product-unboxing", "product-review", "product-demo"):
            self.assertTrue(chinese[template].endswith("加上字幕和配樂。"))
            self.assertTrue(english[template].endswith("with captions and music."))

    def test_refinement_and_replay_keep_the_frozen_template_skill_after_catalog_changes(self):
        options = {"skill_id": "travel-program", "intent": "做一集日常研究", "template_id": "food-review"}
        run, _ = self.repo.create_run(self.project, "frozen-template-skill", production=options)
        frozen = self.repo.production_session(self.project, run.run_id)["skill"]
        selected = frozen["skill_chain"][-1]

        def updated(skill_id="travel-program"):
            # The catalog now ships a newer food-review Skill than the frozen one.
            from clipen.skills.catalog import get_skill as live

            value = live(skill_id)
            if skill_id == "clipen-food-review":
                value["resources"][selected["resource"]] = "updated instructions must not replace the frozen session"
                value["version"] = "2.0.0"
            return value

        self.repo.cancel(self.project, run.run_id)
        revision = self.repo.current_revision(self.project, run.run_id)
        with patch("clipen.skills.get_skill", side_effect=updated):
            replay, created = self.repo.create_run(self.project, "frozen-template-skill", production=options)
            self.assertFalse(created)
            self.assertEqual(replay.run_id, run.run_id)
            self.repo.request_refinement(
                self.project, run.run_id, "polish-frozen-skill", revision.revision_id, "保留風格，修改措辭"
            )
            tools = EditAgentTools(self.repo, self.project, run.run_id)
            tools.activate()
            try:
                result = tools.call("read_production_skill", {}).payload
                self.assertIn(frozen["resources"][selected["resource"]], result["content"])
                self.assertNotIn("updated instructions must not replace", result["content"])
                self.assertEqual(result["applied_template_skills"][-1], selected)
            finally:
                tools.close_production()

    def _refinement_events(self, run_id):
        with self.repo.projects.connect(self.project) as db:
            rows = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='refinement_requested' ORDER BY sequence",
                (run_id,),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def test_refinement_event_records_core_version_before_and_after(self):
        options = {"skill_id": "travel-program", "intent": "做一集日常研究", "template_id": "food-review"}
        run, _ = self.repo.create_run(self.project, "core-trace", production=options)
        frozen = self.repo.production_session(self.project, run.run_id)["skill"]
        ref = {"version": frozen["core"]["version"], "content_hash": frozen["core"]["content_hash"]}
        self.repo.cancel(self.project, run.run_id)
        revision = self.repo.current_revision(self.project, run.run_id)

        # Nothing changed in the catalog: the current core is still recorded, flagged unchanged.
        self.repo.request_refinement(self.project, run.run_id, "core-same", revision.revision_id, "第一輪")
        first = self._refinement_events(run.run_id)[-1]["core_versions"]
        self.assertEqual(first, {"before": ref, "after": ref, "changed": False})

        # A newer installed core replaces the frozen one and the event names both.
        newer = {"version": "9.9.9", "content_hash": "newhash"}
        from clipen.skills import catalog

        real = catalog.with_current_core

        def bumped(skill):
            return {**real(skill), "core": {**skill["core"], **newer}, "editing_arsenal": ["changed"]}

        self.repo.cancel(self.project, run.run_id)
        revision = self.repo.current_revision(self.project, run.run_id)
        with patch.object(catalog, "with_current_core", bumped):
            self.repo.request_refinement(self.project, run.run_id, "core-bumped", revision.revision_id, "第二輪")
        second = self._refinement_events(run.run_id)[-1]["core_versions"]
        self.assertEqual(second, {"before": ref, "after": newer, "changed": True})
        stored = self.repo.production_session(self.project, run.run_id)["skill"]["core"]
        self.assertEqual({k: stored[k] for k in newer}, newer)

    def test_legacy_frozen_sessions_can_still_read_their_original_skill(self):
        tools = EditAgentTools(self.repo, self.project, self.f.run.run_id)
        # Sessions frozen before the core/skill split have no skill_chain.
        old = get_skill()
        old.pop("skill_chain")
        old.pop("selected_template_skill", None)
        old["resources"] = {
            k: v for k, v in old["resources"].items() if not k.startswith(("template-skills/", "skills/"))
        }
        with patch.object(tools, "_skill_value", return_value=old):
            result = tools._production_read_production_skill({}).payload
        self.assertEqual(result["content"], old["resources"]["SKILL.md"])
        self.assertEqual(result["applied_template_skills"], [])

    def test_skill_instruction_changes_update_hashes_and_invalid_bindings_are_rejected(self):
        import shutil
        import tempfile
        from pathlib import Path

        original = get_skill()
        travel_vlog = next(t for t in original["templates"] if t["template_id"] == "travel-vlog")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(str(files("clipen.skills").joinpath("builtin")), root / "builtin")
            document = root / "builtin" / travel_vlog["skill_resource"]
            document.write_text(document.read_text() + "\n本次增加新的故事驗收條件。\n")
            with patch("clipen.skills.catalog.files", return_value=root):
                first, other = get_skill("clipen-travel-vlog"), get_skill("clipen-product-demo")
            self.assertNotEqual(get_skill("clipen-travel-vlog")["content_hash"], first["content_hash"])
            self.assertEqual(get_skill("clipen-product-demo")["content_hash"], other["content_hash"])
            manifest = document.parent / "manifest.json"
            value = json.loads(manifest.read_text())
            value["visual_style_id"] = "tpl-product-demo"
            manifest.write_text(json.dumps(value))
            with patch("clipen.skills.catalog.files", return_value=root), self.assertRaises(ProjectError) as error:
                get_skill()
            self.assertEqual(error.exception.code, "template_skill_invalid")

    def test_template_verified_tiers_come_from_data_and_survive_english_locale(self):
        expected_verified = [
            "travel-vfx-reels",
            "travel-vlog",
            "food-review",
            "product-unboxing",
            "daily-vlog",
        ]
        expected_experimental = [
            "travel-highlight",
            "shorts-highlight",
            "event-recap",
            "product-review",
            "product-demo",
            "travel-program",
        ]
        for english_mode in (False, True):
            with patch("clipen.i18n.english", return_value=english_mode):
                gallery = next(skill for skill in list_skills() if skill["templates"])
            templates = gallery["templates"]
            self.assertEqual([t["template_id"] for t in templates], expected_verified + expected_experimental)
            self.assertEqual([t["template_id"] for t in templates if t.get("verified") is True], expected_verified)
            self.assertEqual([t["template_id"] for t in templates if t.get("verified") is False], expected_experimental)
