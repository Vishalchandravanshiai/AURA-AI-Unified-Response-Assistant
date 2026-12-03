import io
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import redirect_stdout

from aura import app
from aura.config import Settings
from aura.providers import ProviderError


class CapturingSpeechQueue:
    instances = []

    def __init__(self, on_error=None):
        self.on_error = on_error
        self.messages = []
        self.instances.append(self)

    def submit(self, text):
        self.messages.append(text)
        return True

    def wait_until_idle(self, timeout=None):
        return True

    def close(self, wait=True):
        return None


class AppVoiceDeliveryTests(unittest.TestCase):
    def setUp(self):
        CapturingSpeechQueue.instances.clear()

    @patch("aura.app.SpeechQueue", CapturingSpeechQueue)
    @patch("aura.app.SpeechRecognizer")
    @patch("aura.app.Agent")
    @patch("aura.app.create_provider", return_value=SimpleNamespace(name="Ollama (local)"))
    @patch("aura.app.Settings.load", return_value=Settings(provider="ollama"))
    def test_voice_mode_displays_and_queues_ack_progress_and_final_answer(
        self, _settings, _provider, agent_factory, recognizer_factory
    ):
        recognizer = recognizer_factory.return_value
        recognizer.listen_and_transcribe.side_effect = ["Open YouTube", EOFError]
        agent = agent_factory.return_value

        def reply(_history, on_step):
            on_step("open_url", {"url": "https://www.youtube.com"})
            return "AURA opened the browser; page load is unverified."

        agent.reply.side_effect = reply
        output = io.StringIO()
        with patch.object(sys, "argv", ["aura.app", "--voice"]), redirect_stdout(output):
            self.assertEqual(app.main(), 0)

        self.assertIn("You (voice): Open YouTube", output.getvalue())
        self.assertIn("AURA: AURA opened the browser; page load is unverified.", output.getvalue())
        self.assertEqual(len(CapturingSpeechQueue.instances), 1)
        messages = CapturingSpeechQueue.instances[0].messages
        self.assertIn("Got it. I'm working on that.", messages)
        self.assertIn("Opening the website.", messages)
        self.assertEqual(messages[-1], "AURA opened the browser; page load is unverified.")

    @patch("aura.app.SpeechQueue", CapturingSpeechQueue)
    @patch("aura.app.SpeechRecognizer")
    @patch("aura.app.Agent")
    @patch("aura.app.create_provider", return_value=SimpleNamespace(name="Ollama (local)"))
    @patch("aura.app.Settings.load", return_value=Settings(provider="ollama"))
    def test_voice_mode_queues_a_safe_error_message(self, _settings, _provider, agent_factory, recognizer_factory):
        recognizer = recognizer_factory.return_value
        recognizer.listen_and_transcribe.side_effect = ["Do something", EOFError]
        agent_factory.return_value.reply.side_effect = ProviderError("internal provider detail")
        output = io.StringIO()
        with patch.object(sys, "argv", ["aura.app", "--voice"]), redirect_stdout(output):
            self.assertEqual(app.main(), 0)
        messages = CapturingSpeechQueue.instances[0].messages
        self.assertIn("The AI request failed. See the terminal for details.", messages)
        self.assertNotIn("internal provider detail", " ".join(messages))

    @patch("aura.app.SpeechQueue", CapturingSpeechQueue)
    @patch("aura.app.Agent")
    @patch("aura.app.create_provider", return_value=SimpleNamespace(name="Ollama (local)"))
    @patch("aura.app.Settings.load", return_value=Settings(provider="ollama"))
    def test_text_mode_also_queues_every_final_response_for_speech(self, _settings, _provider, agent_factory):
        agent_factory.return_value.reply.return_value = "Text-only answer."
        output = io.StringIO()
        with patch.object(sys, "argv", ["aura.app"]), \
             patch("builtins.input", side_effect=["hello", "/quit"]), redirect_stdout(output):
            self.assertEqual(app.main(), 0)
        self.assertIn("AURA: Text-only answer.", output.getvalue())
        self.assertEqual(len(CapturingSpeechQueue.instances), 1)
        self.assertIn("Text-only answer.", CapturingSpeechQueue.instances[0].messages)

    @patch("aura.app.SpeechQueue", CapturingSpeechQueue)
    @patch("aura.app.SpeechRecognizer")
    @patch("aura.app.Agent")
    @patch("aura.app.create_provider", return_value=SimpleNamespace(name="Ollama (local)"))
    @patch("aura.app.Settings.load", return_value=Settings(provider="ollama"))
    def test_switching_from_text_to_voice_mode_delivers_final_answer(
        self, _settings, _provider, agent_factory, recognizer_factory
    ):
        recognizer_factory.return_value.listen_and_transcribe.side_effect = ["Hello AURA", EOFError]
        agent_factory.return_value.reply.return_value = "Hello back."
        output = io.StringIO()
        with patch.object(sys, "argv", ["aura.app"]), \
             patch("builtins.input", side_effect=["/voice", EOFError]), redirect_stdout(output):
            self.assertEqual(app.main(), 0)

        self.assertIn("You (voice): Hello AURA", output.getvalue())
        self.assertIn("AURA: Hello back.", output.getvalue())
        self.assertEqual(CapturingSpeechQueue.instances[0].messages[-1], "Hello back.")

    @patch("aura.app.SpeechQueue", CapturingSpeechQueue)
    @patch("aura.app.SpeechRecognizer")
    @patch("aura.app.Agent")
    @patch("aura.app.create_provider", return_value=SimpleNamespace(name="Ollama (local)"))
    @patch("aura.app.Settings.load", return_value=Settings(provider="ollama"))
    def test_three_consecutive_voice_turns_speak_each_final_once(
        self, _settings, _provider, agent_factory, recognizer_factory
    ):
        recognizer_factory.return_value.listen_and_transcribe.side_effect = ["first", "second", "third", EOFError]
        agent_factory.return_value.reply.side_effect = ["reply one", "reply two", "reply three"]
        output = io.StringIO()
        with patch.object(sys, "argv", ["aura.app", "--voice"]), redirect_stdout(output):
            self.assertEqual(app.main(), 0)
        spoken = CapturingSpeechQueue.instances[0].messages
        for response in ("reply one", "reply two", "reply three"):
            self.assertEqual(spoken.count(response), 1)
            self.assertIn(f"AURA: {response}", output.getvalue())


if __name__ == "__main__":
    unittest.main()
