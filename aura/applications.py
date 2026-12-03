"""Safe discovery and resolution of Start Menu and registered Windows apps."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable


@dataclass(frozen=True)
class ApplicationTarget:
    name: str
    executable: str
    source: str
    shortcut: str | None = None


class ApplicationResolutionError(ValueError):
    def __init__(self, message: str, *, choices: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.choices = choices


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


class WindowsApplicationDiscovery:
    """Discover launch targets from bounded Windows app registration sources.

    The resolver only considers Start Menu shortcuts, App Paths registrations,
    the built-in Notepad executable, and paths the user explicitly configured.
    It never searches arbitrary folders or executes scripts/installer files.
    """

    def __init__(
        self,
        roots: Iterable[Path] | None = None,
        aliases: dict[str, str] | None = None,
        shortcut_reader: Callable[[Path], str | None] | None = None,
        registered_paths: Callable[[], Iterable[tuple[str, str]]] | None = None,
    ) -> None:
        if roots is None:
            roots = [
                Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            ]
        self.roots = tuple(Path(root) for root in roots if str(root))
        self.aliases = dict(aliases or {})
        self._shortcut_reader = shortcut_reader
        self._registered_paths = registered_paths or self._read_app_paths
        self._cache: list[ApplicationTarget] | None = None

    @staticmethod
    def _read_shortcut_target(shortcut: Path) -> str | None:
        try:
            data = shortcut.read_bytes()
            if len(data) < 0x4C or int.from_bytes(data[:4], "little") != 0x4C:
                return None
            flags = int.from_bytes(data[20:24], "little")
            unicode_strings = bool(flags & 0x80)
            cursor = 0x4C
            if flags & 0x01:  # HasLinkTargetIDList
                if cursor + 2 > len(data):
                    return None
                cursor += 2 + int.from_bytes(data[cursor:cursor + 2], "little")
            if flags & 0x02:  # HasLinkInfo
                if cursor + 0x1C > len(data):
                    return None
                info_size = int.from_bytes(data[cursor:cursor + 4], "little")
                header_size = int.from_bytes(data[cursor + 4:cursor + 8], "little")
                if info_size < header_size or cursor + info_size > len(data) or header_size < 0x1C:
                    return None
                local_offset = int.from_bytes(data[cursor + 16:cursor + 20], "little")
                suffix_offset = int.from_bytes(data[cursor + 24:cursor + 28], "little")
                local_unicode = int.from_bytes(data[cursor + 28:cursor + 32], "little") if header_size >= 0x24 else 0
                suffix_unicode = int.from_bytes(data[cursor + 32:cursor + 36], "little") if header_size >= 0x24 else 0

                def read_c_string(offset: int, wide: bool) -> str:
                    if not offset or offset >= info_size:
                        return ""
                    start = cursor + offset
                    if wide:
                        end = start
                        while end + 1 < cursor + info_size and data[end:end + 2] != b"\0\0":
                            end += 2
                        return data[start:end].decode("utf-16-le", errors="ignore")
                    end = data.find(b"\0", start, cursor + info_size)
                    if end < 0:
                        return ""
                    return data[start:end].decode("mbcs", errors="ignore")

                base = read_c_string(local_unicode or local_offset, bool(local_unicode))
                suffix = read_c_string(suffix_unicode or suffix_offset, bool(suffix_unicode))
                if base:
                    return str(Path(base) / suffix) if suffix else base
                cursor += info_size
            if cursor > len(data):
                return None
            # StringData follows optional LinkInfo; relative paths are accepted only if they
            # resolve to an existing executable and are therefore still validated by _safe_executable.
            relative_path: str | None = None
            working_directory: str | None = None
            for flag in (0x04, 0x08, 0x10, 0x20, 0x40):
                if not flags & flag:
                    continue
                if cursor + 2 > len(data):
                    return None
                count = int.from_bytes(data[cursor:cursor + 2], "little")
                cursor += 2
                width = 2 if unicode_strings else 1
                end = cursor + count * width
                if end > len(data):
                    return None
                value = data[cursor:end].decode("utf-16-le" if unicode_strings else "mbcs", errors="ignore")
                cursor = end
                if flag == 0x08:
                    relative_path = value
                elif flag == 0x10:
                    working_directory = value
            if relative_path:
                path = Path(relative_path)
                if not path.is_absolute() and working_directory:
                    path = Path(working_directory) / path
                return str(path)
            return None
        except Exception:
            return None

    @staticmethod
    def _read_app_paths() -> Iterable[tuple[str, str]]:
        if os.name != "nt":
            return ()
        try:
            import winreg
        except ImportError:
            return ()
        locations = (
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths"),
        )
        found: list[tuple[str, str]] = []
        for hive, path in locations:
            try:
                with winreg.OpenKey(hive, path) as parent:
                    index = 0
                    while True:
                        try:
                            key_name = winreg.EnumKey(parent, index)
                        except OSError:
                            break
                        index += 1
                        if not key_name.casefold().endswith(".exe"):
                            continue
                        try:
                            with winreg.OpenKey(parent, key_name) as item:
                                executable, _ = winreg.QueryValueEx(item, None)
                            found.append((Path(key_name).stem, str(executable)))
                        except OSError:
                            continue
            except OSError:
                continue
        return found

    @staticmethod
    def _safe_executable(value: str) -> str | None:
        path = Path(os.path.expandvars(value.strip().strip('"')))
        if path.suffix.casefold() != ".exe" or not path.is_absolute() or not path.is_file():
            return None
        return str(path.resolve())

    @staticmethod
    def _trusted_install_location(executable: str) -> bool:
        path = os.path.normcase(os.path.abspath(executable))
        roots = [
            os.environ.get("SystemRoot", r"C:\Windows"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramData", r"C:\ProgramData"),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"),
        ]
        for root in roots:
            if not root:
                continue
            try:
                if os.path.commonpath((path, os.path.normcase(os.path.abspath(root)))) == os.path.normcase(os.path.abspath(root)):
                    return True
            except ValueError:
                continue
        return False

    def discover(self) -> list[ApplicationTarget]:
        if self._cache is not None:
            return list(self._cache)
        targets: dict[str, ApplicationTarget] = {}

        def add(name: str, value: str, source: str, shortcut: str | None = None) -> None:
            executable = self._safe_executable(value)
            if not executable or not name.strip():
                return
            if source == "start_menu" and not self._trusted_install_location(executable):
                source = "start_menu_external"
            identity = os.path.normcase(executable)
            current = targets.get(identity)
            candidate = ApplicationTarget(name.strip(), executable, source, shortcut)
            if current is None or (current.source == "configured" and source != "configured"):
                targets[identity] = candidate

        for root in self.roots:
            if not root.is_dir():
                continue
            try:
                shortcuts = list(root.rglob("*.lnk"))
            except OSError:
                continue
            for shortcut in shortcuts:
                target = (
                    self._shortcut_reader(shortcut)
                    if self._shortcut_reader is not None
                    else self._read_shortcut_target(shortcut)
                )
                if target:
                    add(shortcut.stem, target, "start_menu", str(shortcut))

        for name, target in self._registered_paths():
            add(name, target, "app_paths")

        if os.name == "nt":
            system_directory = os.environ.get("SystemRoot", r"C:\Windows")
            add("Notepad", str(Path(system_directory) / "System32" / "notepad.exe"), "windows_builtin")

        for name, target in self.aliases.items():
            add(name, target, "configured")

        self._cache = sorted(targets.values(), key=lambda item: item.name.casefold())
        return list(self._cache)

    def resolve(self, requested_name: str) -> ApplicationTarget:
        query = _key(requested_name)
        if not query:
            raise ApplicationResolutionError("Application name cannot be empty.")

        targets = self.discover()
        alias_targets = {
            _key(alias): _key(value)
            for alias, value in self.aliases.items()
            if not Path(os.path.expandvars(value)).is_absolute()
        }
        normalized_query = alias_targets.get(query, query)

        exact = [target for target in targets if _key(target.name) == normalized_query]
        if not exact:
            exact = [
                target for target in targets
                if _key(Path(target.executable).stem) == normalized_query
            ]
        if not exact:
            partial = [target for target in targets if normalized_query in _key(target.name)]
            exact = partial

        unique = {os.path.normcase(item.executable): item for item in exact}
        if not unique:
            available = ", ".join(item.name for item in targets[:30]) or "none found"
            raise ApplicationResolutionError(
                f"Application '{requested_name}' was not found in Start Menu shortcuts or registered apps. "
                f"Discovered apps: {available}. Add a trusted executable through AURA_APPLICATION_ALIASES if needed."
            )
        if len(unique) > 1:
            choices = tuple(item.name for item in unique.values())
            raise ApplicationResolutionError(
                f"'{requested_name}' matches multiple installed apps: {', '.join(choices)}. Please choose one.",
                choices=choices,
            )
        return next(iter(unique.values()))

    def launch(self, target: ApplicationTarget) -> subprocess.Popen:
        """Launch a previously validated executable without shortcut arguments."""
        executable = self._safe_executable(target.executable)
        if executable is None:
            raise OSError("The registered application executable is missing or is not a safe .exe target.")
        return subprocess.Popen([executable], close_fds=True)
