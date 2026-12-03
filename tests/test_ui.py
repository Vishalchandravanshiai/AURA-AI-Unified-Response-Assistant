"""Comprehensive unit tests for AURA AI desktop UI components, living orb, and workers."""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, Mock, patch

# Ensure Qt can run in headless/offscreen mode during testing
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from aura.agent import Agent
from aura.config import Settings
from aura.providers import Message, OfflineProvider
from aura.ui.components import (
    ActivityChecklistCard,
    ChatMessageWidget,
    MiniOrbIcon,
    QuickActionCard,
    RecentActionItem,
    SidebarNavButton,
    SuggestedPromptPill,
    TitleBar,
    ToolDirectoryItem,
)
from aura.ui.orb import LivingOrbWidget, OrbState
from aura.ui.window import AuraMainWindow
from aura.ui_app import application_icon_path
from aura.ui.worker import AgentWorker, VoiceWorker

# Initialize QApplication once for the test process
_app = QApplication.instance() or QApplication([])


class TestLivingOrb(unittest.TestCase):
    """Test suite for the Living Voice Orb widget."""

    def setUp(self):
        self.orb = LivingOrbWidget()

    def tearDown(self):
        self.orb.deleteLater()

    def test_default_state_is_idle(self):
        self.assertEqual(self.orb.state, OrbState.IDLE)
        self.assertEqual(self.orb._status_text, "Ready")

    def test_application_icon_asset_exists(self):
        self.assertTrue(application_icon_path().is_file())

    def test_state_transitions(self):
        self.orb.set_state(OrbState.LISTENING)
        self.assertEqual(self.orb.state, OrbState.LISTENING)
        self.assertEqual(self.orb._status_text, "Listening...")

        self.orb.set_state(OrbState.THINKING)
        self.assertEqual(self.orb.state, OrbState.THINKING)
        self.assertEqual(self.orb._status_text, "Thinking...")

        self.orb.set_state(OrbState.WORKING, task_name="Notepad")
        self.assertEqual(self.orb.state, OrbState.WORKING)
        self.assertIn("Notepad", self.orb._status_text)

        self.orb.set_state(OrbState.SPEAKING)
        self.assertEqual(self.orb.state, OrbState.SPEAKING)
        self.assertEqual(self.orb._status_text, "Speaking...")

        self.orb.set_state(OrbState.ERROR, status_text="Custom Error")
        self.assertEqual(self.orb.state, OrbState.ERROR)
        self.assertEqual(self.orb._status_text, "Custom Error")

        self.orb.set_state(OrbState.STOPPED)
        self.assertEqual(self.orb.state, OrbState.STOPPED)

    def test_audio_level_clamping(self):
        self.orb.set_audio_level(0.75)
        self.assertAlmostEqual(self.orb._audio_level, 0.75)

        # Test upper clamp
        self.orb.set_audio_level(1.5)
        self.assertEqual(self.orb._audio_level, 1.0)

        # Test lower clamp
        self.orb.set_audio_level(-0.5)
        self.assertEqual(self.orb._audio_level, 0.0)

    def test_animation_tick(self):
        initial_phase = self.orb._phase
        self.orb._on_tick()
        self.assertGreater(self.orb._phase, initial_phase)


