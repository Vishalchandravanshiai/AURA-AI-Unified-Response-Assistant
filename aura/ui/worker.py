"""Thread-safe background workers for AI agent execution and voice listening."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QThread, Signal

from aura.agent import Agent
from aura.providers import Message, ProviderError
from aura.speech import SpeechError, SpeechRecognizer

logger = logging.getLogger(__name__)


class AgentWorker(QThread):
    """Executes the Agent's multi-step execution loop off the main UI thread."""

    step_started = Signal(str, dict)           # action_name, args
    step_result = Signal(str, dict, dict)       # action_name, args, result_dict
    agent_finished = Signal(str, bool)          # final_response, success
    agent_error = Signal(str)                  # error_message

    def __init__(
        self,
        agent: Agent,
        history: list[Message],
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.agent = agent
        # Shallow copy history to avoid race condition during run
        self.history = list(history)
        self._is_stopped = False

    def stop(self) -> None:
        """Signal the worker to abort if possible."""
        self._is_stopped = True

    def run(self) -> None:
        try:
            results: list[dict[str, Any]] = []

            def on_step(name: str, args: dict[str, Any]) -> None:
                if self._is_stopped:
                    return
                self.step_started.emit(name, args)

            def on_result(name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
                if self._is_stopped:
                    return
                results.append(result)
                self.step_result.emit(name, args, result)

            response = self.agent.reply(
                self.history,
                on_step=on_step,
                on_result=on_result,
                should_continue=lambda: not self._is_stopped,
            )

            if not self._is_stopped:
                success = all(item.get("success") and item.get("verified") for item in results)
                self.agent_finished.emit(response, success)

        except ProviderError as exc:
            logger.error("ProviderError during agent execution: %s", exc)
            self.agent_error.emit(str(exc))
        except Exception as exc:
            logger.exception("Unexpected error during agent execution: %s", exc)
            self.agent_error.emit(f"Execution error: {exc}")


class VoiceWorker(QThread):
    """Captures microphone audio and transcribes speech using Whisper in the background."""

    audio_level = Signal(float)          # real-time RMS (0.0 to 1.0)
    transcription_ready = Signal(str)    # transcribed prompt text
    voice_error = Signal(str)            # error description

    def __init__(
        self,
        speech_recognizer: SpeechRecognizer,
        duration: float = 5.0,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.recognizer = speech_recognizer
        self.duration = duration
        self._is_stopped = False

    def stop(self) -> None:
        self._is_stopped = True
        stop_recording = getattr(self.recognizer, "stop_recording", None)
        if callable(stop_recording):
            stop_recording()

    def run(self) -> None:
        try:
            set_level = getattr(self.recognizer, "set_audio_level_callback", None)
            if callable(set_level):
                set_level(lambda level: self.audio_level.emit(float(level)))
            text = self.recognizer.listen_and_transcribe(duration=self.duration)

            if callable(set_level):
                set_level(None)

            if not self._is_stopped:
                self.transcription_ready.emit(text.strip())

        except (SpeechError, Exception) as exc:
            logger.warning("Voice worker capture failed: %s", exc)
            set_level = getattr(self.recognizer, "set_audio_level_callback", None)
            if callable(set_level):
                set_level(None)
            if not self._is_stopped:
                self.voice_error.emit(str(exc))
