import hashlib
import json
import os
import stat
import tempfile
import threading
import unittest
import wave
from pathlib import Path

from clipen.analysis import (
    LocalModelSnapshot,
    PreparedAudio,
    TranscriptionError,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
    hash_model_directory,
)
from clipen.analysis.transcription import _PersistentASRWorkerAdapter


def _adapter(runtime, snapshot, *, timeout_seconds=2):
    return _PersistentASRWorkerAdapter(
        runtime,
        snapshot,
        timeout_seconds=timeout_seconds,
        worker=Path(__file__).resolve(),
        readiness_key="mlx_whisper",
    )


class TranscriptionAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.model = self.root / "model"
        self.model.mkdir()
        (self.model / "config.json").write_text("{}", encoding="utf-8")
        (self.model / "weights.npz").write_bytes(b"weights")
        self.snapshot = LocalModelSnapshot(
            "mlx-whisper-small",
            "test-revision",
            self.model,
            hash_model_directory(self.model),
        )
        self.audio_path = self.root / "audio.wav"
        with wave.open(str(self.audio_path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(b"\x00\x00" * 160_000)
        self.audio = PreparedAudio(self.audio_path, 16000, 1, 2, 160_000)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def fake_runtime(self, payload: object, *, sleep: bool = False) -> Path:
        executable = self.root / f"runtime-{int(sleep)}"
        encoded = json.dumps(payload, ensure_ascii=False)
        executable.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys, time\n"
            "if '--probe' in sys.argv:\n"
            "    print(json.dumps({'mlx_whisper': 'test-1.0'}))\n"
            "    raise SystemExit(0)\n" + f"payload = {encoded!r}\n"
            "if '--serve' in sys.argv:\n"
            "    print(json.dumps({'type': 'ready', 'mlx_whisper': 'test-1.0'}), flush=True)\n"
            "    for line in sys.stdin:\n"
            "        request = json.loads(line)\n"
            + ("        time.sleep(10)\n" if sleep else "")
            + "        with open(request['output'], 'w', encoding='utf-8') as target:\n"
            "            target.write(payload)\n"
            "        print(json.dumps({'type': 'result', 'ok': True}), flush=True)\n"
            "    raise SystemExit(0)\n"
            "output = sys.argv[sys.argv.index('--output') + 1]\n"
            "with open(output, 'w', encoding='utf-8') as target:\n"
            "    target.write(payload)\n",
            encoding="utf-8",
        )
        executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
        return executable

    def valid_payload(self) -> dict[str, object]:
        return {
            "language": "zh",
            "text": " 手沖咖啡",
            "segments": [
                {
                    "start": 0.1,
                    "end": 1.5,
                    "text": " 手沖咖啡",
                    "no_speech_probability": 0.02,
                    "words": [
                        {
                            "start": 0.1,
                            "end": 0.5,
                            "text": " 手沖",
                            "probability": 0.9,
                        },
                        {
                            "start": 0.5,
                            "end": 1.5,
                            "text": "咖啡",
                            "probability": 0.8,
                        },
                    ],
                }
            ],
        }

    def test_probe_and_transcribe_validate_timestamped_output(self) -> None:
        adapter = _adapter(
            self.fake_runtime(self.valid_payload()),
            self.snapshot,
            timeout_seconds=2,
        )
        output = self.root / "result.json"
        output.touch(mode=0o600)

        self.assertEqual(adapter.probe(), "test-1.0")
        result = adapter.transcribe(self.audio, output)

        self.assertEqual(result.language, "zh")
        self.assertEqual(result.segments[0].start_sample, 1600)
        self.assertEqual(result.segments[0].end_sample, 24000)
        self.assertEqual(result.segments[0].words[1].text, "咖啡")
        self.assertFalse(result.no_speech_detected)
        adapter.close()

    def test_reuses_one_worker_for_multiple_transcriptions(self) -> None:
        runtime = self.fake_runtime(self.valid_payload())
        adapter = _adapter(runtime, self.snapshot, timeout_seconds=2)
        first = self.root / "first.json"
        second = self.root / "second.json"
        first.touch(mode=0o600)
        second.touch(mode=0o600)

        adapter.transcribe(self.audio, first)
        process = adapter._process
        adapter.transcribe(self.audio, second)

        self.assertIs(adapter._process, process)
        self.assertIsNotNone(process)
        self.assertIsNone(process.poll())
        adapter.close()
        self.assertIsNotNone(process.poll())

    def test_runtime_entry_keeps_its_virtual_environment_path(self) -> None:
        target = self.fake_runtime(self.valid_payload())
        linked = self.root / "venv-python"
        linked.symlink_to(target)
        adapter = _adapter(linked, self.snapshot, timeout_seconds=2)

        self.assertEqual(adapter.python_executable, linked.absolute())
        self.assertEqual(adapter.probe(), "test-1.0")

    def test_empty_transcription_is_distinct_no_speech_result(self) -> None:
        adapter = _adapter(
            self.fake_runtime({"language": "zh", "text": "", "segments": []}),
            self.snapshot,
            timeout_seconds=2,
        )
        output = self.root / "result.json"
        output.touch(mode=0o600)
        self.assertTrue(adapter.transcribe(self.audio, output).no_speech_detected)

    def test_one_unsure_line_marks_result_without_hiding_behind_the_average(self) -> None:
        def result(*scores: str) -> TranscriptionResult:
            segments = tuple(
                TranscriptSegment(
                    index * 16_000,
                    (index + 1) * 16_000,
                    f"第{index}句",
                    None,
                    (TranscriptWord(index * 16_000, (index + 1) * 16_000, f"第{index}句", score),),
                )
                for index, score in enumerate(scores)
            )
            return TranscriptionResult("zh", "\n".join(s.text for s in segments), segments)

        self.assertTrue(result("0.95", "0.95", "0.95", "0.64").needs_review)
        self.assertFalse(result("0.95", "0.7").needs_review)

    def test_zero_duration_word_is_dropped_without_losing_valid_segment(self) -> None:
        payload = self.valid_payload()
        payload["segments"][0]["words"].insert(
            0,
            {
                "start": 0.1,
                "end": 0.1,
                "text": "字幕",
                "probability": 0.01,
            },
        )
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        result = adapter.transcribe(self.audio, output)

        self.assertEqual(result.text, "手沖咖啡")
        self.assertEqual([word.text for word in result.segments[0].words], [" 手沖", "咖啡"])

    def test_high_no_speech_hallucination_becomes_no_speech(self) -> None:
        payload = self.valid_payload()
        payload["text"] = "字幕 by 索蘭婭"
        payload["segments"][0]["text"] = "字幕 by 索蘭婭"
        payload["segments"][0]["no_speech_probability"] = 0.78
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        self.assertTrue(adapter.transcribe(self.audio, output).no_speech_detected)

    def test_low_confidence_repetition_becomes_no_speech(self) -> None:
        payload = self.valid_payload()
        payload["text"] = "!!!!!!!!!!!!!!!!!!!!!!!!"
        payload["segments"][0]["text"] = "!!!!!!!!!!!!!!!!!!!!!!!!"
        for word in payload["segments"][0]["words"]:
            word["probability"] = 0.001
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        self.assertTrue(adapter.transcribe(self.audio, output).no_speech_detected)

    def test_cross_segment_repetition_loop_is_capped(self) -> None:
        payload = self.valid_payload()
        template = payload["segments"][0]
        payload["segments"] = []
        for index in range(5):
            segment = json.loads(json.dumps(template))
            segment["start"] = index + 0.1
            segment["end"] = index + 0.9
            for word in segment["words"]:
                word["start"] = index + 0.1
                word["end"] = index + 0.9
            payload["segments"].append(segment)
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        result = adapter.transcribe(self.audio, output)

        self.assertEqual(len(result.segments), 2)
        self.assertEqual(result.text, "手沖咖啡\n手沖咖啡")

    def test_punctuation_only_segment_is_discarded(self) -> None:
        payload = self.valid_payload()
        payload["segments"][0]["text"] = "--- !!!"
        payload["segments"][0]["words"] = []
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        self.assertTrue(adapter.transcribe(self.audio, output).no_speech_detected)

    def test_small_segment_end_overshoot_is_clamped_to_audio(self) -> None:
        payload = self.valid_payload()
        payload["segments"][0]["end"] = 10.02
        payload["segments"][0]["words"][-1]["end"] = 10.02
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)

        result = adapter.transcribe(self.audio, output)

        self.assertEqual(result.segments[0].end_sample, self.audio.frame_count)

    def test_rejects_timestamp_outside_audio_and_removes_result(self) -> None:
        payload = self.valid_payload()
        payload["segments"][0]["end"] = 20
        adapter = _adapter(self.fake_runtime(payload), self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)
        with self.assertRaises(TranscriptionError) as context:
            adapter.transcribe(self.audio, output)
        self.assertEqual(context.exception.code, "asr_result_invalid")
        self.assertFalse(output.exists())

    def test_model_change_is_detected_before_runtime_executes(self) -> None:
        runtime = self.fake_runtime(self.valid_payload())
        (self.model / "weights.npz").write_bytes(b"changed")
        adapter = _adapter(runtime, self.snapshot, timeout_seconds=2)
        output = self.root / "result.json"
        output.touch(mode=0o600)
        with self.assertRaises(TranscriptionError) as context:
            adapter.transcribe(self.audio, output)
        self.assertEqual(context.exception.code, "asr_model_changed")

    def test_model_change_after_probe_invalidates_cached_verification(self) -> None:
        adapter = _adapter(self.fake_runtime(self.valid_payload()), self.snapshot, timeout_seconds=2)
        self.assertEqual(adapter.probe(), "test-1.0")
        (self.model / "weights.npz").write_bytes(b"changed after probe")
        output = self.root / "result.json"
        output.touch(mode=0o600)

        with self.assertRaises(TranscriptionError) as context:
            adapter.transcribe(self.audio, output)

        self.assertEqual(context.exception.code, "asr_model_changed")

    def test_cancellation_terminates_worker_and_removes_result(self) -> None:
        cancel = threading.Event()
        cancel.set()
        adapter = _adapter(
            self.fake_runtime(self.valid_payload(), sleep=True),
            self.snapshot,
            timeout_seconds=20,
        )
        output = self.root / "result.json"
        output.touch(mode=0o600)
        with self.assertRaises(TranscriptionError) as context:
            adapter.transcribe(self.audio, output, cancel=cancel)
        self.assertEqual(context.exception.code, "cancelled")
        self.assertFalse(output.exists())

    def test_a_model_shared_with_the_desktop_app_is_as_good(self) -> None:
        """On Windows a model file can have a second name in the app's folder; every check of a model takes it for what it is."""
        from clipen import asr_release
        from clipen.analysis import qwen_worker
        from clipen.analysis.setup import ASRSetupManager
        from clipen.analysis.transcription import _model_directory_signature, _verify_expected_model_files

        elsewhere = self.root / "app"
        elsewhere.mkdir()
        for path in list(self.model.iterdir()):
            os.link(path, elsewhere / path.name)
        self.assertEqual(hash_model_directory(self.model), self.snapshot.manifest_sha256)
        _model_directory_signature(self.model)
        _verify_expected_model_files(self.model, tuple((path.name, path.stat().st_size) for path in self.model.iterdir()))
        qwen_worker._model_files(self.model)
        weights = self.model / "weights.npz"
        self.assertTrue(ASRSetupManager._have(weights, 7, hashlib.sha256(b"weights").hexdigest()))
        self.assertTrue(asr_release.MODEL_FILES_MAY_HAVE_TWO_NAMES)

    def test_model_manifest_rejects_symlinked_files(self) -> None:
        target = self.root / "outside"
        target.write_bytes(b"outside")
        (self.model / "unsafe").symlink_to(target)
        with self.assertRaises(TranscriptionError) as context:
            hash_model_directory(self.model)
        self.assertEqual(context.exception.code, "asr_model_unsafe")


if __name__ == "__main__":
    unittest.main()