class TestUIComponents(unittest.TestCase):
    """Test suite for reusable UI components."""

    def test_quick_action_card_signal(self):
        card = QuickActionCard("🖥️", "Test Title", "Test Desc")
        mock_handler = Mock()
        card.clicked.connect(mock_handler)
        card.clicked.emit()
        mock_handler.assert_called_once()
        card.deleteLater()

    def test_suggested_prompt_pill(self):
        pill = SuggestedPromptPill("▶", "Open YouTube")
        self.assertEqual(pill.prompt_text, "Open YouTube")
        self.assertIn("Open YouTube", pill.text())
        pill.deleteLater()

    def test_activity_checklist_card(self):
        checklist = ActivityChecklistCard()
        step1 = checklist.add_step("Opening Notepad...", status="in_progress")
        self.assertIn("Opening Notepad...", step1.text())
        self.assertIn("◌", step1.text())

        # Update to success
        ActivityChecklistCard.update_step_label(step1, "Notepad opened successfully.", status="success")
        self.assertIn("✓", step1.text())
        self.assertIn("Notepad opened successfully.", step1.text())

        # Add failed step
        step2 = checklist.add_step("Failed action", status="failed")
        self.assertIn("✕", step2.text())

        checklist.deleteLater()

    def test_chat_message_widget_user(self):
        msg = ChatMessageWidget("user", "Hello AURA")
        self.assertEqual(msg.role, "user")
        self.assertEqual(msg.text_label.text(), "Hello AURA")
        self.assertIsNone(msg.checklist_card)
        msg.deleteLater()

    def test_chat_message_widget_assistant_with_checklist(self):
        msg = ChatMessageWidget("assistant", "Sure, I'll do that.")
        self.assertEqual(msg.role, "assistant")
        self.assertEqual(msg.text_label.text(), "Sure, I'll do that.")
        
        # Ensure checklist creation
        chk = msg.ensure_checklist()
        self.assertIsNotNone(chk)
        self.assertEqual(msg.checklist_card, chk)
        
        msg.set_content("Task completed!")
        self.assertEqual(msg.text_label.text(), "Task completed!")
        msg.deleteLater()

    def test_sidebar_nav_button(self):
        btn = SidebarNavButton("💬", "Chat", active=False)
        self.assertFalse(btn._active)
        btn.set_active(True)
        self.assertTrue(btn._active)
        btn.deleteLater()

    def test_tool_directory_item(self):
        item = ToolDirectoryItem("🌐", "Open URL", "Open web link", "open_url")
        mock_handler = Mock()
        item.clicked.connect(mock_handler)
        item.clicked.emit("open_url")
        mock_handler.assert_called_once_with("open_url")
        item.deleteLater()

    def test_recent_action_item(self):
        item = RecentActionItem("Opened Notepad", success=True, timestamp="12:00 PM")
        self.assertIsNotNone(item)
        item.deleteLater()


