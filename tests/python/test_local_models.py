"""Changing over to the next model of a family and back, with stand-in models run by the real workers."""

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest import mock

import model_stand_ins as stand_ins

from clipen.asr_release import choose_release, quick_release_is_ready
from clipen.local_models import catalog, choice, compare, upgrade
from clipen.local_models.catalog import find, newest, releases, using

REPO = Path(__file__).resolve().parents[2]
try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy and Pillow belong to Clipen's runtime") from None


class ListTests(unittest.TestCase):
    def test_every_entry_is_pinned_and_can_be_run(self) -> None:
        shipped = catalog._shipped()
        self.assertEqual(shipped.skipped, ())
        for release in shipped.releases:
            self.assertTrue(release.pinned)
            self.assertTrue(release.worker.is_file(), release.worker)
            if release.requirements:
                self.assertTrue((REPO / "requirements" / release.requirements).is_file())
        self.assertEqual(len({r.release_id for r in shipped.releases}), len(shipped.releases))

    def test_models_people_have_stay_listed(self) -> None:
        """Taking an entry out would make computers that use it download another before Clipen opens."""
        for job, target, identifier in (
            ("speech", "mac", "qwen3-asr-1.7b-confidence-v1"),
            ("speech", "windows-gpu", "qwen3-asr-1.7b-torch-cuda-v1"),
            ("speech", "windows-cpu", "qwen3-asr-0.6b-torch-cpu-v1"),
            ("alignment", "mac", "qwen3-0.6b-8bit-v1"),
            ("alignment", "windows", "qwen3-forcedaligner-0.6b-torch-v1"),
            ("cutout", "mac", "sam2.1-tiny-coreml-v1"),
            ("cutout", "windows", "sam2.1-tiny-onnx-v1"),
        ):
            self.assertIn(identifier, [r.release_id for r in releases(job, target)])
        self.assertEqual(find("alignment", "qwen3-0.6b-8bit-v1").receipt["runtime"], "mlx-audio-0.6.0")

    def test_an_entry_this_clipen_cannot_use_is_left_out_and_said(self) -> None:
        raw = json.loads((REPO / "src/clipen/local_models/catalog.json").read_text(encoding="utf-8"))
        good = raw["releases"][0]

        def changed(**model):
            return {**good, "id": "next", "model": {**good["model"], **model}}

        file = good["model"]["files"][0]
        for entry in (
            {**good, "id": "next", "family": "another-family"},
            {**good, "id": "next", "job": "juggling"},
            changed(revision="main"),
            changed(files=[]),
            changed(files=[[file[0], file[1], "short"]]),
            changed(files=[["../outside", 1, file[2]]]),
            changed(repository="https://elsewhere.example/model"),
            {"id": "next"},
        ):
            read = catalog.parse({**raw, "releases": [*raw["releases"], entry]})
            self.assertEqual(len(read.skipped), 1, entry)
            self.assertEqual(len(read.releases), len(raw["releases"]))
        self.assertEqual(catalog.parse({"schema": 99}).releases, ())

    def test_another_kind_of_work_fits_without_touching_the_rest(self) -> None:
        """Listening to music, say: one entry in JOBS and one in the list."""
        raw = json.loads((REPO / "src/clipen/local_models/catalog.json").read_text(encoding="utf-8"))
        like = next(entry for entry in raw["releases"] if entry["job"] == "cutout" and entry["target"] == "mac")
        ears = {**like, "id": "ears-1", "job": "music", "family": "ears", "backend": "onnx"}
        job = catalog.Job("music", {("ears", "onnx"): "editing/cutout_worker.py"})
        with mock.patch.dict(catalog.JOBS, {"music": job}), tempfile.TemporaryDirectory() as folder:
            read = catalog.parse({**raw, "releases": [*raw["releases"], ears, {**ears, "id": "ears-2"}]})
            self.assertEqual(read.skipped, ())
            with using(*read.releases):
                data = Path(folder)
                self.assertEqual(choice.active(data, "music", "mac").release_id, "ears-2")
                (data / "music" / "ears-1").mkdir(parents=True)
                self.assertEqual(choice.active(data, "music", "mac").release_id, "ears-1")
                self.assertEqual(choice.offered(data, "music", "mac").release_id, "ears-2")
                with mock.patch("clipen.places.WINDOWS", False):
                    self.assertIn("ears-1", [one.release_id for one in [upgrade.in_use(data, "music")]])

    def test_the_next_model_is_added_by_a_script_and_only_as_data(self) -> None:
        sys.path.insert(0, str(REPO / "scripts"))
        self.addCleanup(sys.path.remove, str(REPO / "scripts"))
        import pin_model

        text = pin_model.LIST.read_text(encoding="utf-8")
        listed = json.loads(text)
        self.assertEqual(pin_model.written(listed) + "\n", text)
        big, small = "a" * 64, b"{}"
        answers = {
            "api/models/owner/next": {"sha": "b" * 40},
            f"api/models/owner/next/tree/{'b' * 40}?recursive=true": [
                {"type": "file", "path": "model.safetensors", "lfs": {"size": 5, "oid": big}},
                {"type": "file", "path": "config.json"},
                {"type": "file", "path": "README.md"},
                {"type": "directory", "path": "extra"},
            ],
        }

        def get(url):
            path = url.removeprefix("https://huggingface.co/")
            return json.dumps(answers[path]).encode() if path in answers else small

        with redirect_stdout(StringIO()), mock.patch("sys.stderr", StringIO()):
            revision, files = pin_model.pin("owner/next", None, "", list(pin_model._KEEP), get)
        self.assertEqual([file[0] for file in files], ["config.json", "model.safetensors"])
        model = {"id": "next", "name": "Next", "repository": "owner/next", "revision": revision, "files": files}
        pin_model.add(
            listed, "qwen3-asr-1.7b-confidence-v1", model, identifier="next-v1", requirements=None, packages=[]
        )
        read = catalog.parse(listed)
        self.assertEqual(read.skipped, ())
        with using(*read.releases):
            self.assertEqual(newest("speech", "mac").release_id, "next-v1")
            self.assertEqual(newest("speech", "windows-gpu").release_id, "qwen3-asr-1.7b-torch-cuda-v1")
        with self.assertRaises(SystemExit):
            pin_model.add(listed, "next-v1", model, identifier="next-v1", requirements=None, packages=[])


class ChangingTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name).resolve() / "Clipen"
        self.data.mkdir()
        self.mac = stand_ins.Computer(self, self.data)

    def listed(self, *made) -> None:
        """What the list holds from here on, and what can be downloaded."""
        for _, files in made:
            self.mac.web.files.update(files)
        listing = using(*(entry for entry, _ in made))
        listing.__enter__()
        self.addCleanup(listing.__exit__, None, None, None)

    def set_up(self, job: str) -> None:
        """The first setup of a job, as Clipen does it."""
        upgrade._install(self.data, self.mac.requirements, self.wanted(job), self.mac.cancel, lambda _: None)

    def wanted(self, job: str):
        return choice.active(self.data, job, "mac")

    def change(self, job: str, step=upgrade.upgrade, **options):
        told = []
        result = step(self.data, job, self.mac.requirements, progress=told.append, **options)
        return result, told

    def fails(self, kind: str, job: str, step=upgrade.upgrade, **options) -> str:
        with self.assertRaises(upgrade.Failed) as raised:
            self.change(job, step, **options)
        self.assertEqual(raised.exception.kind, kind, raised.exception)
        return str(raised.exception)

    def hear(self) -> str:
        """What the speech recognition in use makes of the Chinese sample, through the path the editor uses."""
        from clipen.analysis.audio import PreparedAudio
        from clipen.analysis.setup import ASRSetupManager

        factory, model = ASRSetupManager(self.data, self.mac.requirements).runtime_binding()
        audio = compare.SAMPLES / "zh.wav"
        output = self.data / f"heard-{time.monotonic_ns()}.json"
        output.touch()
        transcriber = factory()
        try:
            return model["id"], transcriber.transcribe(PreparedAudio(audio, *compare._length(audio)), output).text
        finally:
            transcriber.close()

    def on_disk(self, folder: str) -> list[str]:
        return sorted(p.name for p in (self.data / folder).iterdir() if p.is_dir() and not p.name.startswith(".model"))

    def test_speech_moves_to_the_next_generation_and_back(self) -> None:
        old, new = stand_ins.speech("gen-3"), stand_ins.speech("gen-4", "qwen4_asr", extra={"added.json": "{}"})
        self.listed(old)
        self.set_up("speech")
        self.assertEqual(self.hear(), ("gen-3", "砸自己的腳"))
        # Clipen is updated and its list has a newer one: this computer opens as before, on what it has.
        self.listed(old, new)
        asked = len(self.mac.web.asked)
        self.assertEqual(choose_release(self.data).release_id, "gen-3")
        self.assertTrue(quick_release_is_ready(self.data, self.mac.requirements, choose_release(self.data)))
        self.assertEqual(len(self.mac.web.asked), asked)
        seen = upgrade.overview(self.data)
        self.assertEqual((seen[0]["name"], seen[0]["newer"]["name"], seen[0]["before"]), ("gen-3", "gen-4", None))

        result, told = self.change("speech")
        self.assertEqual(result["compared"]["new"], {"zh": 1.0, "en": 1.0})
        self.assertEqual(result["compared"]["in_use"], {"zh": 1.0, "en": 1.0})
        self.assertTrue(told[-1]["comparing"])
        self.assertEqual(self.hear(), ("gen-4", "砸自己的腳"))
        self.assertEqual(self.on_disk("asr"), ["gen-3", "gen-4"])
        self.fails("nothing", "speech")

        # Back at once, from what is still here, and it is not offered again by itself.
        asked = len(self.mac.web.asked)
        self.change("speech", upgrade.back)
        self.assertEqual(self.hear()[0], "gen-3")
        self.assertEqual(len(self.mac.web.asked), asked)
        self.assertIsNone(upgrade.overview(self.data)[0]["newer"])
        # And forward again when asked for by name.
        self.change("speech", again=True)
        self.assertEqual(self.hear()[0], "gen-4")

        # The earlier one goes after two weeks; going back is then a download.
        self.assertEqual(choice.tidy(self.data, "speech", "mac", now=time.time() + 13 * 86400), [])
        self.assertEqual(choice.tidy(self.data, "speech", "mac", now=time.time() + 15 * 86400), ["gen-3"])
        self.assertEqual(self.on_disk("asr"), ["gen-4"])
        self.assertGreater(upgrade.overview(self.data)[0]["before"]["download_bytes"], 0)
        self.change("speech", upgrade.back)
        self.assertEqual(self.hear()[0], "gen-3")

    def test_a_model_that_does_worse_or_cannot_be_read_is_not_taken(self) -> None:
        old = stand_ins.speech("gen-3")
        self.listed(old)
        self.set_up("speech")
        babble = {"Chinese": "完全不一樣的話", "English": "something else entirely"}
        half = {**stand_ins.GOOD, "Chinese": "我不知道"}
        for number, (new, said) in enumerate(
            (
                (stand_ins.speech("bad-1", "qwen4_asr", babble), "zh"),
                (stand_ins.speech("bad-2", "qwen4_asr", half), "zh"),
                # A generation the packages of its entry do not run, one without Chinese, one for other sound.
                (stand_ins.speech("bad-3", "qwen9_asr"), "asr_model_unsupported"),
                (stand_ins.speech("bad-4", support_languages=["English"]), "asr_model_unsupported"),
                (
                    stand_ins.speech("bad-5", extra={"preprocessor_config.json": '{"sampling_rate": 24000}'}),
                    "asr_model_unsupported",
                ),
            )
        ):
            with self.subTest(number=number):
                self.listed(old, new)
                self.assertIn(said, self.fails("not_as_good", "speech"))
                self.assertEqual(self.on_disk("asr"), ["gen-3"])
                self.assertIsNone(upgrade.overview(self.data)[0]["newer"])
        self.assertEqual(self.hear(), ("gen-3", "砸自己的腳"))
        # A later one is offered all the same.
        self.listed(old, stand_ins.speech("bad-1"), stand_ins.speech("gen-5"))
        self.assertEqual(upgrade.overview(self.data)[0]["newer"]["name"], "gen-5")

    def test_a_dropped_line_a_changed_file_and_a_cancel_leave_the_one_in_use(self) -> None:
        old, new = stand_ins.speech("gen-3"), stand_ins.speech("gen-4", "qwen4_asr")
        self.listed(old)
        self.set_up("speech")
        self.listed(old, new)
        self.mac.web.drop_after = 1
        self.fails("offline", "speech")
        self.assertEqual(self.hear()[0], "gen-3")
        self.assertEqual(upgrade.overview(self.data)[0]["newer"]["name"], "gen-4")
        # What came is kept, and not fetched twice.
        self.mac.web.drop_after, before = None, len(self.mac.web.asked)
        whole = dict(self.mac.web.files)
        weights = new[0].url("model.safetensors")
        self.mac.web.files[weights] = b"x" * len(whole[weights])
        self.fails("failed", "speech")
        self.assertNotIn(new[0].url("config.json"), self.mac.web.asked[before:])
        self.assertEqual(self.hear()[0], "gen-3")
        self.mac.web.files = whole
        self.mac.cancel.set()
        self.fails("cancelled", "speech", cancel=self.mac.cancel)
        self.assertEqual(self.hear()[0], "gen-3")
        self.change("speech")
        self.assertEqual(self.hear()[0], "gen-4")

    def test_a_change_cut_short_after_the_download_is_not_a_change(self) -> None:
        old, new = stand_ins.speech("gen-3"), stand_ins.speech("gen-4", "qwen4_asr")
        self.listed(old)
        self.set_up("speech")
        self.listed(old, new)
        with mock.patch.object(upgrade, "_compare", side_effect=SystemExit):  # As if the computer went off.
            with self.assertRaises(SystemExit):
                self.change("speech")
        self.assertEqual(self.on_disk("asr"), ["gen-3", "gen-4"])
        self.assertEqual(choose_release(self.data).release_id, "gen-3")
        asked = len(self.mac.web.asked)
        self.change("speech")
        self.assertEqual((self.hear()[0], len(self.mac.web.asked)), ("gen-4", asked))

    def test_upgrades_never_pile_up(self) -> None:
        made = [stand_ins.speech(f"gen-{n}", "qwen3_asr") for n in range(1, 5)]
        self.listed(made[0])
        self.set_up("speech")
        for count in range(2, 5):
            self.listed(*made[:count])
            most = []

            def watch(*args, real=upgrade._compare, most=most):
                most.append(len(self.on_disk("asr")))
                return real(*args)

            with mock.patch.object(upgrade, "_compare", watch):
                self.change("speech")
            self.assertEqual(most, [2])
            self.assertEqual(self.on_disk("asr"), [f"gen-{count - 1}", f"gen-{count}"])

    def test_a_damaged_model_is_mended_as_itself_not_as_a_newer_one(self) -> None:
        old, new = stand_ins.speech("gen-3"), stand_ins.speech("gen-4", "qwen4_asr")
        self.listed(old)
        self.set_up("speech")
        self.listed(old, new)
        (self.data / "asr/gen-3/receipt.json").unlink()
        self.assertFalse(quick_release_is_ready(self.data, self.mac.requirements, choose_release(self.data)))
        self.assertEqual(self.wanted("speech").release_id, "gen-3")
        self.set_up("speech")
        self.assertEqual(self.hear()[0], "gen-3")
        # A computer with nothing yet sets up the newest straight away.
        shutil.rmtree(self.data / "asr")
        self.assertEqual(choose_release(self.data).release_id, "gen-4")

    def test_the_word_aligner_changes_the_same_way(self) -> None:
        from clipen.editing.alignment import alignment_revision
        from clipen.editing.alignment_setup import alignment_binding

        old = stand_ins.aligner("words-1")
        self.listed(old)
        self.set_up("alignment")
        self.listed(old, stand_ins.aligner("words-late", 1.0))
        self.assertIn("1.00 s", self.fails("not_as_good", "alignment"))
        self.assertEqual(alignment_revision(self.data), old[0].revision)
        new = stand_ins.aligner("words-2", 0.05)
        self.listed(old, new)
        result, _ = self.change("alignment")
        self.assertEqual(result["compared"], {"seconds_apart": {"zh": 0.05, "en": 0.05}})
        # What is timed from now on says which aligner did it.
        self.assertEqual(alignment_revision(self.data), new[0].revision)
        self.assertEqual(alignment_binding(self.data)[1].parent.name, "words-2")
        self.change("alignment", upgrade.back)
        self.assertEqual(alignment_revision(self.data), old[0].revision)

    def test_the_cutout_model_changes_the_same_way(self) -> None:
        from clipen.editing.cutout import model_in_use

        old = stand_ins.cutout("cut-1")
        self.listed(old)
        self.set_up("cutout")
        self.listed(old, stand_ins.cutout("cut-wall", 777))
        self.fails("not_as_good", "cutout")
        self.assertEqual(model_in_use(self.data), "cut-1")
        # The next one looks at a smaller picture and its files have other names; nothing here was told so.
        self.listed(old, stand_ins.cutout("cut-2", 512))
        result, _ = self.change("cutout")
        self.assertGreater(result["compared"]["same"], 0.95)
        self.assertEqual(model_in_use(self.data), "cut-2")
        self.change("cutout", upgrade.back)
        self.assertEqual(model_in_use(self.data), "cut-1")

    def test_the_app_and_the_terminal_hear_what_happened(self) -> None:
        old, new = stand_ins.speech("gen-3"), stand_ins.speech("gen-4", "qwen4_asr")
        worse = stand_ins.speech("gen-5", "qwen9_asr")
        self.listed(old)
        self.set_up("speech")
        self.listed(old, new)

        def run(*arguments, app=True):
            out = StringIO()
            with redirect_stdout(out), mock.patch("clipen.places.desktop_app", return_value=app):
                status = upgrade.main(arguments, self.data, self.mac.requirements)
            lines = out.getvalue().splitlines()
            if not app:
                return status, out.getvalue()
            told = [json.loads(line.removeprefix(upgrade.PREFIX)) for line in lines if line.startswith(upgrade.PREFIX)]
            return status, told

        status, told = run("list")
        self.assertEqual((status, told[0]["models"][0]["newer"]["name"]), (0, "gen-4"))
        status, told = run("upgrade", "speech")
        self.assertEqual((status, told[-1]["changed"]["name"]), (0, "gen-4"))
        self.assertTrue(all(one["part"] == "speech" for one in told[:-1]))
        self.listed(old, new, worse)
        self.assertIn("clipen models", upgrade.notice(self.data))
        status, told = run("upgrade", "speech")
        self.assertEqual((status, told[-1]["kept"]["kind"]), (0, "not_as_good"))
        self.assertEqual(run("list")[1][0]["models"][0]["name"], "gen-4")
        status, text = run(app=False)
        self.assertEqual(status, 0)
        self.assertIn("gen-4", text)
        self.assertIn("clipen models back speech", text)
        with mock.patch("sys.stderr", StringIO()):
            self.assertEqual(run("upgrade", "dancing", app=False)[0], 2)
            with mock.patch("clipen.running.running_instances", return_value=[{"pid": 1}]):
                self.assertEqual(run("back", "speech", app=False)[0], 1)
        self.assertEqual(choose_release(self.data).release_id, "gen-4")


