"""Validated, allowlisted desktop tools."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

from aura.applications import ApplicationResolutionError, WindowsApplicationDiscovery
from aura.desktop import DesktopController, FailSafeError
from aura.providers import ToolCall

logger = logging.getLogger(__name__)


class ToolError(ValueError):
    """A tool request was invalid or could not be verified."""

    def __init__(self, message: str, *, needs_user_action: bool = False) -> None:
        super().__init__(message)
        self.needs_user_action = needs_user_action


class ToolRegistry:
    """Expose only explicitly registered actions to the model."""

    def __init__(
        self,
        launcher: Callable[[list[str]], Any] | None = None,
        confirm_screen_upload: Callable[[], bool] | None = None,
        confirm_sensitive_action: Callable[[str], bool] | None = None,
        confirm_target_window: Callable[[str], bool] | None = None,
        screen_capture: Callable[[], dict[str, Any]] | None = None,
        desktop: DesktopController | None = None,
        application_aliases: dict[str, str] | None = None,
        application_discovery: WindowsApplicationDiscovery | None = None,
    ) -> None:
        self._use_discovery_launcher = launcher is None
        self._launcher = launcher or self._launch
        self._confirm_screen_upload = confirm_screen_upload
        self._confirm_sensitive_action = confirm_sensitive_action or (lambda _action: False)
        self._confirm_target_window = confirm_target_window or (lambda _window: False)
        self._desktop = desktop or DesktopController()
        self._screen_capture = screen_capture or self._desktop.capture_screen
        self._applications = application_discovery or WindowsApplicationDiscovery(aliases=application_aliases)
        self._typing_target: dict[str, Any] | None = None

        self._definitions = [
            {
                "name": "list_applications",
                "description": "Discover supported installed Windows applications from Start Menu shortcuts and registered application paths.",
                "parameters": {"type": "OBJECT", "properties": {}, "required": []},
            },
            {
                "name": "open_application",
                "description": "Find and safely open an installed Windows application by its Start Menu or registered name. If it is ambiguous, ask the user to choose.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "application": {
                            "type": "STRING",
                            "description": "The installed application name, such as Notepad or Google Chrome.",
                        }
                    },
                    "required": ["application"],
                },
            },
            {
                "name": "observe_screen",
                "description": "Capture the primary display and view the desktop to inspect UI elements and verify actions.",
                "parameters": {"type": "OBJECT", "properties": {}, "required": []},
            },
            {
                "name": "mouse_click",
                "description": "Move cursor to pixel coordinates (x, y) on the screen and click.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "x": {"type": "INTEGER", "description": "X coordinate in screen pixels."},
                        "y": {"type": "INTEGER", "description": "Y coordinate in screen pixels."},
                        "button": {
                            "type": "STRING",
                            "description": "Mouse button: 'left', 'right', or 'double'. Defaults to 'left'.",
                            "enum": ["left", "right", "double"],
                        },
                        "clicks": {"type": "INTEGER", "description": "Number of clicks (1 or 2). Defaults to 1."},
                    },
                    "required": ["x", "y"],
                },
            },
            {
                "name": "mouse_move",
                "description": "Move the mouse cursor to (x, y) coordinates without clicking.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "x": {"type": "INTEGER", "description": "X pixel coordinate."},
                        "y": {"type": "INTEGER", "description": "Y pixel coordinate."},
                    },
                    "required": ["x", "y"],
                },
            },
            {
                "name": "mouse_scroll",
                "description": "Scroll the mouse wheel. Positive number scrolls up, negative number scrolls down.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "clicks": {"type": "INTEGER", "description": "Number of scroll clicks (e.g. 3 or -3)."},
                    },
                    "required": ["clicks"],
                },
            },
            {
                "name": "type_text",
                "description": "Type text only into a focused, identified application window. Supply target_application and, when available, target_window from open_application or open_url.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "text": {"type": "STRING", "description": "The exact text string to type."},
                        "target_application": {
                            "type": "STRING", "description": "The intended installed application name returned by open_application, or browser for an opened website.",
                        },
                        "target_window": {
                            "type": "INTEGER", "description": "The window handle returned by AURA when it opened the app, if provided.",
                        },
                    },
                    "required": ["text", "target_application"],
                },
            },
            {
                "name": "press_key",
                "description": "Press a key or key combination (e.g. 'enter', 'tab', 'escape', 'backspace', 'win+r', 'ctrl+v').",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "key": {"type": "STRING", "description": "Key or shortcut combination to press."},
                    },
                    "required": ["key"],
                },
            },
            {
                "name": "open_url",
                "description": "Open a website or link in the default browser, or in a named installed browser such as Google Chrome.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "url": {"type": "STRING", "description": "The full URL or web address to open."},
                        "browser": {
                            "type": "STRING",
                            "description": "Optional installed browser name, such as Google Chrome or Microsoft Edge.",
                        },
                    },
                    "required": ["url"],
                },
            },
            {
                "name": "search_youtube",
                "description": "Search YouTube for the exact supplied query by opening a safely URL-encoded results URL.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {"query": {"type": "STRING", "description": "Search terms to preserve exactly."}},
                    "required": ["query"],
                },
            },
            {
                "name": "open_gmail",
                "description": "Open Gmail in the default browser. This does not verify login, page load, or compose readiness, and it never sends email.",
                "parameters": {"type": "OBJECT", "properties": {}, "required": []},
            },
            {
                "name": "wait",
                "description": "Wait for a specified number of seconds to allow a webpage or app to load.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "seconds": {"type": "NUMBER", "description": "Seconds to wait (between 0.1 and 10.0)."},
                    },
                    "required": ["seconds"],
                },
            },
        ]

    @property
    def declarations(self) -> list[dict[str, Any]]:
        return self._definitions

    def begin_request(self) -> None:
        """Discard prior-turn focus intent so a new request cannot inherit a stale target."""
        self._typing_target = None

    @staticmethod
    def _validated_web_url(url: str) -> str:
        candidate = url if "://" in url else f"https://{url}"
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ToolError("Only valid HTTP or HTTPS website URLs can be opened")
        if parsed.username is not None or parsed.password is not None:
            raise ToolError("Website URLs containing usernames or passwords are not allowed")
        return parsed._replace(scheme=parsed.scheme.lower()).geturl()

    def _open_web_url(self, url: str, action: str) -> dict[str, Any]:
        result = self._desktop.open_url(self._validated_web_url(url))
        result["action"] = action
        if result.get("browser_window_identified") and result.get("target_window") is not None:
            foreground = self._desktop.get_foreground_window_info()
            if foreground and int(foreground["handle"]) == int(result["target_window"]):
                self._typing_target = {
                    "application": "browser", "url": result.get("url", url), **foreground,
                }
            else:
                self._typing_target = None
        else:
            self._typing_target = None
        return result

    def _open_specific_browser_url(self, url: str, browser: str) -> dict[str, Any]:
        """Open a URL in one resolved installed browser and remember its window."""
        validated = self._validated_web_url(url)
        try:
            target = self._applications.resolve(browser)
        except ApplicationResolutionError as exc:
            raise ToolError(str(exc), needs_user_action=bool(exc.choices)) from exc

        browser_names = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe"}
        if Path(target.executable).name.casefold() not in browser_names:
            raise ToolError(f"'{target.name}' is not a supported browser executable")
        if target.source in {"configured", "start_menu_external"} and not self._confirm_sensitive_action(
            f"launch the browser '{target.name}' from {target.executable}"
        ):
            raise ToolError("Browser launch cancelled because its executable path was not approved.", needs_user_action=True)

        try:
            before = self._desktop.get_visible_windows()
            before_handles = {int(item["handle"]) for item in before if item.get("handle") is not None}
        except Exception:
            before_handles = set()
        try:
            process = subprocess.Popen([target.executable, validated], close_fds=True)
        except (OSError, subprocess.SubprocessError) as exc:
            return {
                "action": "open_url", "url": validated, "browser": target.name,
                "success": False, "attempted": True, "executed": False, "verified": False,
                "status": "launch_failed", "error": f"Windows could not launch {target.name}: {exc}",
            }

        window = None
        if getattr(process, "pid", None):
            for attempt in range(30):
                window = self._desktop.find_window_for_process(process.pid)
                if window is not None:
                    break
                if attempt < 29:
                    time.sleep(0.1)
        if window is None:
            try:
                candidates = [
                    item for item in self._desktop.get_visible_windows()
                    if int(item.get("handle", -1)) not in before_handles
                    and os.path.normcase(item.get("executable", "")) == os.path.normcase(target.executable)
                ]
                if len(candidates) == 1:
                    window = candidates[0]
            except Exception:
                logger.debug("Could not identify the browser window", exc_info=True)

        focused = bool(window and self._desktop.focus_window(window["handle"]))
        self._typing_target = {
            "application": "browser", "application_name": target.name,
            "executable": target.executable, "url": validated, **(window or {}),
        } if focused else None
        return {
            "action": "open_url", "url": validated, "browser": target.name,
            "success": focused, "attempted": True, "executed": True,
            "window_detected": window is not None, "browser_window_identified": focused,
            "focus_verified": focused, "page_load_verified": False, "verified": focused,
            "target_window": window["handle"] if focused else None,
            "window_title": window.get("title") if focused else None,
            "status": "verified" if focused else "window_not_verified",
            "verification": "The selected browser window was identified and focused; page contents are not read back."
            if focused else "The browser process launched, but its window could not be identified safely.",
            **({} if focused else {
                "needs_user_action": True,
                "message": f"{target.name} opened, but AURA could not identify its window. Focus it manually and retry.",
            }),
        }

    def execute(self, call: ToolCall) -> dict[str, Any]:
        args = call.arguments or {}

        try:
            if call.name == "observe_screen" and args:
                raise ToolError("observe_screen takes no arguments")
            definition = next((item for item in self._definitions if item["name"] == call.name), None)
            if definition is None:
                raise ToolError(f"Tool is not registered: {call.name}")
            if not isinstance(args, dict):
                raise ToolError(f"Arguments for {call.name} must be an object")
            schema = definition["parameters"]
            properties = schema.get("properties", {})
            required = schema.get("required", [])
            missing = set(required) - set(args)
            extra = set(args) - set(properties)
            if missing:
                raise ToolError(f"Missing required arguments for {call.name}: {', '.join(sorted(missing))}")
            if extra:
                raise ToolError(f"Unknown arguments for {call.name}: {', '.join(sorted(extra))}")
            type_map = {"STRING": str, "INTEGER": int, "NUMBER": (int, float)}
            for key, value in args.items():
                expected = properties[key].get("type")
                python_type = type_map.get(expected)
                if python_type and (not isinstance(value, python_type) or
                                    (expected in {"INTEGER", "NUMBER"} and isinstance(value, bool))):
                    raise ToolError(f"Argument '{key}' for {call.name} must be {expected.lower()}")
                choices = properties[key].get("enum")
                if choices and value not in choices:
                    raise ToolError(f"Argument '{key}' for {call.name} must be one of: {', '.join(choices)}")

            if call.name == "observe_screen":
                if args:
                    raise ToolError("observe_screen takes no arguments")
                if self._confirm_screen_upload is not None and not self._confirm_screen_upload():
                    raise ToolError("Screenshot sharing was not approved; no screenshot was captured or sent")
                return self._screen_capture()

            if call.name == "list_applications":
                if args:
                    raise ToolError("list_applications takes no arguments")
                discovered = self._applications.discover()
                return {
                    "success": True, "executed": True, "verified": True,
                    "action": "list_applications", "applications": [item.name for item in discovered[:100]],
                    "count": min(len(discovered), 100),
                    "verification": "Names came from supported Start Menu and registered application sources.",
                }

            if call.name == "open_application":
                if set(args) != {"application"}:
                    raise ToolError("open_application requires exactly one argument: application")
                app = args["application"]
                if not isinstance(app, str) or not app.strip():
                    raise ToolError("An installed application name is required")
                try:
                    target_app = self._applications.resolve(app)
                except ApplicationResolutionError as exc:
                    raise ToolError(str(exc), needs_user_action=bool(exc.choices)) from exc
                if target_app.source in {"configured", "start_menu_external"} and not self._confirm_sensitive_action(
                    f"launch the application '{target_app.name}' from the unverified path {target_app.executable}"
                ):
                    raise ToolError("Launch cancelled because the application path was not approved.", needs_user_action=True)
                app_key = target_app.name.casefold()
                if self._typing_target and self._typing_target.get(
                    "application_name", self._typing_target.get("application", "")
                ).casefold() == app_key:
                    existing = self._typing_target
                    if self._desktop.focus_window(existing["handle"]):
                        return {
                            "success": True, "executed": True, "verified": True,
                            "application": target_app.name, "target_window": existing["handle"],
                            "target_application": existing.get("application", target_app.name),
                            "window_title": existing["title"], "focus_verified": True,
                            "already_open": True,
                        }
                    self._typing_target = None
                try:
                    before = self._desktop.get_visible_windows()
                    if not isinstance(before, list):
                        before = []
                except Exception:
                    before = []
                before_handles = {int(item["handle"]) for item in before}
                existing_windows = [
                    item for item in before
                    if os.path.normcase(item.get("executable") or "") == os.path.normcase(target_app.executable)
                ]
                if len(existing_windows) > 1:
                    titles = ", ".join(item.get("title") or "(untitled)" for item in existing_windows[:5])
                    return {
                        "success": False, "attempted": False, "launch_initiated": False,
                        "executed": False, "window_detected": True, "focus_verified": False,
                        "verified": False, "status": "ambiguous_windows", "action": "open_application",
                        "application": target_app.name, "executable": target_app.executable,
                        "needs_user_action": True,
                        "message": f"AURA found several {target_app.name} windows ({titles}). Choose and focus the intended one, then retry; no new window was launched.",
                    }
                if len(existing_windows) == 1:
                    window = existing_windows[0]
                    focused = self._desktop.focus_window(window["handle"])
                    if focused:
                        is_browser = Path(target_app.executable).name.casefold() in {
                            "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe"
                        }
                        self._typing_target = {
                            "application": "browser" if is_browser else target_app.name,
                            "application_name": target_app.name,
                            "executable": target_app.executable,
                            **window,
                        }
                    return {
                        "success": focused, "attempted": True, "launch_initiated": False,
                        "executed": focused, "window_detected": True, "focus_verified": focused,
                        "verified": focused, "status": "verified" if focused else "focus_blocked",
                        "action": "open_application", "application": target_app.name,
                        "target_application": self._typing_target["application"] if focused else None,
                        "executable": target_app.executable, "target_window": window["handle"],
                        "window_title": window["title"], "already_open": True,
                        **({} if focused else {
                            "needs_user_action": True,
                            "message": f"{target_app.name} is already open, but Windows did not confirm focus. Bring the intended window to the front manually; AURA did not launch another copy.",
                        }),
                    }
                try:
                    process = self._applications.launch(target_app) if self._use_discovery_launcher else self._launcher([target_app.executable])
                except (OSError, subprocess.SubprocessError) as exc:
                    return {
                        "success": False, "attempted": True, "executed": False, "verified": False,
                        "status": "blocked_by_permissions" if isinstance(exc, PermissionError) else "launch_failed",
                        "action": "open_application",
                        "application": target_app.name, "executable": target_app.executable,
                        "error": f"Windows could not launch the resolved application: {exc}",
                    }
                window = None
                if getattr(process, "pid", None):
                    for attempt in range(30):
                        window = self._desktop.find_window_for_process(process.pid)
                        if window is not None:
                            break
                        if attempt < 29:
                            time.sleep(0.1)
                if window is None:
                    try:
                        visible = self._desktop.get_visible_windows()
                        candidates = [
                            item for item in visible
                            if int(item["handle"]) not in before_handles
                            and os.path.normcase(item.get("executable", "")) == os.path.normcase(target_app.executable)
                        ]
                        if not candidates:
                            candidates = [
                                item for item in visible
                                if os.path.normcase(item.get("executable", "")) == os.path.normcase(target_app.executable)
                            ]
                        if len(candidates) == 1:
                            window = candidates[0]
                    except Exception:
                        logger.debug("Could not match a newly activated application window", exc_info=True)
                focused = bool(window and self._desktop.focus_window(window["handle"]))
                if focused:
                    is_browser = Path(target_app.executable).name.casefold() in {
                        "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe"
                    }
                    self._typing_target = {
                        "application": "browser" if is_browser else target_app.name,
                        "application_name": target_app.name,
                        "executable": target_app.executable,
                        **window,
                    }
                else:
                    self._typing_target = None
                return {
                    "success": focused, "attempted": True, "launch_initiated": True,
                    "executed": True, "window_detected": window is not None,
                    "focus_verified": focused, "verified": focused,
                    "application": target_app.name, "executable": target_app.executable,
                    "target_application": self._typing_target["application"] if focused else None,
                    "target_window": window["handle"] if focused else None,
                    "window_title": window["title"] if focused else None,
                    "focus_verified": focused,
                    "status": "verified" if focused else ("focus_blocked" if window else "window_not_verified"),
                    "verification": "A visible window belonging to the resolved installed application was focused." if focused else None,
                    **({} if focused else {
                        "needs_user_action": True,
                        "message": f"AURA initiated {target_app.name}, but could not safely identify and focus its window. Bring the intended window to the front, then retry.",
                    }),
                }

            if call.name == "mouse_click":
                x = int(args.get("x", 0))
                y = int(args.get("y", 0))
                button = str(args.get("button", "left"))
                clicks = int(args.get("clicks", 1))
                target = self._typing_target
                if target is None:
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": "AURA cannot identify the intended window for this click. Focus the correct app and retry.",
                    }
                if self._typing_target and self._typing_target.get("application") == "browser":
                    url = self._typing_target.get("url", "the current website")
                    host = (urlsplit(url).hostname or "the website").lower()
                    if host == "mail.google.com":
                        action = (
                            f"click the browser at pixel coordinates ({x}, {y}) in Gmail. This could send an email. "
                            "Review the recipient, subject, and message on screen; approve only if you intend that exact send."
                        )
                    else:
                        action = f"click the browser at pixel coordinates ({x}, {y}) on {host}; this may submit a form"
                else:
                    app_name = self._typing_target.get("application_name", self._typing_target.get("application", "the app"))
                    action = f"click {app_name} at pixel coordinates ({x}, {y}); review the target because it may commit an action"
                if not self._confirm_sensitive_action(action):
                    raise ToolError("Click cancelled because confirmation was not given", needs_user_action=True)
                if not self._desktop.focus_window(target["handle"]):
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": "AURA could not safely focus the identified window. Bring it forward and retry the click.",
                    }
                return self._desktop.mouse_click(
                    x, y, button=button, clicks=clicks, target_window=target["handle"]
                )

            if call.name == "mouse_move":
                x = int(args.get("x", 0))
                y = int(args.get("y", 0))
                return self._desktop.mouse_move(x, y)

            if call.name == "mouse_scroll":
                clicks = int(args.get("clicks", 0))
                target = self._typing_target
                if target is None or not self._desktop.focus_window(target["handle"]):
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": "AURA cannot safely identify and focus the intended window to scroll. Focus it manually and retry.",
                    }
                return self._desktop.mouse_scroll(clicks, target_window=target["handle"])

            if call.name == "type_text":
                text = str(args.get("text", ""))
                application = args.get("target_application")
                target = self._typing_target
                supplied_handle = args.get("target_window")
                foreground = self._desktop.get_foreground_window_info()

                expected_executable = None
                if target is None and application and application.casefold() != "browser":
                    try:
                        expected_executable = self._applications.resolve(application).executable
                    except ApplicationResolutionError:
                        pass
                foreground_executable = os.path.normcase(foreground.get("executable", "")) if foreground else ""
                browser_exes = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe"}
                matches_expected = bool(
                    foreground and application == "browser"
                    and Path(foreground_executable).name.casefold() in browser_exes
                ) or bool(
                    foreground and expected_executable
                    and foreground_executable == os.path.normcase(expected_executable)
                )

                if target and target.get("application", "").casefold() != str(application or "").casefold():
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": (
                            f"AURA refused to type into {application or 'an app'} because the current intended "
                            f"window is {target.get('application')}. Open or focus the requested app, then retry."
                        ),
                    }
                if target:
                    expected_handle = target["handle"]
                    if supplied_handle is not None and int(supplied_handle) != int(expected_handle):
                        return {
                            "success": False, "executed": False, "verified": False,
                            "needs_user_action": True,
                            "message": "AURA refused to type because the requested window did not match the window it opened. Focus the intended app and retry.",
                        }
                    expected_title = target.get("title", "")
                elif target is None and matches_expected and (supplied_handle is None or int(supplied_handle) == int(foreground["handle"])):
                    # Manual-focus recovery: identify the foreground process by executable before typing.
                    executable = (foreground.get("executable") or "").replace("/", "\\").rsplit("\\", 1)[-1]
                    description = (
                        f"the current foreground {application} window titled '{foreground.get('title') or '(untitled)'}' "
                        f"({executable or 'process identity unknown'})"
                    )
                    if not self._confirm_target_window(description):
                        return {
                            "success": False, "executed": False, "verified": False,
                            "needs_user_action": True,
                            "message": f"AURA will not type until you confirm that {description} is the intended target.",
                        }
                    expected_handle = int(foreground["handle"])
                    expected_title = foreground.get("title", "")
                    self._typing_target = {
                        "application": application, "handle": expected_handle,
                        "pid": foreground.get("pid"), "title": expected_title,
                        **({"executable": expected_executable} if expected_executable else {}),
                    **({"url": target.get("url")} if target and target.get("url") else {}),
                    }
                else:
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": f"AURA could not confirm a {application or 'target'} window is in front. Focus the intended window manually, then ask AURA to retry typing.",
                    }

                if application == "browser":
                    target_url = (target or {}).get("url", "the current website")
                    host = (urlsplit(target_url).hostname or "the website").lower()
                    if host == "mail.google.com":
                        action = (
                            f"enter {len(text)} characters into a Gmail field. Select the intended field manually, "
                            "and review the recipient and draft on screen. This enters text but does not send the email."
                        )
                    else:
                        action = f"enter {len(text)} characters on {host}; this transmits text to that website"
                    if not self._confirm_sensitive_action(action):
                        raise ToolError("Browser text entry cancelled because confirmation was not given", needs_user_action=True)
                result = self._desktop.type_text(text, int(expected_handle))
                target_executable = (target or {}).get("executable") or expected_executable or ""
                if result.get("executed") and Path(target_executable).name.casefold() == "notepad.exe":
                    document = self._desktop.read_window_text(int(expected_handle))
                    document = document if isinstance(document, str) else None
                    result["verified"] = bool(document is not None and text in document)
                    result["document_readback_available"] = document is not None
                    result["verification"] = (
                        "The requested text was read back from the identified Notepad document."
                        if result["verified"] else
                        "Windows accepted the keystrokes, but Notepad document text could not be read back."
                    )
                return {
                    **result,
                    "window_title": expected_title,
                    "target_application": application,
                }

            if call.name == "press_key":
                key = str(args.get("key", ""))
                normalized_key = key.strip().lower().replace(" ", "")
                target = self._typing_target
                if target is None:
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": "AURA cannot identify the intended window for this key press. Focus the correct app and retry.",
                    }
                if normalized_key in {"enter", "return", "ctrl+enter", "control+enter", "delete", "del", "shift+delete"}:
                    if not self._confirm_sensitive_action(f"press {key} in {target.get('window_title', 'the foreground window')}; this could submit a form"):
                        raise ToolError(f"Action cancelled because confirmation was not given for key: {key}", needs_user_action=True)
                if not self._desktop.focus_window(target["handle"]):
                    return {
                        "success": False, "executed": False, "verified": False,
                        "needs_user_action": True,
                        "message": "AURA could not safely focus the identified window. Bring it forward and retry the key press.",
                    }
                return self._desktop.press_key(key, target_window=target["handle"])

            if call.name == "open_url":
                url = str(args.get("url", ""))
                browser = str(args.get("browser", "")).strip()
                if browser:
                    return self._open_specific_browser_url(url, browser)
                return self._open_web_url(url, "open_url")

            if call.name == "search_youtube":
                query = args.get("query", "")
                if not query.strip():
                    raise ToolError("YouTube search terms cannot be empty")
                if len(query) > 500:
                    raise ToolError("YouTube search terms are too long (maximum 500 characters)")
                url = "https://www.youtube.com/results?" + urlencode({"search_query": query})
                result = self._open_web_url(url, "search_youtube")
                result.update({
                    "query": query,
                    "page_load_verified": False,
                    "results_verified": False,
                })
                return result

            if call.name == "open_gmail":
                result = self._open_web_url("https://mail.google.com/", "open_gmail")
                result.update({
                    "authentication_state": "unknown",
                    "compose_state": "not_checked",
                    "email_sent": False,
                })
                return result

            if call.name == "wait":
                seconds = float(args.get("seconds", 1.0))
                return self._desktop.wait(seconds)

            raise ToolError(f"Tool is not registered: {call.name}")

        except ToolError:
            raise
        except FailSafeError as exc:
            raise ToolError(f"Fail-Safe Triggered: {exc}") from exc
        except (ValueError, TypeError) as exc:
            raise ToolError(f"Invalid tool arguments for {call.name}: {exc}") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise ToolError(f"Tool execution failed for {call.name}: {exc}") from exc

    @staticmethod
    def _launch(command: list[str]) -> subprocess.Popen[bytes]:
        return subprocess.Popen(command, close_fds=True)
