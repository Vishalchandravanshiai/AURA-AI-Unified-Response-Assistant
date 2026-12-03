import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from aura.speech import NativeWindowsSpeaker, ResponseDelivery, SpeechError, SpeechQueue, SpeechRecognizer, SpeechSpeaker


class SpeechRecognizerTests(unittest.TestCase):
    def test_transcribe_empty_audio_returns_empty_string(self):
        recognizer = SpeechRecognizer(whisper_model=Mock())
        result = recognizer.transcribe(np.array([]))
        self.assertEqual(result, "")

    def test_transcribe_concatenates_segments(self):
        mock_model = Mock()
        mock_model.transcribe.return_value = (
            [
                SimpleNamespace(text="Hello "),
                SimpleNamespace(text="AURA"),
            ],
            None,
        )
        recognizer = SpeechRecognizer(whisper_model=mock_model)
        dummy_audio = np.zeros(16000, dtype=np.float32)
        result = recognizer.transcribe(dummy_audio)
        self.assertEqual(result, "Hello AURA")

    def test_normalize_microphone_audio_lifts_quiet_speech(self):
        quiet = np.array([0.001, -0.004, 0.007], dtype=np.float32)
        normalized = SpeechRecognizer._normalize_microphone_audio(quiet)
        self.assertAlmostEqual(float(np.max(np.abs(normalized))), 0.85, places=5)

    def test_normalize_microphone_audio_keeps_normal_recording(self):
        ordinary = np.array([0.2, -0.5, 0.7], dtype=np.float32)
        normalized = SpeechRecognizer._normalize_microphone_audio(ordinary)
        np.testing.assert_array_equal(normalized, ordinary)

    def test_transcribe_retries_on_cpu_after_cuda_runtime_failure(self):
        gpu_model = Mock()
        gpu_model.transcribe.side_effect = RuntimeError("Library cublas64_12.dll is not found")
        cpu_model = Mock()
        cpu_model.transcribe.return_value = ([SimpleNamespace(text="Offline fallback")], None)
        recognizer = SpeechRecognizer(device="cuda", compute_type="float16", whisper_model=gpu_model)
        with patch("faster_whisper.WhisperModel", return_value=cpu_model) as model_factory:
            result = recognizer.transcribe(np.zeros(16000, dtype=np.float32))
        self.assertEqual(result, "Offline fallback")
        self.assertEqual(recognizer.device, "cpu")
        model_factory.assert_called_once_with("base", device="cpu", compute_type="int8")

    def test_listen_and_transcribe_chains_recording_and_transcription(self):
        recognizer = SpeechRecognizer(whisper_model=Mock())
        dummy_audio = np.zeros(16000, dtype=np.float32)
        with patch.object(recognizer, "record_audio", return_value=dummy_audio) as mock_record:
            with patch.object(recognizer, "transcribe", return_value="open youtube") as mock_transcribe:
                result = recognizer.listen_and_transcribe(duration=3.0)
                mock_record.assert_called_once_with(duration=3.0)
                mock_transcribe.assert_called_once_with(dummy_audio)
                self.assertEqual(result, "open youtube")

    def test_speech_queue_returns_without_waiting_for_playback(self):
        import threading
        import time

        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        class SlowSpeaker:
            def speak(self, text):
                started.set()
                release.wait(timeout=2.0)
                finished.set()

        speech_queue = SpeechQueue(speaker_factory=SlowSpeaker)
        try:
            start = time.perf_counter()
            self.assertTrue(speech_queue.submit("AURA progress"))
            elapsed = time.perf_counter() - start
            self.assertLess(elapsed, 0.1)
            self.assertTrue(started.wait(timeout=1.0))
            self.assertFalse(finished.is_set())
        finally:
            release.set()
            self.assertTrue(finished.wait(timeout=1.0))
            speech_queue.close()

    def test_speech_queue_reports_worker_failures_and_keeps_running(self):
        import threading

        error_received = threading.Event()
        errors = []

        class BrokenSpeaker:
            def speak(self, _text):
                raise SpeechError("audio device unavailable")

        def on_error(error):
            errors.append(str(error))
            error_received.set()

        speech_queue = SpeechQueue(speaker_factory=BrokenSpeaker, on_error=on_error)
        try:
            self.assertTrue(speech_queue.submit("AURA test"))
            self.assertTrue(error_received.wait(timeout=1.0))
            self.assertIn("audio device unavailable", errors[0])
            error_received.clear()
            self.assertTrue(speech_queue.submit("AURA remains alive"))
            self.assertTrue(error_received.wait(timeout=1.0))
        finally:
            speech_queue.close()

    def test_speech_queue_processes_consecutive_replies_once_and_tracks_completion(self):
        spoken = []

        class RecordingSpeaker:
            def speak(self, text):
                spoken.append(text)

        speech_queue = SpeechQueue(speaker_factory=RecordingSpeaker)
        try:
            messages = ["first final response", "second final response", "blocked task response"]
            self.assertTrue(all(speech_queue.submit(message) for message in messages))
            self.assertTrue(speech_queue.wait_until_idle(timeout=2.0))
            self.assertTrue(speech_queue.is_idle)
            self.assertEqual(spoken, messages)
        finally:
            speech_queue.close()

    def test_speech_queue_clear_discards_only_pending_messages(self):
        import threading

        started = threading.Event()
        release = threading.Event()
        spoken = []

        class GatedSpeaker:
            def speak(self, text):
                spoken.append(text)
                if text == "currently speaking":
                    started.set()
                    release.wait(timeout=1.0)

        speech_queue = SpeechQueue(speaker_factory=GatedSpeaker)
        try:
            speech_queue.submit("currently speaking")
            self.assertTrue(started.wait(timeout=1.0))
            speech_queue.submit("discard this")
            speech_queue.clear()
            release.set()
            self.assertTrue(speech_queue.wait_until_idle(timeout=1.0))
            self.assertEqual(spoken, ["currently speaking"])
        finally:
            release.set()
            speech_queue.close()

    def test_response_delivery_displays_then_queues_the_same_message(self):
        shown = []

        class Queue:
            def __init__(self):
                self.submitted = []

            def submit(self, text):
                self.submitted.append(text)
                return True

        queue = Queue()
        self.assertTrue(ResponseDelivery(queue).deliver("  Ready, sir.  ", shown.append))
        self.assertEqual(shown, ["Ready, sir."])
        self.assertEqual(queue.submitted, ["Ready, sir."])

    def test_windows_speaker_prefers_a_male_jarvis_voice(self):
        class Voice:
            def __init__(self, name, voice_id):
                self.name = name
                self.id = voice_id

        class Engine:
            def __init__(self):
                self.properties = {"voices": [Voice("Microsoft Zira", "zira"), Voice("Microsoft David", "david")]}

            def getProperty(self, name):
                return self.properties[name]

            def setProperty(self, name, value):
                self.properties[name] = value

            def say(self, _text):
                pass

            def runAndWait(self):
                pass

            def stop(self):
                pass

        engine = Engine()
        with patch.dict("os.environ", {"AURA_TTS_VOICE": "auto", "AURA_TTS_RATE": "165", "AURA_TTS_VOLUME": "1.0"}, clear=False):
            SpeechSpeaker(engine).speak("Status report.")
        self.assertEqual(engine.properties["voice"], "david")
        self.assertEqual(engine.properties["rate"], 165)

    def test_native_windows_speaker_uses_hidden_powershell_process(self):
        with patch("aura.speech.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stderr="")
            NativeWindowsSpeaker().speak("Ready, sir.")
        command = run.call_args.args[0]
        self.assertEqual(command[1], "-NoProfile")
        self.assertIn("-Command", command)


if __name__ == "__main__":
    unittest.main()