class WindowsTests(unittest.TestCase):
    def test_a_new_recognizer_there_must_also_time_words(self) -> None:
        """On Windows words are timed in the recognizer's own runtime, so a newer one is tried on that too."""
        now, new = newest("speech", "windows-gpu"), replace(newest("speech", "windows-gpu"), release_id="next")
        manager = mock.Mock(runtime_binding=lambda: ("factory", {}))
        aligner = newest("alignment", "windows")
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(upgrade, "_speech_manager", return_value=manager),
            mock.patch.object(upgrade, "in_use", return_value=aligner),
            mock.patch.object(compare, "speech", return_value={}),
            mock.patch("clipen.editing.alignment_setup.alignment_binding", return_value=("old", Path("m"), "cuda")),
            mock.patch.object(compare, "alignment", side_effect=compare.NotAsGood("no words")) as timed,
        ):
            with self.assertRaises(compare.NotAsGood):
                upgrade._compare(Path(folder), Path(folder), new, now, mock.Mock())
        self.assertEqual(timed.call_count, 1)

    def test_the_card_and_the_processor_keep_their_own_choice(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            card, processor = newest("speech", "windows-gpu"), newest("speech", "windows-cpu")
            later = replace(card, release_id="card-next")
            with using(card, later, processor):
                (data / "asr" / card.release_id).mkdir(parents=True)
                choice.hold(data, card)
                choice.switch(data, card, later)
                (data / "asr" / later.release_id).mkdir()
                self.assertEqual(choice.active(data, "speech", "windows-gpu"), later)
                self.assertEqual(choice.active(data, "speech", "windows-cpu"), processor)
                choice.refuse(data, processor, replace(processor, release_id="x"), "why")
                self.assertEqual(choice.active(data, "speech", "windows-gpu"), later)


class StandardLibraryTests(unittest.TestCase):
    def test_choosing_a_model_needs_no_package(self) -> None:
        """Bootstrap and the app's file check read the list before Clipen's packages are known to be whole."""
        code = "import clipen.asr_release, clipen.cutout_release, clipen.local_models.choice, sys; print('numpy' in sys.modules)"
        ran = subprocess.run(
            [sys.executable, "-I", "-S", "-c", f"import sys; sys.path.insert(0, {str(REPO / 'src')!r}); {code}"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ran.stdout.strip(), "False", ran.stderr)


if __name__ == "__main__":
    unittest.main()
