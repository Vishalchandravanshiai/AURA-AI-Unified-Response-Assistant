import unittest
from unittest.mock import Mock, patch

from aura.desktop import DesktopController, FailSafeError


class DesktopControllerTests(unittest.TestCase):
    def setUp(self):
        # Disable failsafe by default for general logic tests so tests don't fail
        # if the developer's mouse cursor happens to be resting at (0, 0).
        self.desktop = DesktopController(enable_failsafe=False, action_pause=0.0)

    def test_screen_size_returns_positive_dimensions(self):
        w, h = self.desktop.get_screen_size()
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)

    def test_failsafe_triggers_at_top_left_corner(self):
        controller = DesktopController(enable_failsafe=True)
        with patch.object(controller._user32, "GetCursorPos") as mock_get_pos:
            def side_effect(pt_ref):
                pt_ref._obj.x = 2
                pt_ref._obj.y = 2
                return 1

            mock_get_pos.side_effect = side_effect
            with self.assertRaises(FailSafeError):
                controller.check_failsafe(corner_margin=10)

    def test_failsafe_does_not_trigger_in_screen_center(self):
        controller = DesktopController(enable_failsafe=True)
        with patch.object(controller._user32, "GetCursorPos") as mock_get_pos:
            def side_effect(pt_ref):
                pt_ref._obj.x = 500
                pt_ref._obj.y = 400
                return 1

            mock_get_pos.side_effect = side_effect
            # Should not raise
            controller.check_failsafe(corner_margin=10)

    def test_invalid_mouse_button_raises_error(self):
        with self.assertRaises(ValueError):
            self.desktop.mouse_click(100, 100, button="unsupported_button")

    def test_press_invalid_key_raises_error(self):
        with self.assertRaises(ValueError):
            self.desktop.press_key("nonexistent_key_12345")

    def test_wait_clamps_duration(self):
        with patch("time.sleep") as mock_sleep:
            result = self.desktop.wait(25.0)
            self.assertEqual(result["waited_seconds"], 10.0)
            mock_sleep.assert_called_once_with(10.0)

            mock_sleep.reset_mock()
            result_min = self.desktop.wait(0.001)
            self.assertEqual(result_min["waited_seconds"], 0.1)
            mock_sleep.assert_called_once_with(0.1)

    def test_find_window_for_process_requires_one_unambiguous_window(self):
        with patch.object(self.desktop, "_enumerate_windows", return_value=[
            {"handle": 123, "pid": 50, "title": "Untitled - Notepad"},
            {"handle": 456, "pid": 60, "title": "Chrome"},
        ]):
            self.assertEqual(self.desktop.find_window_for_process(50)["handle"], 123)
        with patch.object(self.desktop, "_enumerate_windows", return_value=[
            {"handle": 123, "pid": 50, "title": "Document 1"},
            {"handle": 124, "pid": 50, "title": "Document 2"},
        ]):
            self.assertIsNone(self.desktop.find_window_for_process(50))

    def test_focus_window_confirms_exact_foreground_handle(self):
        with patch.object(self.desktop._user32, "IsWindow", return_value=True), \
             patch.object(self.desktop._user32, "IsWindowVisible", return_value=True), \
             patch.object(self.desktop._user32, "GetForegroundWindow", return_value=123), \
             patch.object(self.desktop._user32, "SetForegroundWindow") as set_foreground:
            self.assertTrue(self.desktop.focus_window(123))
        set_foreground.assert_called_once_with(123)

    def test_type_text_refuses_to_send_if_target_cannot_be_focused(self):
        with patch.object(self.desktop, "focus_window", return_value=False), \
             patch.object(self.desktop._user32, "SendInput") as send_input:
            result = self.desktop.type_text("do not send", 123)
        self.assertFalse(result["executed"])
        self.assertTrue(result["needs_user_action"])
        send_input.assert_not_called()

    def test_type_text_reports_input_sent_without_claiming_document_verification(self):
        with patch.object(self.desktop._user32, "GetForegroundWindow", return_value=123), \
             patch.object(self.desktop._user32, "SendInput", return_value=1), \
             patch.object(self.desktop, "focus_window", return_value=True), patch("time.sleep"):
            result = self.desktop.type_text("ok", 123)
        self.assertTrue(result["success"])
        self.assertTrue(result["executed"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["typed_characters"], 2)

    def test_type_text_stops_if_focus_changes_mid_input(self):
        with patch.object(self.desktop._user32, "GetForegroundWindow", return_value=999), \
             patch.object(self.desktop._user32, "SendInput") as send_input, \
             patch.object(self.desktop, "focus_window", return_value=True), patch("time.sleep"):
            result = self.desktop.type_text("ok", 123)
        self.assertFalse(result["success"])
        self.assertTrue(result["needs_user_action"])
        self.assertEqual(result["typed_characters"], 0)
        send_input.assert_not_called()

    def test_open_url_distinguishes_browser_window_from_page_load(self):
        with patch("aura.desktop.webbrowser.open", return_value=True) as open_browser, \
             patch.object(self.desktop, "get_foreground_window_info", return_value={
                 "handle": 123, "pid": 50, "title": "YouTube - Chrome",
                 "executable": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             }), patch("aura.desktop.time.sleep"):
            result = self.desktop.open_url("https://www.youtube.com")
        open_browser.assert_called_once_with("https://www.youtube.com")
        self.assertTrue(result["executed"])
        self.assertTrue(result["browser_window_identified"])
        self.assertFalse(result["verified"])
        self.assertFalse(result["page_load_verified"])

    def test_open_url_reports_permission_denied_without_claiming_execution(self):
        with patch("aura.desktop.webbrowser.open", side_effect=PermissionError("access denied")):
            result = self.desktop.open_url("https://mail.google.com/")
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "blocked_by_permissions")
        self.assertFalse(result["executed"])
        self.assertIn("Windows denied", result["error"])

    def test_open_url_false_return_is_not_reported_as_success(self):
        with patch("aura.desktop.webbrowser.open", return_value=False), patch("aura.desktop.time.sleep"):
            result = self.desktop.open_url("https://example.com")
        self.assertTrue(result["attempted"])
        self.assertFalse(result["executed"])
        self.assertFalse(result["success"])


if __name__ == "__main__":
    unittest.main()
