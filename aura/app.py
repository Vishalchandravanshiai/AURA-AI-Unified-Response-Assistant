"""Interactive text and voice chat entry point for AURA."""

from __future__ import annotations

import logging
import sys
from typing import Any

from aura.agent import Agent
from aura.config import Settings
from aura.providers import Message, ProviderError, create_provider
from aura.speech import ResponseDelivery, SpeechError, SpeechQueue, SpeechRecognizer
from aura.tool_registry import ToolRegistry

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


def confirm_screen_upload() -> bool:
    print("AURA wants to capture your primary display and send the screenshot to Gemini.")
    print("The image may show private information and will not be saved by AURA.")
    return input("Type YES (or Y) to approve this screenshot for this request: ").strip().upper() in {"YES", "Y"}


def confirm_sensitive_action(action: str) -> bool:
    print(f"AURA wants to {action}.")
    return input("Review the visible app and type YES (or Y) to approve this action: ").strip().upper() in {"YES", "Y"}


def confirm_target_window(window_description: str) -> bool:
    print(f"AURA could not link the target to an app it opened. Foreground window: {window_description}.")
    return input("Is this the intended window for typing? Type YES (or Y) to continue: ").strip().upper() in {"YES", "Y"}


def on_action_step(name: str, args: dict[str, Any]) -> None:
    display_args = {k: v for k, v in args.items() if not str(k).startswith("_")}
    print(f"  ⚡ [AURA Action] {name}({display_args})")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    try:
        settings = Settings.load()
        provider = create_provider(settings)
        agent = Agent(provider, ToolRegistry(
            confirm_screen_upload=confirm_screen_upload,
            confirm_sensitive_action=confirm_sensitive_action,
            confirm_target_window=confirm_target_window,
            application_aliases=settings.application_aliases,
        ))
    except (ValueError, ProviderError) as exc:
        logging.error("%s", exc)
        return 1

    voice_mode = "--voice" in sys.argv
    # AURA is a voice-first assistant: every final AI response is spoken,
    # whether the request arrived from the microphone or the text box.
    speech_enabled = True
    print(f"AURA is ready ({provider.name}).")
    print("Commands: /quit to exit | /reset to clear history | /voice to speak via microphone")
    if voice_mode:
        print("🎙️ Voice mode enabled (listening continuously).")

    history: list[Message] = []
    speech_recognizer = SpeechRecognizer() if voice_mode else None
    # One delivery gateway makes spoken output mandatory for every assistant
    # response, independent of whether input came from text or the microphone.
    speech_queue: SpeechQueue = SpeechQueue(on_error=lambda exc: logging.error("Speech output failed: %s", exc))
    delivery = ResponseDelivery(
        speech_queue,
        on_delivery_failure=lambda exc: logging.error("Response delivery failed: %s", exc),
    )

    def enqueue_speech(text: str) -> None:
        speech_queue.submit(text)

    def deliver_response(text: str) -> None:
        delivery.deliver(text, lambda message: print(f"AURA: {message}"))

    def close_speech_queue() -> None:
        close = getattr(speech_queue, "close", None)
        if close is not None:
            close(wait=False)

    def announce_action(name: str, args: dict[str, Any]) -> None:
        on_action_step(name, args)
        if speech_enabled:
            descriptions = {
                "open_url": "Opening the website.",
                "open_application": "Opening the application.",
                "type_text": "Typing the requested text.",
                "mouse_click": "Clicking the requested location.",
                "wait": "Waiting for the page or app to load.",
                "observe_screen": "Checking the screen.",
            }
            enqueue_speech(descriptions.get(name, f"Performing {name.replace('_', ' ')}."))

    while True:
        try:
            if voice_mode:
                wait_until_idle = getattr(speech_queue, "wait_until_idle", None)
                if wait_until_idle is not None:
                    wait_until_idle(timeout=30.0)
                if speech_recognizer is None:
                    speech_recognizer = SpeechRecognizer()
                print("\n🎤 Listening... (or press Ctrl+C to stop)")
                prompt = speech_recognizer.listen_and_transcribe(duration=5.0)
                if not prompt:
                    continue
                print(f"You (voice): {prompt}")
            else:
                prompt = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAURA stopped.")
            close_speech_queue()
            return 0
        except SpeechError as exc:
            logging.error("Voice input failed: %s", exc)
            deliver_response("Voice input failed. See the terminal for details.")
            continue

        if not prompt:
            continue
        if prompt.lower() in {"/quit", "/exit"}:
            print("AURA stopped.")
            close_speech_queue()
            return 0
        if prompt.lower() == "/reset":
            history.clear()
            deliver_response("Chat history cleared.")
            continue
        if prompt.lower() in {"/voice", "/mic", "/listen"}:
            try:
                if speech_recognizer is None:
                    speech_recognizer = SpeechRecognizer()
                speech_enabled = True
                print("🎤 Listening for 5 seconds... Speak now:")
                prompt = speech_recognizer.listen_and_transcribe(duration=5.0)
                if not prompt:
                    print("No speech detected.")
                    continue
                print(f"You (voice): {prompt}")
            except (SpeechError, ImportError) as exc:
                print(f"Could not record audio: {exc}")
                deliver_response("Voice input failed. See the terminal for details.")
                continue

        deliver_response("Got it. I'm working on that.")

        history.append(Message("user", prompt))
        try:
            answer = agent.reply(history, on_step=announce_action)
        except ProviderError as exc:
            history.pop()
            logging.error("%s", exc)
            deliver_response("The AI request failed. See the terminal for details.")
            continue
        except Exception as exc:
            history.pop()
            logging.error("Execution error: %s", exc)
            deliver_response("The action stopped because of an execution error. See the terminal for details.")
            continue

        history.append(Message("assistant", answer))
        deliver_response(answer)


if __name__ == "__main__":
    raise SystemExit(main())
