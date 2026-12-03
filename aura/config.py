"""Configuration loading for AURA's model providers."""

from __future__ import annotations

import os
import json
import sys
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding environment variables."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def project_root() -> Path:
    """Return the editable project folder or the folder beside a packaged EXE."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"
    allow_cloud: bool = False
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-flash-latest"
    ollama_model: str = "qwen3:4b-instruct"
    ollama_url: str = "http://127.0.0.1:11434"
    request_timeout: float = 300.0
    application_aliases: dict[str, str] = field(default_factory=dict)
    tts_provider: str = "local"
    tts_voice: str = "auto"
    tts_rate: int = 165
    tts_volume: float = 1.0
    azure_speech_key: str | None = None
    azure_speech_region: str | None = None
    azure_speech_voice: str = "en-US-GuyNeural"
    wake_word_listening: bool = True
    voice_listen_seconds: float = 8.0
    voice_follow_up_seconds: float = 60.0

    @staticmethod
    def save_provider(provider: str, allow_cloud: bool, env_file: Path | None = None) -> None:
        """Persist the UI brain selection without exposing or replacing secrets."""
        if provider not in {"gemini", "ollama", "auto", "offline"}:
            raise ValueError("Unsupported provider")
        path = env_file or project_root() / ".env"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        updates = {"AURA_PROVIDER": provider, "AURA_ALLOW_CLOUD": "true" if allow_cloud else "false"}
        seen: set[str] = set()
        output: list[str] = []
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
            if key in updates:
                output.append(f"{key}={updates[key]}")
                seen.add(key)
            else:
                output.append(line)
        for key, value in updates.items():
            if key not in seen:
                output.append(f"{key}={value}")
        path.write_text("\n".join(output) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        # Resolve the project configuration from the package location so the
        # GUI works when launched from a shortcut, Start Menu, or another cwd.
        _load_dotenv(env_file or project_root() / ".env")
        provider = os.getenv("AURA_PROVIDER", "ollama").strip().lower()
        if provider not in {"gemini", "ollama", "auto", "offline"}:
            raise ValueError("AURA_PROVIDER must be gemini, ollama, auto, or offline")
        try:
            timeout = float(os.getenv("AURA_REQUEST_TIMEOUT", "300"))
        except ValueError as exc:
            raise ValueError("AURA_REQUEST_TIMEOUT must be a number") from exc
        if timeout <= 0:
            raise ValueError("AURA_REQUEST_TIMEOUT must be greater than zero")
        tts_provider = os.getenv("AURA_TTS_PROVIDER", "local").strip().lower()
        if tts_provider not in {"local", "azure", "auto"}:
            raise ValueError("AURA_TTS_PROVIDER must be local, azure, or auto")
        tts_voice = os.getenv("AURA_TTS_VOICE", "auto").strip() or "auto"
        try:
            tts_rate = int(os.getenv("AURA_TTS_RATE", "165"))
        except ValueError as exc:
            raise ValueError("AURA_TTS_RATE must be a whole number") from exc
        if not 80 <= tts_rate <= 300:
            raise ValueError("AURA_TTS_RATE must be between 80 and 300")
        try:
            tts_volume = float(os.getenv("AURA_TTS_VOLUME", "1.0"))
        except ValueError as exc:
            raise ValueError("AURA_TTS_VOLUME must be a number") from exc
        if not 0.0 <= tts_volume <= 1.0:
            raise ValueError("AURA_TTS_VOLUME must be between 0 and 1")
        wake_word_listening = os.getenv("AURA_WAKE_WORD_LISTENING", "true").lower() in {"1", "true", "yes"}
        try:
            voice_listen_seconds = float(os.getenv("AURA_VOICE_LISTEN_SECONDS", "8"))
        except ValueError as exc:
            raise ValueError("AURA_VOICE_LISTEN_SECONDS must be a number") from exc
        if not 3.0 <= voice_listen_seconds <= 30.0:
            raise ValueError("AURA_VOICE_LISTEN_SECONDS must be between 3 and 30 seconds")
        try:
            voice_follow_up_seconds = float(os.getenv("AURA_VOICE_FOLLOW_UP_SECONDS", "60"))
        except ValueError as exc:
            raise ValueError("AURA_VOICE_FOLLOW_UP_SECONDS must be a number") from exc
        if not 10.0 <= voice_follow_up_seconds <= 300.0:
            raise ValueError("AURA_VOICE_FOLLOW_UP_SECONDS must be between 10 and 300 seconds")
        raw_aliases = os.getenv("AURA_APPLICATION_ALIASES", "{}").strip()
        try:
            aliases = json.loads(raw_aliases)
        except json.JSONDecodeError as exc:
            raise ValueError("AURA_APPLICATION_ALIASES must be a JSON object of app names to paths or installed app names") from exc
        if not isinstance(aliases, dict):
            raise ValueError("AURA_APPLICATION_ALIASES must be a JSON object of app names to paths or installed app names")
        if any(
            not isinstance(alias, str) or not alias.strip() or not isinstance(target, str) or not target.strip()
            for alias, target in aliases.items()
        ):
            raise ValueError("AURA_APPLICATION_ALIASES must map non-empty application names to non-empty strings")
        return cls(
            provider=provider,
            allow_cloud=os.getenv("AURA_ALLOW_CLOUD", "false").lower() in {"1", "true", "yes"},
            gemini_api_key=os.getenv("GEMINI_API_KEY") or None,
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-flash-latest").strip(),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct").strip(),
            ollama_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            request_timeout=timeout,
            application_aliases=aliases,
            tts_provider=tts_provider,
            tts_voice=tts_voice,
            tts_rate=tts_rate,
            tts_volume=tts_volume,
            azure_speech_key=os.getenv("AZURE_SPEECH_KEY") or None,
            azure_speech_region=os.getenv("AZURE_SPEECH_REGION") or None,
            azure_speech_voice=os.getenv("AZURE_SPEECH_VOICE", "en-US-GuyNeural").strip() or "en-US-GuyNeural",
            wake_word_listening=wake_word_listening,
            voice_listen_seconds=voice_listen_seconds,
            voice_follow_up_seconds=voice_follow_up_seconds,
        )
