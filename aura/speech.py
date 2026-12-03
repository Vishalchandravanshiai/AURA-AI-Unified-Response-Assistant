"""Speech input and mandatory response delivery for AURA."""

from __future__ import annotations

import logging
import os
import queue
import shutil
import subprocess
import threading
import time
import base64
from typing import Any, Callable

import numpy as np

logger = logging.getLogger(__name__)


class SpeechError(RuntimeError):
    """Raised when audio capture or transcription fails."""


class NativeWindowsSpeaker:
    """Reliable Windows SpeechSynthesizer fallback for installed SAPI voices."""

    def speak(self, text: str) -> None:
        requested_voice = os.getenv("AURA_TTS_VOICE", "auto").strip()
        rate = int(os.getenv("AURA_TTS_RATE", "165"))
        # System.Speech uses -10..10, while AURA exposes a familiar words/min
        # range. Keep David's delivery slightly slower and more deliberate.
        sapi_rate = max(-10, min(10, round((rate - 200) / 10)))
        script = f"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.Rate = {sapi_rate}
try {{
  $requested = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{base64.b64encode(requested_voice.encode('utf-8')).decode('ascii')}'))
  if ($requested -and $requested -ne 'auto') {{
    $match = $synth.GetInstalledVoices() | Where-Object {{ $_.Enabled -and $_.VoiceInfo.Name -like "*$requested*" }} | Select-Object -First 1
    if ($match) {{ $synth.SelectVoice($match.VoiceInfo.Name) }}
  }}
  $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{base64.b64encode(text.encode('utf-8')).decode('ascii')}'))
  $synth.Speak($text)
}} finally {{ $synth.Dispose() }}
"""
        powershell = os.getenv("AURA_POWERSHELL_EXE") or shutil.which("pwsh") or "powershell"
        completed = subprocess.run(
            # Encoded/non-interactive hosts can hide the per-user Windows
            # voice catalog. The text itself remains Base64-encoded inside a
            # normal command argument, so user text is never interpolated.
            [powershell, "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise SpeechError(completed.stderr.strip() or "Windows native speech synthesis failed.")


class ResponseDelivery:
    """The single path used to show and speak every AURA response.

    Display happens first so a failed audio device never hides the response.
    Speech is queued immediately afterwards on the dedicated audio worker.
    """

    def __init__(
        self,
        speech_queue: "SpeechQueue" | Callable[[], "SpeechQueue"],
        on_delivery_failure: Callable[[Exception], None] | None = None,
    ) -> None:
        self._speech_queue = speech_queue
        self._on_delivery_failure = on_delivery_failure

    def deliver(self, text: str, display: Callable[[str], None]) -> bool:
        message = text.strip()
        if not message:
            return False
        display(message)
        queue_instance = self._speech_queue() if callable(self._speech_queue) else self._speech_queue
        if queue_instance.submit(message):
            return True
        error = SpeechError("AURA could not queue this response for speech.")
        if self._on_delivery_failure is not None:
            self._on_delivery_failure(error)
        else:
            logger.error("%s", error)
        return False


class SpeechSpeaker:
    """Windows SAPI speaker with a deep-male voice preference and safe fallback."""

    def __init__(self, engine: Any | None = None) -> None:
        self._engine = engine
        self._configured = False

    def _configure_engine(self) -> None:
        assert self._engine is not None
        requested_voice = os.getenv("AURA_TTS_VOICE", "auto").strip()
        rate = int(os.getenv("AURA_TTS_RATE", "165"))
        volume = float(os.getenv("AURA_TTS_VOLUME", "1.0"))
        self._engine.setProperty("rate", max(80, min(300, rate)))
        self._engine.setProperty("volume", max(0.0, min(1.0, volume)))
        voices = list(self._engine.getProperty("voices") or [])
        if not voices:
            self._configured = True
            return
        preferences = (
            (requested_voice,) if requested_voice.lower() != "auto"
            else ("Microsoft David", "Microsoft Mark", "Microsoft Guy", "David", "Mark", "Guy")
        )
        for preference in preferences:
            needle = preference.casefold()
            for voice in voices:
                identity = f"{getattr(voice, 'name', '')} {getattr(voice, 'id', '')}".casefold()
                if needle in identity:
                    self._engine.setProperty("voice", voice.id)
                    logger.info("Using Windows voice: %s", getattr(voice, "name", voice.id))
                    self._configured = True
                    return
        if requested_voice.lower() != "auto":
            logger.warning("Requested AURA_TTS_VOICE '%s' is not installed; using Windows default voice.", requested_voice)
        self._configured = True

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        try:
            if self._engine is None:
                import pyttsx3

                self._engine = pyttsx3.init()
            if not self._configured:
                self._configure_engine()
            # pyttsx3 engines can retain a completed command on some Windows
            # SAPI installations. Stop the previous queue explicitly so every
            # submitted response gets its own clean playback cycle.
            stop = getattr(self._engine, "stop", None)
            if callable(stop):
                stop()
            self._engine.say(text)
            self._engine.runAndWait()
            if callable(stop):
                stop()
        except Exception as exc:
            if os.name == "nt":
                try:
                    logger.warning("pyttsx3 could not start; using native Windows speech: %s", exc)
                    NativeWindowsSpeaker().speak(text)
                    return
                except Exception as fallback_exc:
                    raise SpeechError(f"Offline speech output failed: {fallback_exc}") from fallback_exc
            raise SpeechError(f"Offline speech output failed: {exc}") from exc


class AzureSpeechSpeaker:
    """Optional neural cloud voice; SpeechQueue falls back to Windows SAPI if it fails."""

    def __init__(self) -> None:
        key = os.getenv("AZURE_SPEECH_KEY")
        region = os.getenv("AZURE_SPEECH_REGION")
        if not key or not region:
            raise SpeechError("Azure TTS requires AZURE_SPEECH_KEY and AZURE_SPEECH_REGION.")
        try:
            import azure.cognitiveservices.speech as speechsdk
        except ImportError as exc:
            raise SpeechError("Azure TTS requires azure-cognitiveservices-speech to be installed.") from exc
        config = speechsdk.SpeechConfig(subscription=key, region=region)
        config.speech_synthesis_voice_name = os.getenv("AZURE_SPEECH_VOICE", "en-US-GuyNeural")
        self._speechsdk = speechsdk
        self._synthesizer = speechsdk.SpeechSynthesizer(speech_config=config)

    def speak(self, text: str) -> None:
        result = self._synthesizer.speak_text_async(text).get()
        if result.reason != self._speechsdk.ResultReason.SynthesizingAudioCompleted:
            raise SpeechError(f"Azure speech synthesis failed: {result.reason}")


class FallbackSpeaker:
    """Use cloud neural speech when configured, then preserve offline speech on failure."""

    def __init__(self, primary: Any, fallback: SpeechSpeaker | None = None) -> None:
        self._primary = primary
        self._fallback = fallback or SpeechSpeaker()

    def speak(self, text: str) -> None:
        try:
            self._primary.speak(text)
        except Exception as exc:
            logger.warning("Preferred TTS engine failed; falling back to Windows SAPI: %s", exc)
            self._fallback.speak(text)


def create_speaker() -> SpeechSpeaker | AzureSpeechSpeaker | FallbackSpeaker:
    """Create the configured voice engine without making cloud speech mandatory."""
    provider = os.getenv("AURA_TTS_PROVIDER", "local").strip().lower()
    cloud_allowed = os.getenv("AURA_ALLOW_CLOUD", "false").strip().lower() in {"1", "true", "yes"}
    wants_azure = cloud_allowed and (provider == "azure" or (
        provider == "auto" and bool(os.getenv("AZURE_SPEECH_KEY") and os.getenv("AZURE_SPEECH_REGION"))
    ))
    if provider == "azure" and not cloud_allowed:
        logger.warning("Azure TTS requested without AURA_ALLOW_CLOUD=true; using Windows SAPI.")
    if wants_azure:
        try:
            return FallbackSpeaker(AzureSpeechSpeaker())
        except SpeechError as exc:
            logger.warning("Azure TTS is unavailable; using Windows SAPI: %s", exc)
    return SpeechSpeaker()


class SpeechQueue:
    """Deliver speech through one background worker so agent actions stay responsive."""

    _STOP = object()

    def __init__(
        self,
        speaker_factory: Callable[[], Any] = create_speaker,
        on_error: Callable[[Exception], None] | None = None,
        max_pending: int = 32,
    ) -> None:
        self._queue: queue.Queue[str | object] = queue.Queue(maxsize=max_pending)
        self._speaker_factory = speaker_factory
        self._on_error = on_error
        self._last_error: Exception | None = None
        self._pending = 0
        self._pending_lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self._thread = threading.Thread(target=self._run, name="aura-speech", daemon=True)
        self._thread.start()

    def submit(self, text: str) -> bool:
        """Queue one message without waiting for playback to complete."""
        if not text.strip():
            return False
        try:
            with self._pending_lock:
                self._queue.put_nowait(text)
                self._pending += 1
                self._idle.clear()
            return True
        except queue.Full:
            self._report(SpeechError("Speech queue is full; this message was not spoken."))
            return False

    def _report(self, error: Exception) -> None:
        self._last_error = error
        if self._on_error is not None:
            try:
                self._on_error(error)
                return
            except Exception:
                logger.exception("Speech error callback failed")
        logger.error("Speech output failed: %s", error)

    def _run(self) -> None:
        speaker: SpeechSpeaker | None = None
        speaker_error: Exception | None = None
        pythoncom = None
        try:
            if __import__("os").name == "nt":
                try:
                    import pythoncom as com_runtime

                    com_runtime.CoInitialize()
                    pythoncom = com_runtime
                except ImportError:
                    pythoncom = None
            speaker = self._speaker_factory()
        except Exception as exc:
            speaker_error = SpeechError(f"Could not initialize offline speech output: {exc}")
            self._report(speaker_error)

        while True:
            text = self._queue.get()
            try:
                if text is self._STOP:
                    break
                if speaker_error is not None:
                    continue
                try:
                    assert speaker is not None
                    speaker.speak(str(text))
                except Exception as exc:
                    self._report(exc if isinstance(exc, SpeechError) else SpeechError(str(exc)))
            finally:
                self._queue.task_done()
                if text is not self._STOP:
                    with self._pending_lock:
                        self._pending = max(0, self._pending - 1)
                        if self._pending == 0:
                            self._idle.set()
        if pythoncom is not None:
            pythoncom.CoUninitialize()

    @property
    def is_idle(self) -> bool:
        """Whether all submitted speech has finished or failed."""
        return self._idle.is_set()

    @property
    def last_error(self) -> Exception | None:
        return self._last_error

    def wait_until_idle(self, timeout: float | None = None) -> bool:
        """Wait for queued playback to finish; callers can use a timeout."""
        return self._idle.wait(timeout)

    def clear(self) -> None:
        """Discard speech not yet started while allowing the current utterance to finish."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                if item is not self._STOP:
                    with self._pending_lock:
                        self._pending = max(0, self._pending - 1)
                        if self._pending == 0:
                            self._idle.set()
            finally:
                self._queue.task_done()

    def close(self, wait: bool = True) -> None:
        """Stop the worker; intended for tests and orderly shutdown."""
        try:
            self._queue.put(self._STOP, timeout=1.0)
        except queue.Full:
            self._report(SpeechError("Speech queue did not drain in time to stop."))
            return
        if wait:
            self._thread.join(timeout=3.0)


