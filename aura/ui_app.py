"""Desktop GUI entry point for AURA AI assistant."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from aura.agent import Agent
from aura.config import Settings
from aura.providers import OfflineProvider, ProviderError, create_provider
from aura.speech import SpeechQueue, SpeechRecognizer
from aura.tool_registry import ToolRegistry
from aura.ui.theme import get_application_stylesheet
from aura.ui.window import AuraMainWindow

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("aura.ui")


def application_icon_path() -> Path:
    """Locate the AURA orb icon in source and packaged builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "AURA.ico"


def run_gui(mock_mode: bool = False, start_voice: bool = False) -> int:
    """Launch the AURA AI desktop GUI application."""
    # Ensure UTF-8 output streams
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    # Initialize Qt Application
    app = QApplication(sys.argv)
    app.setApplicationName("AURA AI")
    app.setWindowIcon(QIcon(str(application_icon_path())))
    app.setStyleSheet(get_application_stylesheet())

    try:
        settings = Settings.load()
    except Exception as exc:
        logger.warning("Could not load settings: %s. Using default settings.", exc)
        settings = Settings()

    # Determine provider
    try:
        if mock_mode:
            provider = OfflineProvider()
        else:
            provider = create_provider(settings)
    except Exception as exc:
        logger.error("Could not initialize the configured provider: %s", exc)
        QMessageBox.critical(None, "AURA provider unavailable", str(exc))
        return 1

    # Setup ToolRegistry with desktop automation
    def confirm_screen_upload() -> bool:
        reply = QMessageBox.question(
            None,
            "AURA Screen Capture",
            "AURA wants to capture your primary display to inspect UI elements.\nApprove screenshot?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return reply == QMessageBox.StandardButton.Yes

    def confirm_sensitive_action(action: str) -> bool:
        reply = QMessageBox.question(
            None,
            "AURA Action Confirmation",
            f"AURA wants to: {action}.\nProceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return reply == QMessageBox.StandardButton.Yes

    def confirm_target_window(window_desc: str) -> bool:
        reply = QMessageBox.question(
            None,
            "AURA Target Window",
            f"Is this the intended window for input?\n{window_desc}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return reply == QMessageBox.StandardButton.Yes

    tool_registry = ToolRegistry(
        confirm_screen_upload=confirm_screen_upload,
        confirm_sensitive_action=confirm_sensitive_action,
        confirm_target_window=confirm_target_window,
        application_aliases=settings.application_aliases,
    )

    agent = Agent(provider, tool_registry)

    # Initialize Speech Components
    speech_recognizer: Optional[SpeechRecognizer] = None
    speech_queue: Optional[SpeechQueue] = None

    # SpeechQueue initializes its engine on a worker and falls back to Windows
    # SAPI, so every GUI response has an available delivery path.
    speech_queue = SpeechQueue(on_error=lambda err: logger.error("Speech error: %s", err))

    try:
        speech_recognizer = SpeechRecognizer()
    except Exception as exc:
        logger.warning("Speech recognizer will be loaded on demand: %s", exc)

    # Create and show Main Window
    window = AuraMainWindow(
        agent=agent,
        settings=settings,
        speech_recognizer=speech_recognizer,
        speech_queue=speech_queue,
    )
    if speech_queue is not None:
        app.aboutToQuit.connect(lambda: speech_queue.close(wait=False))
    window.show()

    # Hands-free mode is enabled by default: AURA waits locally for its wake
    # word and never sends microphone audio to a cloud model by itself.
    if start_voice or settings.wake_word_listening:
        QTimer.singleShot(250, window._toggle_voice_mode)

    return app.exec()


def main() -> int:
    mock_mode = "--mock" in sys.argv
    start_voice = "--voice" in sys.argv
    return run_gui(mock_mode=mock_mode, start_voice=start_voice)


if __name__ == "__main__":
    sys.exit(main())