class TestAuraMainWindow(unittest.TestCase):
    """Integration test suite for the main window layout and action dispatching."""

    def setUp(self):
        self.provider = OfflineProvider()
        self.agent = Agent(self.provider)
        self.settings = Settings(provider="offline")
        self.window = AuraMainWindow(
            agent=self.agent,
            settings=self.settings,
        )

    def tearDown(self):
        self.window.deleteLater()

    def test_window_initialization(self):
        self.assertIsNotNone(self.window.left_sidebar)
        self.assertIsNotNone(self.window.center_workspace)
        self.assertIsNotNone(self.window.right_sidebar)
        self.assertIsNotNone(self.window.living_orb)
        self.assertIsNotNone(self.window.input_field)

    def test_add_user_and_assistant_message(self):
        user_msg = self.window.add_user_message("Test user query")
        self.assertEqual(user_msg.text_label.text(), "Test user query")

        asst_msg = self.window.add_assistant_message("Test assistant reply")
        self.assertEqual(asst_msg.text_label.text(), "Test assistant reply")

    def test_add_and_clear_recent_action(self):
        initial_count = self.window.recent_actions_container.count()
        self.window.add_recent_action("New Action Tested", success=True)
        self.assertEqual(self.window.recent_actions_container.count(), initial_count + 1)

        self.window._clear_recent_actions()
        self.assertEqual(self.window.recent_actions_container.count(), 0)

    def test_submit_request_workflow(self):
        self.window.submit_request("What can you do?")
        self.assertEqual(len(self.window.history), 1)
        self.assertEqual(self.window.history[0].role, "user")
        self.assertEqual(self.window.history[0].content, "What can you do?")
        self.assertEqual(self.window.living_orb.state, OrbState.THINKING)

    def test_stop_action(self):
        self.window.stop_current_action()
        self.assertEqual(self.window.living_orb.state, OrbState.STOPPED)

    def test_wake_word_accepts_hello_aura_and_jarvis(self):
        self.assertIsNotNone(self.window.WAKE_WORD_PATTERN.search("Hello AURA, open Notepad"))
        self.assertIsNotNone(self.window.WAKE_WORD_PATTERN.search("Jarvis, what time is it"))
        self.assertIsNone(self.window.WAKE_WORD_PATTERN.search("hello computer"))

    def test_voice_capture_uses_configured_window_length(self):
        self.window.voice_mode_active = True
        self.window.speech_recognizer = Mock()
        self.window.settings = Settings(provider="offline", voice_listen_seconds=9.0)
        with patch("aura.ui.window.VoiceWorker") as worker_factory:
            worker = worker_factory.return_value
            worker.isRunning.return_value = False
            self.window._start_voice_capture()
        self.assertEqual(worker_factory.call_args.kwargs["duration"], 9.0)

    def test_unrecognized_voice_text_is_shown_in_orb_status(self):
        self.window.voice_mode_active = True
        self.window._on_voice_transcribed("hello computer")
        self.assertIn("Heard: ‘hello computer’", self.window.living_orb._status_text)
        self.assertEqual(self.window._voice_restart_delay_ms, 1800)

    def test_voice_follow_up_is_sent_without_repeating_wake_word(self):
        self.window.voice_mode_active = True
        self.window._voice_follow_up_until = float("inf")
        self.window.submit_request = Mock()
        self.window._on_voice_transcribed("open Chrome")
        self.window.submit_request.assert_called_once_with("open Chrome")

    def test_voice_mode_queues_multiple_final_replies_including_a_blocked_result(self):
        speech_queue = Mock()
        speech_queue.is_idle = True
        speech_queue.last_error = None
        self.window.speech_queue = speech_queue
        self.window.speech_enabled = True
        self.window._monitor_speech_completion = Mock()

        replies = ["First response.", "Second response.", "I could not safely focus that window."]
        for reply in replies:
            self.window._on_agent_finished(reply, True)

        spoken_finals = [call.args[0] for call in speech_queue.submit.call_args_list]
        for reply in replies:
            self.assertEqual(spoken_finals.count(reply), 1)

    def test_voice_mode_queues_an_agent_error_response(self):
        speech_queue = Mock()
        speech_queue.is_idle = True
        speech_queue.last_error = None
        self.window.speech_queue = speech_queue
        self.window.speech_enabled = True
        self.window._monitor_speech_completion = Mock()

        self.window._on_agent_error("provider unavailable")

        speech_queue.submit.assert_called_once_with("Sorry, the action could not be completed.")


class TestWorkers(unittest.TestCase):
    """Test suite for AgentWorker and VoiceWorker threads."""

    def test_agent_worker_lifecycle(self):
        agent_mock = Mock()
        agent_mock.reply.return_value = "Task done"

        worker = AgentWorker(agent_mock, [Message("user", "test")])
        mock_finished = Mock()
        worker.agent_finished.connect(mock_finished)

        # Run worker synchronously for test
        worker.run()

        agent_mock.reply.assert_called_once()
        mock_finished.assert_called_once_with("Task done", True)

    def test_voice_worker_lifecycle(self):
        recognizer_mock = Mock()
        recognizer_mock.listen_and_transcribe.return_value = "recognized words"

        worker = VoiceWorker(recognizer_mock, duration=1.0)
        mock_ready = Mock()
        worker.transcription_ready.connect(mock_ready)

        worker.run()

        recognizer_mock.listen_and_transcribe.assert_called_once()
        mock_ready.assert_called_once_with("recognized words")


if __name__ == "__main__":
    unittest.main()
