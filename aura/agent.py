"""Multi-step bounded agent loop for AURA."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable
from urllib.parse import urlsplit

from aura.providers import Message, ModelProvider, ModelTurn
from aura.tool_registry import ToolError, ToolRegistry

logger = logging.getLogger(__name__)


class Agent:
    """Ask the model, execute registered tools in a bounded loop, and report the result."""

    def __init__(
        self,
        provider: ModelProvider,
        tools: ToolRegistry | None = None,
        max_steps: int = 10,
    ) -> None:
        self.provider = provider
        self.tools = tools or ToolRegistry()
        self.max_steps = max_steps

    def set_provider(self, provider: ModelProvider) -> None:
        """Replace the model brain while preserving tools and conversation state."""
        self.provider = provider

    def reply(
        self,
        history: list[Message],
        on_step: Callable[[str, dict[str, Any]], None] | None = None,
        on_result: Callable[[str, dict[str, Any], dict[str, Any]], None] | None = None,
        should_continue: Callable[[], bool] | None = None,
    ) -> str:
        self.tools.begin_request()
        turn = self.provider.reply(history, tools=self.tools.declarations)
        if not turn.tool_calls:
            if self._request_needs_notepad_text(history):
                return "AURA did not send the requested Notepad text. No text was entered."
            if self._request_needs_youtube_search(history):
                return "AURA did not perform the requested YouTube search. It did not open a search-results URL."
            if self._request_needs_gmail(history):
                return "AURA did not open Gmail. No email was prepared or sent."
            return turn.text

        steps = 0
        current_turn = turn
        last_result: dict[str, Any] = {}
        action_results: list[dict[str, Any]] = []
        while current_turn.tool_calls:
            results: list[tuple[Any, dict[str, Any]]] = []
            for call in current_turn.tool_calls:
                if should_continue is not None and not should_continue():
                    return "AURA stopped before completing the remaining actions."
                if steps >= self.max_steps:
                    results.append((call, {
                        "action": call.name, "success": False, "executed": False,
                        "verified": False, "status": "blocked",
                        "error": f"AURA reached its {self.max_steps}-action limit before this action.",
                    }))
                    continue

                steps += 1
                if on_step:
                    on_step(call.name, call.arguments)

                try:
                    if call.name == "observe_screen" and getattr(self.provider, "supports_screen_observation", True) is False:
                        raise ToolError("Screen observation is not supported by the local text model")
                    if call.name == "mouse_click" and getattr(self.provider, "supports_screen_observation", True) is False:
                        result = {
                            "action": call.name, "success": False, "executed": False,
                            "verified": False, "status": "blocked",
                            "needs_user_action": True,
                            "message": (
                                "AURA's local text model cannot inspect the screen to choose a safe click target. "
                                "Click the intended control manually, then ask AURA to continue."
                            ),
                        }
                    else:
                        result = self.tools.execute(call)
                except ToolError as exc:
                    result = {
                        "action": call.name, "success": False, "executed": False,
                        "verified": False, "status": "failed", "error": str(exc),
                        **({"needs_user_action": True} if getattr(exc, "needs_user_action", False) else {}),
                    }

                result.setdefault("action", call.name)
                result.setdefault("success", False)
                result.setdefault("executed", bool(result.get("success")))
                result.setdefault("verified", False)
                result.setdefault(
                    "status",
                    "blocked" if result.get("needs_user_action") else
                    "failed" if not result["success"] else
                    "verified" if result["verified"] else
                    "executed" if result["executed"] else "attempted",
                )
                last_result = result
                if on_result:
                    on_result(call.name, call.arguments, result)

                if not result.get("success") and "Fail-Safe" in str(result.get("error", "")):
                    return f"AURA Emergency Stop: {result['error']}"
                if result.get("needs_user_action"):
                    return str(result.get("message") or result.get("error") or "AURA stopped and needs you to focus the intended window manually.")
                if call.name == "type_text" and result.get("executed") and not result.get("verified"):
                    title = result.get("window_title") or "the focused window"
                    count = result.get("typed_characters", "some")
                    return f"AURA sent {count} characters to '{title}', but it could not read the document back to verify that the text appeared."
                if getattr(self.provider, "supports_screen_observation", True) is False:
                    if call.name == "search_youtube":
                        if not result.get("success"):
                            return f"AURA could not open the YouTube search URL: {result.get('error', 'browser navigation failed')}"
                        return (
                            f"AURA requested a YouTube search for '{result.get('query', '')}' and "
                            "identified the browser window, but could not verify that search results loaded."
                            if result.get("browser_window_identified") else
                            f"AURA requested the YouTube search for '{result.get('query', '')}', but could not confirm the browser window or results page."
                        )
                    parsed_url = urlsplit(str(result.get("url", "")))
                    if call.name == "open_gmail" or parsed_url.hostname in {"mail.google.com", "www.gmail.com"}:
                        if not result.get("success"):
                            return (
                                f"AURA could not open Gmail: {result.get('error', 'Windows did not confirm browser navigation')}. "
                                f"{result.get('next_step', 'Open Gmail manually and retry.') }"
                            )
                        return (
                            "AURA requested Gmail in the browser, but the local text model cannot verify page load, "
                            "sign-in, or compose readiness. Sign in manually if prompted. No email was sent."
                        )
                action_results.append(result)
                results.append((call, result))

            if not results:
                break
            if should_continue is not None and not should_continue():
                return "AURA stopped before requesting the next action."
            allow_followup = steps < self.max_steps
            next_turn = self.provider.continue_after_tools(
                history,
                current_turn,
                results,
                tools=self.tools.declarations,
                allow_followup=allow_followup,
            )
            current_turn = next_turn

        requested_text_entry = self._request_needs_notepad_text(history)
        if requested_text_entry and not any(
            item.get("action") == "type_text" and item.get("executed") for item in action_results
        ):
            opened = next((item for item in reversed(action_results) if item.get("action") == "open_application"), None)
            if opened and opened.get("success"):
                return "Notepad was opened, but AURA did not send the requested text. No text was entered."
            return "AURA did not send the requested Notepad text. It could not complete the typing step."

        requested_youtube_search = self._request_needs_youtube_search(history)
        if requested_youtube_search and not any(
            item.get("action") == "search_youtube" and item.get("executed") for item in action_results
        ):
            return "AURA did not perform the requested YouTube search. It did not open a search-results URL."

        requested_gmail = self._request_needs_gmail(history)
        if requested_gmail and not any(
            item.get("action") == "open_gmail"
            or (item.get("action") == "open_url" and urlsplit(str(item.get("url", ""))).hostname == "mail.google.com")
            for item in action_results
        ):
            return "AURA did not open Gmail. No email was prepared or sent."

        if current_turn.text:
            return current_turn.text
        if last_result.get("success"):
            return "Task completed."
        return f"AURA could not complete that action: {last_result.get('error', 'Unknown error')}"

    @staticmethod
    def _latest_user_text(history: list[Message]) -> str:
        return next((item.content.lower() for item in reversed(history) if item.role == "user"), "")

    @classmethod
    def _request_needs_notepad_text(cls, history: list[Message]) -> bool:
        text = cls._latest_user_text(history)
        return "notepad" in text and re.search(r"\b(type|write|enter)\b", text) is not None

    @classmethod
    def _request_needs_youtube_search(cls, history: list[Message]) -> bool:
        text = cls._latest_user_text(history)
        return "youtube" in text and re.search(r"\b(search|find|look for)\b", text) is not None

    @classmethod
    def _request_needs_gmail(cls, history: list[Message]) -> bool:
        text = cls._latest_user_text(history)
        return "gmail" in text and re.search(r"\b(open|launch|prepare|compose|write)\b", text) is not None