class SpeechRecognizer:
    """Manages Whisper model loading, audio capture, and local transcription."""

    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        sample_rate: int = 16000,
        input_device: int | str | None = None,
        whisper_model: Any | None = None,
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.sample_rate = sample_rate
        configured_device = os.getenv("AURA_MIC_DEVICE", "").strip()
        if input_device is None and configured_device:
            input_device = int(configured_device) if configured_device.isdigit() else configured_device
        self.input_device = input_device
        self._model = whisper_model
        self._recording_stop = threading.Event()
        self._recording_lock = threading.Lock()
        self._audio_level_callback: Callable[[float], None] | None = None

    def set_audio_level_callback(self, callback: Callable[[float], None] | None) -> None:
        """Receive normalized microphone loudness while recording."""
        self._audio_level_callback = callback

    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel

            logger.info("Loading Whisper model '%s' on %s (%s)...", self.model_size, self.device, self.compute_type)
            self._model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type)
        except Exception as exc:
            if self.device != "cpu":
                logger.warning("Failed to load Whisper on %s (%s). Falling back to CPU.", self.device, exc)
                try:
                    from faster_whisper import WhisperModel

                    self.device = "cpu"
                    self.compute_type = "int8"
                    self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
                except Exception as cpu_exc:
                    raise SpeechError(f"Could not load Whisper model even on CPU: {cpu_exc}") from cpu_exc
            else:
                raise SpeechError(f"Could not load Whisper model: {exc}") from exc
        return self._model

    def record_audio(self, duration: float = 5.0) -> np.ndarray:
        """Record audio from the microphone for the specified duration in seconds."""
        try:
            import sounddevice as sd

            total_frames = int(duration * self.sample_rate)
            streamed = self._audio_level_callback is not None
            with self._recording_lock:
                self._recording_stop.clear()
                if self._audio_level_callback is None:
                    audio = sd.rec(
                        total_frames,
                        samplerate=self.sample_rate,
                        channels=1,
                        dtype="float32",
                        device=self.input_device,
                    )
                else:
                    chunks: list[np.ndarray] = []

                    def on_audio(indata, _frames, _time_info, _status) -> None:
                        chunk = np.asarray(indata, dtype=np.float32).copy()
                        chunks.append(chunk)
                        rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
                        self._audio_level_callback(min(1.0, rms * 8.0))

                    with sd.InputStream(
                        samplerate=self.sample_rate,
                        channels=1,
                        dtype="float32",
                        device=self.input_device,
                        callback=on_audio,
                    ):
                        deadline = time.monotonic() + max(0.1, duration)
                        while time.monotonic() < deadline and not self._recording_stop.is_set():
                            time.sleep(0.02)
                    audio = np.concatenate(chunks, axis=0) if chunks else np.array([], dtype=np.float32)
            if not streamed:
                deadline = time.monotonic() + max(0.1, duration)
                while time.monotonic() < deadline and not self._recording_stop.is_set():
                    time.sleep(0.02)
            if self._recording_stop.is_set():
                sd.stop()
                return np.array([], dtype=np.float32)
            sd.wait()
            return np.squeeze(audio)
        except Exception as exc:
            raise SpeechError(f"Microphone recording failed: {exc}") from exc

    def stop_recording(self) -> None:
        """Interrupt an active recording immediately from the UI thread."""
        self._recording_stop.set()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            # The worker will still exit at its next cancellation check.
            logger.debug("Could not stop the sounddevice stream", exc_info=True)

    def transcribe(self, audio: np.ndarray) -> str:
        """Transcribe an audio buffer using the local Whisper model."""
        if audio is None or len(audio) == 0:
            return ""

        audio = self._normalize_microphone_audio(audio)
        model = self._ensure_model()
        try:
            segments, _info = model.transcribe(
                audio,
                vad_filter=True,
                beam_size=5,
                condition_on_previous_text=False,
            )
            return "".join(segment.text for segment in segments).strip()
        except Exception as exc:
            if self.device == "cpu":
                raise SpeechError(f"Transcription failed: {exc}") from exc
            logger.warning("Whisper transcription failed on %s; retrying locally on CPU: %s", self.device, exc)
            self.device = "cpu"
            self.compute_type = "int8"
            self._model = None
            try:
                model = self._ensure_model()
                segments, _info = model.transcribe(
                    audio,
                    vad_filter=True,
                    beam_size=5,
                    condition_on_previous_text=False,
                )
                return "".join(segment.text for segment in segments).strip()
            except Exception as cpu_exc:
                raise SpeechError(f"Transcription failed on GPU and CPU: {cpu_exc}") from cpu_exc

    @staticmethod
    def _normalize_microphone_audio(audio: np.ndarray) -> np.ndarray:
        """Lift quiet microphone input to a level Whisper can understand.

        Laptop microphone arrays often expose a very low amplitude through
        WASAPI/MME even when the user is speaking normally.  Keep ordinary
        recordings unchanged, but normalize genuinely quiet speech safely.
        """
        prepared = np.asarray(audio, dtype=np.float32).squeeze()
        if prepared.size == 0:
            return prepared
        peak = float(np.max(np.abs(prepared)))
        if 0.0001 < peak < 0.05:
            prepared = np.clip(prepared * (0.85 / peak), -1.0, 1.0)
        return prepared

    def listen_and_transcribe(self, duration: float = 5.0) -> str:
        """Record for the specified duration and return transcribed text."""
        audio = self.record_audio(duration=duration)
        return self.transcribe(audio)
