"""General desktop control layer for Windows (Hands & Eyes for AURA).

Provides OS-level mouse, keyboard, and screen perception primitives with
built-in fail-safes without requiring third-party GUI automation packages.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import time
from typing import Any
import webbrowser

logger = logging.getLogger(__name__)

# Win32 Constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000

# Virtual Key Mapping
VK_MAPPINGS: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "escape": 0x1B,
    "esc": 0x1B,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "ctrl": 0x11,
    "control": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,
    "windows": 0x5B,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

# Win32 Structures
class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class FailSafeError(RuntimeError):
    """Raised when the emergency stop / fail-safe condition is met."""


class DesktopController:
    """Simulates mouse, keyboard, and screen capture on Windows."""

    def __init__(self, enable_failsafe: bool = True, action_pause: float = 0.05) -> None:
        self.enable_failsafe = enable_failsafe
        self.action_pause = action_pause
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetWindowTextLengthW.restype = ctypes.c_int
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.IsWindow.restype = wintypes.BOOL
        self._user32.IsWindowVisible.restype = wintypes.BOOL
        self._user32.SetForegroundWindow.restype = wintypes.BOOL
        self._user32.ShowWindow.restype = wintypes.BOOL
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    @staticmethod
    def _window_title(user32: Any, hwnd: int) -> str:
        length = int(user32.GetWindowTextLengthW(hwnd))
        buffer = ctypes.create_unicode_buffer(max(2, length + 1))
        user32.GetWindowTextW(hwnd, buffer, len(buffer))
        return buffer.value.strip()

    def _process_path(self, pid: int) -> str | None:
        process = self._kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not self._kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
                return None
            return buffer.value
        finally:
            self._kernel32.CloseHandle(process)

    def _enumerate_windows(self) -> list[dict[str, Any]]:
        """Return visible top-level windows with their owning process and title."""
        found: list[dict[str, Any]] = []
        callback_type = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

        def visit(hwnd: int, _lparam: int) -> bool:
            if not self._user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            title = self._window_title(self._user32, hwnd)
            if title:
                found.append({"handle": int(hwnd), "pid": int(pid.value), "title": title})
            return True

        callback = callback_type(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
        self._user32.EnumWindows(callback, 0)
        return found

    def find_window_for_process(self, pid: int) -> dict[str, Any] | None:
        """Identify one unambiguous visible window owned by a launched process."""
        matches = [window for window in self._enumerate_windows() if window["pid"] == int(pid)]
        return matches[0] if len(matches) == 1 else None

    def get_visible_windows(self) -> list[dict[str, Any]]:
        """Return visible titled windows with their owning executable paths."""
        windows = self._enumerate_windows()
        for window in windows:
            window["executable"] = self._process_path(window["pid"])
        return windows

    def read_window_text(self, hwnd: int) -> str | None:
        """Best-effort readback of editable child controls in a known target window."""
        if not self._user32.IsWindow(int(hwnd)):
            return None
        found: list[str] = []
        callback_type = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

        def visit(child: int, _lparam: int) -> bool:
            class_name = ctypes.create_unicode_buffer(256)
            if not self._user32.GetClassNameW(child, class_name, len(class_name)):
                return True
            normalized_class = class_name.value.casefold()
            if "edit" not in normalized_class and "document" not in normalized_class:
                return True
            length = max(0, min(int(self._user32.GetWindowTextLengthW(child)), 100_000))
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                self._user32.GetWindowTextW(child, buffer, len(buffer))
                if buffer.value:
                    found.append(buffer.value)
            return True

        callback = callback_type(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
        self._user32.EnumChildWindows(int(hwnd), callback, 0)
        return "\n".join(found) if found else None

    def get_foreground_window_info(self) -> dict[str, Any] | None:
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return {
            "handle": int(hwnd),
            "pid": int(pid.value),
            "title": self._window_title(self._user32, hwnd),
            "executable": self._process_path(int(pid.value)),
        }

    def focus_window(self, hwnd: int) -> bool:
        """Restore and focus a known window, confirming it became foreground."""
        hwnd = int(hwnd)
        if not self._user32.IsWindow(hwnd) or not self._user32.IsWindowVisible(hwnd):
            return False
        self._user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        self._user32.SetForegroundWindow(hwnd)
        if self.action_pause > 0:
            time.sleep(self.action_pause)
        return int(self._user32.GetForegroundWindow() or 0) == hwnd

    def check_failsafe(self, corner_margin: int = 10) -> None:
        """Check if the user slammed the cursor into the top-left corner."""
        if not self.enable_failsafe:
            return
        pt = POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        if pt.x <= corner_margin and pt.y <= corner_margin:
            raise FailSafeError("AURA Emergency Stop: Mouse moved to top-left screen corner.")

    def get_screen_size(self) -> tuple[int, int]:
        """Return (width, height) of the primary display in pixels."""
        width = int(self._user32.GetSystemMetrics(0))
        height = int(self._user32.GetSystemMetrics(1))
        return width, height

    def get_cursor_position(self) -> tuple[int, int]:
        """Return (x, y) coordinates of the current mouse cursor."""
        pt = POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def mouse_move(self, x: int, y: int) -> dict[str, Any]:
        """Move cursor to the specified screen coordinates."""
        self.check_failsafe()
        width, height = self.get_screen_size()
        target_x = max(0, min(x, width - 1))
        target_y = max(0, min(y, height - 1))
        self._user32.SetCursorPos(target_x, target_y)
        if self.action_pause > 0:
            time.sleep(self.action_pause)
        return {"success": True, "x": target_x, "y": target_y}

    def mouse_click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
        target_window: int | None = None,
    ) -> dict[str, Any]:
        """Move cursor to (x, y) and click the specified mouse button."""
        if target_window is not None and not self.focus_window(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "AURA could not safely focus the click target window.",
            }
        self.mouse_move(x, y)
        self.check_failsafe()
        if target_window is not None and int(self._user32.GetForegroundWindow() or 0) != int(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "Window focus changed before the click; no click was sent.",
            }

        btn = button.strip().lower()
        if btn not in {"left", "right", "middle", "double"}:
            raise ValueError(f"Unsupported mouse button: '{button}'")

        if btn == "double":
            btn = "left"
            clicks = 2

        down_flag, up_flag = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }[btn]

        for _ in range(clicks):
            self.check_failsafe()
            self._user32.mouse_event(down_flag, 0, 0, 0, 0)
            time.sleep(0.02)
            self._user32.mouse_event(up_flag, 0, 0, 0, 0)
            if clicks > 1:
                time.sleep(0.05)

        if self.action_pause > 0:
            time.sleep(self.action_pause)

        return {
            "success": True, "executed": True, "verified": False,
            "clicked": [x, y], "button": btn, "clicks": clicks,
            "target_window": int(target_window) if target_window is not None else None,
            "verification": "Windows received the click; the resulting page or control state was not read back.",
        }

    def mouse_scroll(self, clicks: int, target_window: int | None = None) -> dict[str, Any]:
        """Scroll mouse wheel (positive for scroll up, negative for scroll down)."""
        if target_window is not None and not self.focus_window(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "AURA could not safely focus the scroll target window.",
            }
        self.check_failsafe()
        if target_window is not None and int(self._user32.GetForegroundWindow() or 0) != int(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "Window focus changed before scrolling; no scroll was sent.",
            }
        wheel_delta = clicks * 120
        self._user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)
        if self.action_pause > 0:
            time.sleep(self.action_pause)
        return {
            "success": True, "executed": True, "verified": False,
            "scrolled": clicks,
            "target_window": int(target_window) if target_window is not None else None,
            "verification": "Windows received the scroll; resulting page state was not read back.",
        }

    def type_text(self, text: str, target_window: int) -> dict[str, Any]:
        """Type only after the explicitly selected window is confirmed foreground."""
        self.check_failsafe()
        if not self.focus_window(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "AURA could not safely focus the intended window. Focus it manually, then retry.",
            }
        if not text:
            return {
                "success": False, "executed": False, "verified": False,
                "error": "No text was supplied; no keyboard input was sent.",
            }
        sent_characters = 0
        for char in text:
            self.check_failsafe()
            if int(self._user32.GetForegroundWindow() or 0) != int(target_window):
                return {
                    "success": False, "executed": sent_characters > 0, "verified": False,
                    "typed_characters": sent_characters, "needs_user_action": True,
                    "error": "Focus changed while typing; AURA stopped sending keystrokes.",
                }
            code = ord(char)

            inp_down = INPUT(type=INPUT_KEYBOARD)
            inp_down.union.ki = KEYBDINPUT(
                wVk=0,
                wScan=code,
                dwFlags=KEYEVENTF_UNICODE,
                time=0,
                dwExtraInfo=0,
            )
            inp_up = INPUT(type=INPUT_KEYBOARD)
            inp_up.union.ki = KEYBDINPUT(
                wVk=0,
                wScan=code,
                dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            )

            down_sent = self._user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
            up_sent = self._user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))
            if down_sent != 1 or up_sent != 1:
                return {
                    "success": False, "executed": sent_characters > 0, "verified": False,
                    "typed_characters": sent_characters, "needs_user_action": True,
                    "error": "Windows did not accept all keyboard input; AURA stopped typing.",
                }
            sent_characters += 1
            time.sleep(0.01)

        if self.action_pause > 0:
            time.sleep(self.action_pause)
        still_focused = int(self._user32.GetForegroundWindow() or 0) == int(target_window)
        return {
            "success": still_focused,
            "executed": sent_characters > 0,
            "verified": False,
            "typed_characters": sent_characters,
            "target_window": int(target_window),
            "focus_verified_after_input": still_focused,
            "verification": "Keystrokes were accepted by Windows; document contents were not read back.",
            **({"needs_user_action": True, "error": "Focus changed after typing; document contents may be incomplete."}
               if not still_focused else {}),
        }

    def press_key(self, key: str, target_window: int | None = None) -> dict[str, Any]:
        """Press a key or shortcut combination (e.g., 'enter', 'win+r', 'ctrl+c')."""
        self.check_failsafe()
        if target_window is not None and not self.focus_window(target_window):
            return {
                "success": False, "executed": False, "verified": False,
                "needs_user_action": True,
                "error": "AURA could not safely focus the key press target window.",
            }
        parts = [k.strip().lower() for k in key.split("+") if k.strip()]
        if not parts:
            raise ValueError("No key specified to press.")

        vk_codes: list[int] = []
        for part in parts:
            if part in VK_MAPPINGS:
                vk_codes.append(VK_MAPPINGS[part])
            elif len(part) == 1 and (part.isalnum() or part in "-=[]\\;',./`"):
                vk_codes.append(ord(part.upper()))
            else:
                raise ValueError(f"Unknown key: '{part}'")

        # Press modifiers / keys down in order
        for vk in vk_codes:
            if target_window is not None and int(self._user32.GetForegroundWindow() or 0) != int(target_window):
                return {
                    "success": False, "executed": False, "verified": False,
                    "needs_user_action": True,
                    "error": "Window focus changed before the key press; AURA stopped.",
                }
            self._user32.keybd_event(vk, 0, 0, 0)
            time.sleep(0.01)

        # Release in reverse order
        for vk in reversed(vk_codes):
            self._user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.01)

        if self.action_pause > 0:
            time.sleep(self.action_pause)
        still_focused = target_window is None or int(self._user32.GetForegroundWindow() or 0) == int(target_window)
        return {
            "success": still_focused, "executed": True, "verified": False,
            "pressed": key,
            "target_window": int(target_window) if target_window is not None else None,
            "focus_verified_after_input": still_focused,
            **({"needs_user_action": True, "error": "Focus changed after the key press; its outcome is uncertain."}
               if not still_focused else {}),
        }

    def open_url(self, url: str) -> dict[str, Any]:
        """Open a website or URL in the default system browser."""
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        try:
            opened = webbrowser.open(url)
        except PermissionError as exc:
            return {
                "action": "open_url", "success": False, "attempted": True,
                "executed": False, "verified": False, "status": "blocked_by_permissions",
                "url": url, "error": f"Windows denied the browser launch: {exc}",
                "next_step": "Open the URL manually in your browser, then ask AURA to continue.",
            }
        except OSError as exc:
            return {
                "action": "open_url", "success": False, "attempted": True,
                "executed": False, "verified": False, "status": "failed",
                "url": url, "error": f"The default browser could not be launched: {exc}",
                "next_step": "Check the Windows default-browser setting and try again.",
            }
        # Give browser a short moment to spawn/foreground
        time.sleep(1.0)
        foreground = self.get_foreground_window_info()
        executable = os.path.basename(foreground["executable"] or "").lower() if foreground else ""
        is_browser = executable in {
            "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe",
        }
        return {
            "action": "open_url",
            "success": bool(opened),
            "attempted": True,
            "executed": bool(opened),
            "verified": False,
            "status": "executed" if opened else "failed",
            "url": url,
            "target_window": foreground["handle"] if opened and is_browser else None,
            "window_title": foreground["title"] if opened and is_browser else None,
            "browser_window_identified": bool(opened and is_browser),
            "focus_verified": bool(opened and is_browser),
            "page_load_verified": False,
            "verification": "The foreground process is a supported browser; page contents and authentication were not read back."
            if opened and is_browser else "The browser window or foreground process could not be identified.",
            **({} if opened else {
                "error": "Windows did not confirm that the URL was opened in the default browser.",
                "next_step": "Check your default browser and open the URL manually.",
            }),
        }

    def capture_screen(self) -> dict[str, Any]:
        """Capture the primary display and return dimensions with PNG bytes."""
        import mss
        import mss.tools

        with mss.MSS() as screen:
            monitor = screen.monitors[1]
            screenshot = screen.grab(monitor)
            image_bytes = mss.tools.to_png(screenshot.rgb, screenshot.size)

        return {
            "success": True,
            "monitor": "primary",
            "width": screenshot.width,
            "height": screenshot.height,
            "_image_png": image_bytes,
        }

    def wait(self, seconds: float) -> dict[str, Any]:
        """Pause execution to allow UI or page elements to load."""
        capped = max(0.1, min(float(seconds), 10.0))
        time.sleep(capped)
        return {"success": True, "waited_seconds": capped}
