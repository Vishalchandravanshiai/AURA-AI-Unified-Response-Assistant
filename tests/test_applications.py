import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aura.applications import ApplicationResolutionError, ApplicationTarget, WindowsApplicationDiscovery


class ApplicationDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Start Menu"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _exe(self, name: str) -> Path:
        path = Path(self.temp.name) / name
        path.write_bytes(b"test executable placeholder")
        return path

    def test_discovers_start_menu_shortcut_and_resolves_alias(self):
        target = self._exe("Calculator.exe")
        (self.root / "Windows Calculator.lnk").touch()
        discovery = WindowsApplicationDiscovery(
            roots=[self.root],
            aliases={"calc": "Windows Calculator"},
            shortcut_reader=lambda _path: str(target),
            registered_paths=lambda: [],
        )

        result = discovery.resolve("calc")

        self.assertEqual(result.name, "Windows Calculator")
        self.assertEqual(result.executable, str(target))
        self.assertEqual(result.source, "start_menu_external")

    def test_unknown_application_is_reported_without_searching_other_folders(self):
        discovery = WindowsApplicationDiscovery(
            roots=[self.root], shortcut_reader=lambda _path: None, registered_paths=lambda: []
        )
        with self.assertRaisesRegex(ApplicationResolutionError, "was not found"):
            discovery.resolve("Asphalt")

    def test_ambiguous_application_name_returns_choices(self):
        first = self._exe("calculator-one.exe")
        second = self._exe("calculator-two.exe")
        (self.root / "Calculator One.lnk").touch()
        (self.root / "Calculator Two.lnk").touch()
        links = {"Calculator One.lnk": first, "Calculator Two.lnk": second}
        discovery = WindowsApplicationDiscovery(
            roots=[self.root],
            shortcut_reader=lambda path: str(links[path.name]),
            registered_paths=lambda: [],
        )
        with self.assertRaises(ApplicationResolutionError) as caught:
            discovery.resolve("Calculator")
        self.assertEqual(len(caught.exception.choices), 2)

    def test_only_existing_exe_targets_are_accepted(self):
        script = Path(self.temp.name) / "unsafe.cmd"
        script.write_text("echo not executable")
        (self.root / "Unsafe.lnk").touch()
        discovery = WindowsApplicationDiscovery(
            roots=[self.root], shortcut_reader=lambda _path: str(script), registered_paths=lambda: []
        )
        with self.assertRaisesRegex(ApplicationResolutionError, "was not found"):
            discovery.resolve("Unsafe")

    def test_configured_alias_can_resolve_to_an_explicit_exe_path(self):
        target = self._exe("PrivateApp.exe")
        discovery = WindowsApplicationDiscovery(
            roots=[], aliases={"my editor": str(target)}, registered_paths=lambda: []
        )
        resolved = discovery.resolve("my editor")
        self.assertEqual(resolved.source, "configured")
        self.assertEqual(resolved.executable, str(target))

    def test_launch_uses_only_the_validated_exe_without_shortcut_arguments(self):
        target = self._exe("LaunchMe.exe")
        discovery = WindowsApplicationDiscovery(roots=[], registered_paths=lambda: [])
        app = ApplicationTarget("LaunchMe", str(target), "start_menu", "LaunchMe.lnk")
        with patch("aura.applications.subprocess.Popen", return_value=Mock()) as popen:
            discovery.launch(app)
        popen.assert_called_once_with([str(target)], close_fds=True)

    def test_reads_unicode_target_from_a_windows_shortcut_without_com_automation(self):
        target = self._exe("ShortcutTarget.exe")
        link_info = bytearray(36)
        encoded_target = (str(target) + "\0").encode("utf-16-le")
        link_info[0:4] = (36 + len(encoded_target)).to_bytes(4, "little")
        link_info[4:8] = (36).to_bytes(4, "little")
        link_info[8:12] = (1).to_bytes(4, "little")
        link_info[28:32] = (36).to_bytes(4, "little")
        link_info.extend(encoded_target)
        header = bytearray(76)
        header[0:4] = (76).to_bytes(4, "little")
        header[20:24] = (0x02).to_bytes(4, "little")
        shortcut = self.root / "ShortcutTarget.lnk"
        shortcut.write_bytes(header + link_info)

        self.assertEqual(WindowsApplicationDiscovery._read_shortcut_target(shortcut), str(target))


if __name__ == "__main__":
    unittest.main()
