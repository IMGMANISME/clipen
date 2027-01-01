import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import patch

from clipen.analysis import qwen_worker


class QwenWorkerTests(unittest.TestCase):
    def test_audio_quality_only_requests_enhancement_for_quiet_or_noisy_capture(self) -> None:
        clean = qwen_worker._quality_from_rms([0.001] * 80 + [0.05] * 20, peak=0.4, clipping_ratio=0)
        quiet = qwen_worker._quality_from_rms([0.001] * 80 + [0.012] * 20, peak=0.08, clipping_ratio=0)
        noisy = qwen_worker._quality_from_rms([0.01] * 80 + [0.025] * 20, peak=0.2, clipping_ratio=0)

        self.assertFalse(clean["needs_enhancement"])
        self.assertTrue(quiet["needs_enhancement"])
        self.assertTrue(noisy["needs_enhancement"])

    def test_adaptive_retry_is_bounded_by_duration(self) -> None:
        self.assertEqual(qwen_worker._retry_budget(12 * 16_000), 1)
        self.assertEqual(qwen_worker._retry_budget(60 * 16_000), 1)
        self.assertEqual(qwen_worker._retry_budget(5 * 60 * 16_000), 4)

    def test_capture_quality_controls_retry_even_when_model_is_confident(self) -> None:
        weak_capture = {"needs_enhancement": True}
        clean_capture = {"needs_enhancement": False}

        self.assertTrue(qwen_worker._should_retry({"text": "清楚口語", "accepted": True, "score": 0.9}, weak_capture))
        self.assertTrue(
            qwen_worker._should_retry({"text": "不確定口語", "accepted": True, "score": 0.72}, weak_capture)
        )
        self.assertTrue(qwen_worker._should_retry({"text": "", "accepted": False, "score": 0.2}, weak_capture))
        self.assertFalse(qwen_worker._should_retry({"text": "清楚口語", "accepted": True, "score": 0.9}, clean_capture))

    def test_enhancement_disagreement_remains_reviewable(self) -> None:
        original = {"text": "我們去玩尼莫", "accepted": True, "score": 0.72}
        enhanced = {"text": "我們去吃檸檬", "accepted": True, "score": 0.9, "weak": []}

        selected = qwen_worker._choose_candidate(original, enhanced)

        self.assertEqual(selected, ("我們去玩尼莫", 0.64))

    def test_enhancement_only_recovery_remains_reviewable(self) -> None:
        original = {"text": "", "accepted": False, "score": 0.1}
        enhanced = {"text": "點一個酪梨吐司", "accepted": True, "score": 0.91}

        selected = qwen_worker._choose_candidate(original, enhanced)

        self.assertEqual(selected, ("點一個酪梨吐司", 0.64))

    def test_matching_original_and_enhanced_candidates_keep_best_confidence(self) -> None:
        original = {"text": "黑咖啡跟拿鐵", "accepted": True, "score": 0.71}
        enhanced = {"text": "黑咖啡，跟拿鐵。", "accepted": True, "score": 0.86}

        selected = qwen_worker._choose_candidate(original, enhanced)

        self.assertEqual(selected, ("黑咖啡，跟拿鐵。", 0.86))

    def test_weak_capture_without_stable_second_reading_requires_review(self) -> None:
        weak = {"needs_enhancement": True}
        clean = {"needs_enhancement": False}
        original = {"text": "我們去玩泥模", "accepted": True, "score": 0.94}
        matching = {"text": "我們去玩泥模。", "accepted": True, "score": 0.91}
        different = {"text": "我們去玩泥莫", "accepted": True, "score": 0.93}

        self.assertTrue(qwen_worker._selection_needs_review(original, None, weak))
        self.assertTrue(qwen_worker._selection_needs_review(original, different, weak))
        self.assertFalse(qwen_worker._selection_needs_review(original, matching, weak))
        self.assertFalse(qwen_worker._selection_needs_review(original, None, clean))

    def test_only_the_disagreeing_window_is_marked_for_review(self) -> None:
        class Samples(list):
            shape = (20 * 16_000,)

        # The first window is clean; the weak second window's enhanced reading disagrees.
        readings = iter(
            [
                {"text": "今天去淺草", "accepted": True, "score": 0.93, "weak": []},
                {"text": "我們去玩尼莫", "accepted": True, "score": 0.9, "weak": []},
                {"text": "我們去吃檸檬", "accepted": True, "score": 0.9, "weak": []},
            ]
        )
        clean = {"needs_enhancement": False, "active_ratio": 0.5}
        weak = {"needs_enhancement": True, "active_ratio": 0.5}
        with (
            patch.object(qwen_worker, "_read_audio", return_value=Samples()),
            patch.object(qwen_worker, "_window_ranges", return_value=[(0, 160_000), (160_000, 320_000)]),
            patch.object(qwen_worker, "_has_audible_activity", return_value=True),
            patch.object(qwen_worker, "_audio_quality", side_effect=[clean, weak]),
            patch.object(qwen_worker, "_candidate", side_effect=lambda *_: next(readings)),
            patch.object(qwen_worker, "_enhance_for_speech", return_value=Samples()),
        ):
            result = qwen_worker._result(None, str, Path("/unused.wav"))

        scores = [segment["words"][0]["probability"] for segment in result["segments"]]
        self.assertEqual(scores, ["0.93", "0.64"])

    def test_labelled_pocket3_foreground_speech_is_retained(self) -> None:
        # 0018: 點一個酪梨吐司、水波蛋吐司，黑咖啡跟拿鐵。
        accepted_0018 = qwen_worker._accept_candidate(
            "点一个洛丽吐司、水波蛋吐司，黑咖啡跟拿铁。",
            [0.9] * 17 + [0.4, 0.45],
            ended=True,
        )
        # 0047: 我們現在要去玩尼莫，陳均葦說要吃尼莫，這個不是嗎？
        accepted_0047 = qwen_worker._accept_candidate(
            "我们现在要去玩泥模，很多人说要吃泥模，这个不是吗？",
            [0.96] * 16 + [0.3],
            ended=True,
        )

        self.assertTrue(accepted_0018[0])
        self.assertTrue(accepted_0047[0])

    def test_low_confidence_background_candidate_is_rejected(self) -> None:
        # A short grammatical phrase is still rejected when its token evidence
        # is weak. High-confidence background speech is handled as reviewable.
        accepted, score = qwen_worker._accept_candidate(
            "我就是说，这个。",
            [0.05, 0.08, 0.12, 0.2, 0.32, 0.44],
            ended=True,
        )

        self.assertFalse(accepted)
        self.assertLess(score, 0.68)

    def test_fluent_low_confidence_hallucination_is_rejected(self) -> None:
        accepted, score = qwen_worker._accept_candidate(
            "在日式烤肉餐廳裡，海陸山川的菜餚。",
            [0.8] * 8 + [0.4] * 4 + [0.2] * 3,
            ended=True,
        )

        self.assertFalse(accepted)
        self.assertLess(score, 0.68)

    def test_sensible_line_just_below_the_gate_is_kept_for_review(self) -> None:
        # Real travel-footage readings at 0.60-0.67 were mostly short sensible lines.
        kept = {"text": "那太可惜了。", "accepted": False, "score": 0.6, "plausible": True}
        self.assertTrue(qwen_worker._plausible("那太可惜了。", 0.6, ended=True))
        self.assertEqual(qwen_worker._choose_candidate(kept, None), ("那太可惜了。", 0.6))
        self.assertEqual(qwen_worker._choose_candidate({**kept, "score": 0.67}, None), ("那太可惜了。", 0.64))
        # Fillers, loops, unfinished output and the band where fluent made-up sentences sit stay dropped.
        self.assertFalse(qwen_worker._plausible("嗯。", 0.66, ended=True))
        self.assertFalse(qwen_worker._plausible("再來一次！" * 6, 0.66, ended=True))
        self.assertFalse(qwen_worker._plausible("那太可惜了。", 0.66, ended=False))
        self.assertFalse(qwen_worker._plausible("在日式烤肉餐廳裡，海陸山川的菜餚。", 0.573, ended=True))

    def test_unfinished_or_repetitive_generation_is_rejected(self) -> None:
        self.assertFalse(qwen_worker._accept_candidate("準備" * 20, [0.99] * 40, ended=True)[0])
        self.assertFalse(qwen_worker._accept_candidate("今天要去東京", [0.99] * 6, ended=False)[0])

    def test_internal_windows_are_bounded_and_prefer_quiet_cut(self) -> None:
        frame_size = 320
        energies = [0.01] * (30 * 16_000 // frame_size)
        energies[10 * 16_000 // frame_size] = 0

        ranges = qwen_worker._window_ranges_from_energy(30 * 16_000, energies, frame_size)

        self.assertEqual(ranges[0][1], 10 * 16_000)
        self.assertEqual(ranges[-1][1], 30 * 16_000)
        self.assertTrue(all(end - start <= 12 * 16_000 for start, end in ranges))

    def test_audible_activity_filter_only_skips_silence_and_low_noise(self) -> None:
        self.assertFalse(qwen_worker._audible_from_rms([0.0] * 50, 16_000))
        self.assertFalse(qwen_worker._audible_from_rms([0.001] * 50, 16_000))
        self.assertTrue(qwen_worker._audible_from_rms([0.02] * 10 + [0.0] * 40, 16_000))

    def test_the_language_is_told_from_what_the_model_says_it_hears(self) -> None:
        from clipen.analysis import model_config

        pieces = ["language", " Japanese", "<asr_text>", "いただきます"]
        decode = lambda tokens: "".join(pieces[t] for t in tokens)
        self.assertEqual(model_config.told_apart(decode, [0, 1, 2, 3], [1.0, 0.5, 1.0, 0.9]), ("ja", 0.5, 3))
        pieces[1] = " None"
        self.assertEqual(model_config.told_apart(decode, [0, 1, 2], [1.0] * 3), ("", 1.0, 3))
        pieces[1] = " Korean"
        self.assertEqual(model_config.told_apart(decode, [0, 1, 2, 3], [1.0] * 4)[0], model_config.OTHER)
        # A text that never says a language is kept whole, in a language nobody knows.
        self.assertEqual(model_config.told_apart(decode, [3], [1.0]), (model_config.OTHER, 0.0, 0))
        self.assertEqual([model_config.language_code(n) for n in ("Cantonese", "English,Chinese")], ["zh", "en"])

    def test_a_stretch_whose_language_is_a_guess_or_unknown_waits_for_review(self) -> None:
        def heard(language, sure, text="いただきますと言った"):
            with mock.patch.object(
                qwen_worker, "_transcribe", lambda *_: (text, [0.97] * 8, True, language, sure, [])
            ), mock.patch.object(qwen_worker, "_language", "auto"):
                return qwen_worker._candidate(None, lambda text: "〔" + text + "〕", None)

        certain = heard("ja", 0.99)
        # Only Chinese is rewritten in Traditional characters.
        self.assertEqual((certain["text"], certain["language"]), ("いただきますと言った", "ja"))
        self.assertGreater(certain["score"], 0.9)
        self.assertEqual(heard("zh", 0.99, "我们开动了")["text"], "〔我们开动了〕")
        for doubted in (heard("ja", 0.6), heard("und", 0.99)):
            self.assertTrue(doubted["accepted"])
            self.assertLess(doubted["score"], 0.65)
        # "language None" is the model saying that nobody speaks.
        self.assertFalse(heard("", 1.0)["accepted"])

    def test_the_model_says_what_it_is_and_what_it_can_do(self) -> None:
        import json

        from clipen.analysis import model_config

        def model(config, sound=None) -> Path:
            root = Path(tempfile.mkdtemp(dir=self.folder))
            (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
            if sound is not None:
                (root / "preprocessor_config.json").write_text(json.dumps(sound), encoding="utf-8")
            return root

        with tempfile.TemporaryDirectory() as self.folder:
            both = ["Chinese", "English", "Klingon"]
            for kind in ("qwen3_asr", "qwen4_asr"):
                read = model_config.read(model({"model_type": kind, "support_languages": both}), ("zh", "en"))
                self.assertEqual(read.model_type, kind)
            # A list written another way says nothing either way; one without Chinese says no.
            model_config.read(model({"model_type": "qwen3_asr", "support_languages": ["cmn"]}), ("zh", "en"))
            for config, sound in (
                ({"model_type": "qwen4_asr", "support_languages": ["English"]}, None),
                ({"model_type": "qwen4_asr"}, {"sampling_rate": 24_000}),
                ({}, None),
                ([], None),
                ({"model_type": "../elsewhere"}, None),
            ):
                with self.assertRaises(model_config.Unsupported):
                    model_config.read(model(config, sound), ("zh", "en"))

    def test_serving_bounds_mlx_cache_and_releases_it_after_each_request(self) -> None:
        calls: list[object] = []
        core = types.ModuleType("mlx.core")
        core.set_cache_limit = lambda limit: calls.append(("limit", limit))
        core.clear_cache = lambda: calls.append("clear")
        mlx = types.ModuleType("mlx")
        mlx.core = core
        opencc = types.ModuleType("opencc")
        opencc.OpenCC = lambda _config: types.SimpleNamespace(convert=str)
        requests = io.BytesIO(b'{"bad": 1}\n{"bad": 2}\n')
        stdin = types.SimpleNamespace(buffer=requests)

        def load(_model):
            calls.append("load")
            return object()

        with (
            patch.dict(sys.modules, {"mlx": mlx, "mlx.core": core, "opencc": opencc}),
            patch.object(qwen_worker, "_load_runtime", load),
            patch.object(qwen_worker, "_response", lambda _value: None),
            patch.object(sys, "stdin", stdin),
        ):
            self.assertEqual(qwen_worker._serve(Path("/model")), 0)

        self.assertEqual(calls, [("limit", qwen_worker._CACHE_LIMIT_BYTES), "load", "clear", "clear"])
        self.assertLessEqual(qwen_worker._CACHE_LIMIT_BYTES, 1024 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
