import unittest
import json
import tempfile
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from aura.agent import Agent
from aura.applications import WindowsApplicationDiscovery
from aura.desktop import DesktopController, FailSafeError
from aura.providers import Message, ModelTurn, ToolCall
from aura.config import Settings
from aura.providers import OllamaProvider
from aura.tool_registry import ToolError, ToolRegistry


class FakeProvider:
    name = "Fake"

    def __init__(self, turns):
        self.turns = iter(turns)
        self.calls = []

    def reply(self, messages, tools=None):
        self.calls.append((messages, tools))
        return next(self.turns)

    def continue_after_tool(self, messages, previous_turn, call, result, tools, allow_followup=False):
        self.calls.append((messages, None))
        return next(self.turns)

    def continue_after_tools(self, messages, previous_turn, results, tools, allow_followup=False):
        self.calls.append((messages, None))
        self.tool_results = results
        return next(self.turns)


class LocalTextProvider(FakeProvider):
    supports_screen_observation = False


class ToolRegistryTests(unittest.TestCase):
    @patch("aura.tool_registry.time.sleep")
    def test_notepad_launch_is_allowlisted_and_verified(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        launcher = Mock(return_value=process)
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
        }
        desktop.focus_window.return_value = True
        registry = ToolRegistry(launcher=launcher, desktop=desktop)

        result = registry.execute(ToolCall("open_application", {"application": "notepad"}))

        self.assertEqual(result, {
            "success": True, "attempted": True, "launch_initiated": True,
            "executed": True, "window_detected": True, "focus_verified": True,
            "verified": True,
            "application": "Notepad", "executable": r"C:\Windows\System32\notepad.exe", "target_window": 420,
            "target_application": "Notepad",
            "window_title": "Untitled - Notepad", "focus_verified": True,
            "status": "verified",
            "verification": "A visible window belonging to the resolved installed application was focused.",
        })
        launcher.assert_called_once_with([r"C:\Windows\System32\notepad.exe"])
        desktop.focus_window.assert_called_once_with(420)

    @patch("aura.tool_registry.time.sleep")
    def test_notepad_launch_without_identifiable_window_requests_manual_focus(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = None
        registry = ToolRegistry(launcher=Mock(return_value=process), desktop=desktop)
        result = registry.execute(ToolCall("open_application", {"application": "notepad"}))
        self.assertFalse(result["verified"])
        self.assertTrue(result["needs_user_action"])
        desktop.focus_window.assert_not_called()

    @patch("aura.tool_registry.time.sleep")
    def test_open_notepad_reuses_already_identified_window(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        launcher = Mock(return_value=process)
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
        }
        desktop.focus_window.return_value = True
        registry = ToolRegistry(launcher=launcher, desktop=desktop)
        registry.execute(ToolCall("open_application", {"application": "notepad"}))
        result = registry.execute(ToolCall("open_application", {"application": "notepad"}))
        self.assertTrue(result["already_open"])
        launcher.assert_called_once_with([r"C:\Windows\System32\notepad.exe"])

    @patch("aura.tool_registry.time.sleep")
    def test_type_text_uses_only_matching_focused_notepad_window(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
        }
        desktop.focus_window.return_value = True
        desktop.type_text.return_value = {
            "success": True, "executed": True, "verified": False,
            "typed_characters": 19,
        }
        desktop.get_foreground_window_info.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
            "executable": r"C:\Windows\System32\notepad.exe",
        }
        desktop.read_window_text.return_value = "Hello from AURA AI!"
        registry = ToolRegistry(launcher=Mock(return_value=process), desktop=desktop)
        opened = registry.execute(ToolCall("open_application", {"application": "notepad"}))
        result = registry.execute(ToolCall("type_text", {
            "text": "Hello from AURA AI!", "target_application": "notepad",
            "target_window": opened["target_window"],
        }))
        self.assertEqual(result["typed_characters"], 19)
        self.assertTrue(result["verified"])
        self.assertTrue(result["document_readback_available"])
        desktop.type_text.assert_called_once_with("Hello from AURA AI!", 420)

    def test_type_text_refuses_when_foreground_is_not_intended_app(self):
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 99, "pid": 3, "title": "Codex", "executable": r"C:\Apps\Codex.exe",
        }
        registry = ToolRegistry(desktop=desktop)
        result = registry.execute(ToolCall("type_text", {
            "text": "do not misdirect", "target_application": "notepad",
        }))
        self.assertFalse(result["executed"])
        self.assertTrue(result["needs_user_action"])
        desktop.type_text.assert_not_called()

    def test_manual_foreground_target_requires_explicit_confirmation(self):
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 99, "pid": 3, "title": "Untitled - Notepad",
            "executable": r"C:\Windows\System32\notepad.exe",
        }
        registry = ToolRegistry(desktop=desktop, confirm_target_window=lambda _window: False)
        result = registry.execute(ToolCall("type_text", {
            "text": "hello", "target_application": "notepad",
        }))
        self.assertTrue(result["needs_user_action"])
        desktop.type_text.assert_not_called()

    def test_manually_confirmed_foreground_target_can_be_used(self):
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 99, "pid": 3, "title": "Untitled - Notepad",
            "executable": r"C:\Windows\System32\notepad.exe",
        }
        desktop.type_text.return_value = {
            "success": True, "executed": True, "verified": False, "typed_characters": 5,
        }
        registry = ToolRegistry(desktop=desktop, confirm_target_window=lambda _window: True)
        result = registry.execute(ToolCall("type_text", {
            "text": "hello", "target_application": "notepad",
        }))
        self.assertTrue(result["executed"])
        desktop.type_text.assert_called_once_with("hello", 99)

    def test_search_youtube_builds_encoded_results_url_and_preserves_query(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {"success": True, "executed": True, "verified": False}
        result = ToolRegistry(desktop=desktop).execute(
            ToolCall("search_youtube", {"query": "AI/ML videos & tutorials"})
        )
        desktop.open_url.assert_called_once_with(
            "https://www.youtube.com/results?search_query=AI%2FML+videos+%26+tutorials"
        )
        self.assertEqual(result["query"], "AI/ML videos & tutorials")
        self.assertFalse(result["page_load_verified"])
        self.assertFalse(result["results_verified"])

    def test_search_youtube_rejects_missing_or_oversized_query(self):
        desktop = Mock(spec=DesktopController)
        registry = ToolRegistry(desktop=desktop)
        for query in ("  ", "x" * 501):
            with self.assertRaises(ToolError):
                registry.execute(ToolCall("search_youtube", {"query": query}))
        desktop.open_url.assert_not_called()

    def test_gmail_open_reports_auth_and_compose_as_unknown(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {
            "success": True, "executed": True, "verified": False,
            "browser_window_identified": False,
        }
        result = ToolRegistry(desktop=desktop).execute(ToolCall("open_gmail", {}))
        desktop.open_url.assert_called_once_with("https://mail.google.com/")
        self.assertEqual(result["authentication_state"], "unknown")
        self.assertEqual(result["compose_state"], "not_checked")
        self.assertFalse(result["email_sent"])

    def test_browser_text_requires_confirmation_before_input(self):
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 88, "pid": 7, "title": "Inbox - Gmail", "executable": r"C:\Chrome\chrome.exe",
        }
        registry = ToolRegistry(desktop=desktop, confirm_sensitive_action=lambda _action: False)
        registry._typing_target = {
            "application": "browser", "handle": 88, "pid": 7,
            "title": "Inbox - Gmail", "url": "https://mail.google.com/",
        }
        with self.assertRaisesRegex(ToolError, "cancelled"):
            registry.execute(ToolCall("type_text", {
                "text": "draft content", "target_application": "browser", "target_window": 88,
            }))
        desktop.type_text.assert_not_called()

    def test_browser_click_requires_confirmation(self):
        desktop = Mock(spec=DesktopController)
        registry = ToolRegistry(desktop=desktop, confirm_sensitive_action=lambda _action: False)
        registry._typing_target = {
            "application": "browser", "handle": 88, "title": "Inbox - Gmail",
            "url": "https://mail.google.com/",
        }
        with self.assertRaisesRegex(ToolError, "cancelled"):
            registry.execute(ToolCall("mouse_click", {"x": 500, "y": 400}))
        desktop.focus_window.assert_not_called()
        desktop.mouse_click.assert_not_called()

    def test_open_url_rejects_embedded_credentials(self):
        desktop = Mock(spec=DesktopController)
        registry = ToolRegistry(desktop=desktop)
        with self.assertRaisesRegex(ToolError, "usernames or passwords"):
            registry.execute(ToolCall("open_url", {"url": "https://user:secret@example.com/"}))
        desktop.open_url.assert_not_called()

    def test_unknown_application_is_rejected_without_launch(self):
        launcher = Mock()
        discovery = WindowsApplicationDiscovery(roots=[], registered_paths=lambda: [])
        registry = ToolRegistry(launcher=launcher, application_discovery=discovery)
        with self.assertRaises(ToolError):
            registry.execute(ToolCall("open_application", {"application": "app-that-is-not-installed"}))
        launcher.assert_not_called()

    def test_list_applications_reports_discovered_install_names(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            exe = Path(temp_dir) / "Painter.exe"
            exe.write_bytes(b"placeholder")
            discovery = WindowsApplicationDiscovery(
                roots=[], registered_paths=lambda: [("Painter", str(exe))]
            )
            result = ToolRegistry(application_discovery=discovery).execute(
                ToolCall("list_applications", {})
            )
        self.assertTrue(result["verified"])
        self.assertIn("Painter", result["applications"])

    @patch("aura.tool_registry.time.sleep")
    def test_generic_registered_application_launch_identifies_its_window(self, _sleep):
        with tempfile.TemporaryDirectory() as temp_dir:
            exe = Path(temp_dir) / "Painter.exe"
            exe.write_bytes(b"placeholder")
            discovery = WindowsApplicationDiscovery(
                roots=[], registered_paths=lambda: [("Painter", str(exe))]
            )
            process = Mock(pid=88)
            desktop = Mock(spec=DesktopController)
            desktop.get_visible_windows.return_value = []
            desktop.find_window_for_process.return_value = {
                "handle": 880, "pid": 88, "title": "Painter",
            }
            desktop.focus_window.return_value = True
            launcher = Mock(return_value=process)
            result = ToolRegistry(
                launcher=launcher, desktop=desktop, application_discovery=discovery
            ).execute(ToolCall("open_application", {"application": "Painter"}))

        self.assertEqual(launcher.call_args.args[0], [str(exe)])
        self.assertTrue(result["verified"])
        self.assertEqual(result["target_window"], 880)

    def test_registered_application_launch_failure_is_reported_separately(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            exe = Path(temp_dir) / "Painter.exe"
            exe.write_bytes(b"placeholder")
            discovery = WindowsApplicationDiscovery(
                roots=[], registered_paths=lambda: [("Painter", str(exe))]
            )
            result = ToolRegistry(
                launcher=Mock(side_effect=FileNotFoundError("missing runtime")),
                application_discovery=discovery,
            ).execute(ToolCall("open_application", {"application": "Painter"}))
        self.assertEqual(result["status"], "launch_failed")
        self.assertFalse(result["executed"])

    def test_multiple_existing_windows_are_reported_without_launching_another_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            exe = Path(temp_dir) / "Painter.exe"
            exe.write_bytes(b"placeholder")
            discovery = WindowsApplicationDiscovery(
                roots=[], registered_paths=lambda: [("Painter", str(exe))]
            )
            desktop = Mock(spec=DesktopController)
            desktop.get_visible_windows.return_value = [
                {"handle": 10, "pid": 1, "title": "Painter one", "executable": str(exe)},
                {"handle": 20, "pid": 2, "title": "Painter two", "executable": str(exe)},
            ]
            launcher = Mock()
            result = ToolRegistry(
                launcher=launcher, desktop=desktop, application_discovery=discovery
            ).execute(ToolCall("open_application", {"application": "Painter"}))

        self.assertEqual(result["status"], "ambiguous_windows")
        self.assertTrue(result["needs_user_action"])
        launcher.assert_not_called()

    def test_unknown_tool_is_rejected(self):
        with self.assertRaises(ToolError):
            ToolRegistry().execute(ToolCall("run_shell_command", {"command": "anything"}))

    def test_invalid_or_extra_tool_arguments_are_rejected_before_action(self):
        desktop = Mock(spec=DesktopController)
        registry = ToolRegistry(desktop=desktop)
        with self.assertRaisesRegex(ToolError, "Unknown arguments"):
            registry.execute(ToolCall("open_url", {"url": "https://example.com", "command": "bad"}))
        with self.assertRaisesRegex(ToolError, "must be integer"):
            registry.execute(ToolCall("mouse_move", {"x": "1", "y": 2}))
        desktop.open_url.assert_not_called()
        desktop.mouse_move.assert_not_called()

    def test_sensitive_submit_key_requires_explicit_confirmation(self):
        desktop = Mock(spec=DesktopController)
        desktop.focus_window.return_value = True
        desktop.get_foreground_window_info.return_value = {
            "handle": 77, "pid": 8, "title": "Untitled - Notepad", "executable": r"C:\Windows\Notepad.exe",
        }
        registry = ToolRegistry(desktop=desktop)
        registry._typing_target = {
            "application": "notepad", "handle": 77, "title": "Untitled - Notepad",
        }
        with self.assertRaisesRegex(ToolError, "confirmation was not given"):
            registry.execute(ToolCall("press_key", {"key": "enter"}))
        desktop.press_key.assert_not_called()

        approved = ToolRegistry(desktop=desktop, confirm_sensitive_action=lambda _action: True)
        approved._typing_target = registry._typing_target
        desktop.press_key.return_value = {"success": True, "pressed": "enter"}
        self.assertEqual(approved.execute(ToolCall("press_key", {"key": "enter"}))["success"], True)
        desktop.press_key.assert_called_once_with("enter", target_window=77)

    def test_screenshot_decline_does_not_capture(self):
        capture = Mock()
        registry = ToolRegistry(confirm_screen_upload=lambda: False, screen_capture=capture)
        with self.assertRaisesRegex(ToolError, "no screenshot was captured or sent"):
            registry.execute(ToolCall("observe_screen", {}))
        capture.assert_not_called()

    def test_screenshot_requires_approval_before_capture(self):
        capture = Mock(return_value={"success": True, "_image_png": b"fake-png"})
        registry = ToolRegistry(confirm_screen_upload=lambda: True, screen_capture=capture)
        result = registry.execute(ToolCall("observe_screen", {}))
        capture.assert_called_once_with()
        self.assertEqual(result["_image_png"], b"fake-png")

    def test_screenshot_tool_rejects_arguments(self):
        capture = Mock()
        registry = ToolRegistry(confirm_screen_upload=lambda: True, screen_capture=capture)
        with self.assertRaisesRegex(ToolError, "takes no arguments"):
            registry.execute(ToolCall("observe_screen", {"path": "private.png"}))
        capture.assert_not_called()

    @patch("aura.tool_registry.time.sleep")
    def test_agent_executes_one_tool_then_requests_text_summary(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        launcher = Mock(return_value=process)
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("open_application", {"application": "notepad"}),)),
            ModelTurn(text="Notepad opened and is running."),
        ])
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
        }
        desktop.focus_window.return_value = True
        agent = Agent(provider, ToolRegistry(launcher=launcher, desktop=desktop))
        history = [Message("user", "Open Notepad")]

        answer = agent.reply(history)

        self.assertEqual(answer, "Notepad opened and is running.")
        launcher.assert_called_once_with([r"C:\Windows\System32\notepad.exe"])
        self.assertIsNotNone(provider.calls[0][1])
        self.assertIsNone(provider.calls[1][1])
        self.assertEqual(len(provider.calls[1][0]), 1)

    @patch("aura.tool_registry.time.sleep")
    def test_agent_does_not_mark_notepad_task_done_if_model_omits_typing_tool(self, _sleep):
        process = Mock()
        process.poll.return_value = None
        process.pid = 42
        desktop = Mock(spec=DesktopController)
        desktop.find_window_for_process.return_value = {
            "handle": 420, "pid": 42, "title": "Untitled - Notepad",
        }
        desktop.focus_window.return_value = True
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("open_application", {"application": "notepad"}),)),
            ModelTurn(text="I opened Notepad and typed the requested text."),
        ])
        answer = Agent(provider, ToolRegistry(launcher=Mock(return_value=process), desktop=desktop)).reply([
            Message("user", "Open Notepad and write Hello from AURA AI.")
        ])
        self.assertIn("Notepad was opened", answer)
        self.assertIn("did not send the requested text", answer)
        desktop.type_text.assert_not_called()

    def test_agent_does_not_claim_youtube_search_when_only_homepage_opened(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {"success": True, "executed": True, "url": "https://www.youtube.com"}
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("open_url", {"url": "https://www.youtube.com"}),)),
            ModelTurn(text="I searched YouTube and found results."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([
            Message("user", "Open YouTube and search for AI videos")
        ])
        self.assertIn("did not perform the requested YouTube search", answer)

    def test_agent_does_not_claim_gmail_open_if_model_skips_navigation(self):
        provider = FakeProvider([ModelTurn(text="Gmail is open and ready.")])
        answer = Agent(provider, ToolRegistry(desktop=Mock(spec=DesktopController))).reply([
            Message("user", "Open Gmail and prepare an email")
        ])
        self.assertIn("did not open Gmail", answer)
        self.assertIn("No email was prepared or sent", answer)

    def test_agent_stops_and_asks_for_manual_focus_when_target_is_unknown(self):
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("type_text", {
                "text": "Hello", "target_application": "notepad",
            }),)),
            ModelTurn(text="This follow-up must not run."),
        ])
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 77, "pid": 6, "title": "Codex", "executable": r"C:\Apps\Codex.exe",
        }
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([Message("user", "Type Hello")])
        self.assertIn("Focus the intended window manually", answer)
        self.assertEqual(len(provider.calls), 1)
        desktop.type_text.assert_not_called()

    def test_new_agent_request_does_not_inherit_a_previous_browser_target(self):
        provider = LocalTextProvider([
            ModelTurn(tool_calls=(ToolCall("type_text", {
                "text": "later request", "target_application": "browser", "target_window": 88,
            }),)),
            ModelTurn(text="The text was entered."),
        ])
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 88, "pid": 7, "title": "Chrome", "executable": r"C:\Chrome\chrome.exe",
        }
        registry = ToolRegistry(desktop=desktop)
        registry._typing_target = {
            "application": "browser", "handle": 88, "title": "Chrome", "url": "https://mail.google.com/",
        }
        answer = Agent(provider, registry).reply([Message("user", "Type something in Notepad")])
        self.assertIn("will not type until you confirm", answer)
        desktop.type_text.assert_not_called()
        self.assertEqual(len(provider.calls), 1)

    def test_agent_does_not_claim_text_appeared_when_content_was_not_read_back(self):
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("type_text", {
                "text": "Hello", "target_application": "notepad", "target_window": 77,
            }),)),
            ModelTurn(text="I verified that Hello appeared in Notepad."),
        ])
        desktop = Mock(spec=DesktopController)
        desktop.get_foreground_window_info.return_value = {
            "handle": 77, "pid": 4, "title": "Untitled - Notepad",
            "executable": r"C:\Windows\System32\notepad.exe",
        }
        desktop.type_text.return_value = {
            "success": True, "executed": True, "verified": False,
            "typed_characters": 5,
        }
        registry = ToolRegistry(desktop=desktop, confirm_target_window=lambda _window: True)
        registry._typing_target = {
            "application": "notepad", "handle": 77, "pid": 4, "title": "Untitled - Notepad",
        }
        answer = Agent(provider, registry).reply([Message("user", "Type Hello")])
        self.assertIn("sent 5 characters", answer)
        self.assertIn("could not read the document back", answer)
        self.assertNotIn("I verified", answer)
        self.assertEqual(len(provider.calls), 1)

    def test_agent_executes_all_tool_calls_in_one_model_turn(self):
        desktop = Mock(spec=DesktopController)
        desktop.wait.side_effect = [
            {"success": True, "waited_seconds": 0.2},
            {"success": True, "waited_seconds": 0.3},
        ]
        provider = FakeProvider([
            ModelTurn(tool_calls=(
                ToolCall("wait", {"seconds": 0.2}),
                ToolCall("wait", {"seconds": 0.3}),
            )),
            ModelTurn(text="Both waits completed."),
        ])
        actions = []
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply(
            [Message("user", "Wait twice")], on_step=lambda name, args: actions.append(name)
        )
        self.assertEqual(answer, "Both waits completed.")
        self.assertEqual(actions, ["wait", "wait"])
        self.assertEqual([result["status"] for _call, result in provider.tool_results], ["executed", "executed"])
        self.assertEqual(desktop.wait.call_count, 2)

    def test_agent_marks_calls_past_limit_as_not_executed(self):
        desktop = Mock(spec=DesktopController)
        desktop.wait.return_value = {"success": True, "waited_seconds": 0.2}
        provider = FakeProvider([
            ModelTurn(tool_calls=(
                ToolCall("wait", {"seconds": 0.2}),
                ToolCall("wait", {"seconds": 0.3}),
            )),
            ModelTurn(text="Stopped at the configured action limit."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop), max_steps=1).reply([Message("user", "Wait twice")])
        self.assertEqual(answer, "Stopped at the configured action limit.")
        self.assertEqual(desktop.wait.call_count, 1)
        self.assertEqual(provider.tool_results[1][1]["status"], "blocked")
        self.assertFalse(provider.tool_results[1][1]["executed"])

    def test_agent_passes_tool_failure_to_model(self):
        desktop = Mock(spec=DesktopController)
        desktop.wait.side_effect = OSError("access denied")
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("wait", {"seconds": 0.2}),)),
            ModelTurn(text="The wait action failed with access denied."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([Message("user", "Wait")])
        self.assertEqual(provider.tool_results[0][1]["status"], "failed")
        self.assertIn("access denied", provider.tool_results[0][1]["error"])
        self.assertIn("failed", answer)

    def test_local_agent_does_not_claim_youtube_results_loaded(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {
            "success": True, "executed": True, "verified": False,
            "browser_window_identified": True, "target_window": 55,
            "url": "https://www.youtube.com/results?search_query=AI+tutorials",
        }
        desktop.get_foreground_window_info.return_value = {
            "handle": 55, "pid": 3, "title": "AI tutorials - YouTube - Chrome",
            "executable": r"C:\Chrome\chrome.exe",
        }
        provider = LocalTextProvider([
            ModelTurn(tool_calls=(ToolCall("search_youtube", {"query": "AI tutorials"}),)),
            ModelTurn(text="I verified the results loaded."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([Message("user", "Search YouTube for AI tutorials")])
        self.assertIn("could not verify that search results loaded", answer)
        self.assertEqual(len(provider.calls), 1)

    def test_local_agent_reports_gmail_auth_and_compose_as_unverified(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {
            "success": True, "executed": True, "verified": False,
            "browser_window_identified": True, "target_window": 56,
            "url": "https://mail.google.com/",
        }
        desktop.get_foreground_window_info.return_value = {
            "handle": 56, "pid": 4, "title": "Gmail - Chrome", "executable": r"C:\Chrome\chrome.exe",
        }
        provider = LocalTextProvider([
            ModelTurn(tool_calls=(ToolCall("open_gmail", {}),)),
            ModelTurn(text="Gmail is ready to compose."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([Message("user", "Open Gmail")])
        self.assertIn("cannot verify page load, sign-in, or compose readiness", answer)
        self.assertIn("No email was sent", answer)
        self.assertEqual(len(provider.calls), 1)

    def test_local_text_model_blocks_unobserved_browser_click(self):
        desktop = Mock(spec=DesktopController)
        provider = LocalTextProvider([
            ModelTurn(tool_calls=(ToolCall("mouse_click", {"x": 600, "y": 400}),)),
            ModelTurn(text="Clicked."),
        ])
        answer = Agent(provider, ToolRegistry(desktop=desktop)).reply([Message("user", "Click the Compose button")])
        self.assertIn("cannot inspect the screen", answer)
        desktop.mouse_click.assert_not_called()
        self.assertEqual(len(provider.calls), 1)

    def test_agent_executes_multistep_workflow(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {
            "success": True, "url": "https://www.youtube.com",
            "browser_window_identified": True, "target_window": 600,
        }
        desktop.get_foreground_window_info.return_value = {
            "handle": 600, "pid": 20, "title": "YouTube - Chrome", "executable": r"C:\Chrome\chrome.exe",
        }
        desktop.focus_window.return_value = True
        desktop.mouse_click.return_value = {"success": True, "clicked": [600, 140]}

        registry = ToolRegistry(desktop=desktop, confirm_sensitive_action=lambda _action: True)
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("open_url", {"url": "https://www.youtube.com"}),)),
            ModelTurn(tool_calls=(ToolCall("mouse_click", {"x": 600, "y": 140}),)),
            ModelTurn(text="Opened YouTube and clicked the search bar."),
        ])
        agent = Agent(provider, registry, max_steps=5)
        actions = []
        answer = agent.reply([Message("user", "Go to youtube")], on_step=lambda name, args: actions.append(name))

        self.assertEqual(answer, "Opened YouTube and clicked the search bar.")
        self.assertEqual(actions, ["open_url", "mouse_click"])
        desktop.open_url.assert_called_once_with("https://www.youtube.com")
        desktop.mouse_click.assert_called_once_with(600, 140, button="left", clicks=1, target_window=600)

    def test_local_ollama_executes_multistep_workflow_with_mocked_desktop(self):
        desktop = Mock(spec=DesktopController)
        desktop.open_url.return_value = {"success": True, "url": "https://www.youtube.com"}
        desktop.wait.return_value = {"success": True, "waited_seconds": 1.0}
        responses = [
            {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "open_url", "arguments": {"url": "https://www.youtube.com"}}}
            ]}},
            {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "wait", "arguments": {"seconds": 1.0}}}
            ]}},
            {"message": {"role": "assistant", "content": "YouTube opened successfully."}},
        ]

        def fake_urlopen(request, timeout):
            return BytesIO(json.dumps(responses.pop(0)).encode())

        from unittest.mock import patch
        with patch("aura.providers.urlopen", side_effect=fake_urlopen):
            provider = OllamaProvider(Settings())
            registry = ToolRegistry(desktop=desktop)
            agent = Agent(provider, registry, max_steps=4)
            actions = []
            answer = agent.reply([Message("user", "Open YouTube and tell me when it has opened")],
                                 on_step=lambda name, args: actions.append(name))

        self.assertEqual(answer, "YouTube opened successfully.")
        self.assertEqual(actions, ["open_url", "wait"])
        desktop.open_url.assert_called_once_with("https://www.youtube.com")
        desktop.wait.assert_called_once_with(1.0)
        self.assertEqual(responses, [])

    def test_agent_emergency_stop_halts_execution(self):
        desktop = Mock(spec=DesktopController)
        desktop.mouse_move.side_effect = FailSafeError("AURA Emergency Stop: Mouse moved to top-left corner.")

        registry = ToolRegistry(desktop=desktop)
        provider = FakeProvider([
            ModelTurn(tool_calls=(ToolCall("mouse_move", {"x": 100, "y": 100}),)),
            ModelTurn(text="This should not be reached."),
        ])
        agent = Agent(provider, registry, max_steps=5)
        answer = agent.reply([Message("user", "Move mouse")])

        self.assertIn("Emergency Stop", answer)

    def test_local_text_model_cannot_capture_screen(self):
        capture = Mock(return_value={"success": True, "_image_png": b"sensitive"})
        provider = LocalTextProvider([
            ModelTurn(tool_calls=(ToolCall("observe_screen", {}),)),
            ModelTurn(text="I cannot inspect the screen locally."),
        ])
        agent = Agent(provider, ToolRegistry(confirm_screen_upload=lambda: True, screen_capture=capture))
        answer = agent.reply([Message("user", "Check the screen")])
        self.assertEqual(answer, "I cannot inspect the screen locally.")
        capture.assert_not_called()


if __name__ == "__main__":
    unittest.main()
