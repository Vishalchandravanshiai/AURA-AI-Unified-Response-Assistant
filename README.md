# AURA

AURA is a voice-first desktop assistant. Its offline voice path uses Whisper to turn microphone audio into text, Ollama to generate a response with a local language model, and Windows SAPI to read every AURA response aloud. The voice conversation does not need a cloud API.

## One-click Windows app

AURA is a native PySide6 Windows desktop application. It is not a website and does not need a browser. To build the shareable one-click app, open PowerShell in the project folder and run:

```powershell
.\build_app.ps1
```

When the build finishes, double-click `dist\AURA\AURA.exe`. Keep the `.env` file in that same `dist\AURA` folder so AURA retains your provider, microphone, and voice settings. The first voice request may still download the Whisper model if it has not already been cached on the PC.

The executable, taskbar, and AURA window use the included glowing orb icon in `assets\AURA.ico`.

The packaged version also pins its Qt runtime before startup, preventing unrelated Qt installations on Windows from being loaded instead of AURA's bundled desktop runtime.

## Jarvis-style voice output

Every response is delivered through one central response-delivery layer: AURA displays the message, then queues it for speech on a background worker. This includes normal answers, task results, confirmations, and safe error messages in both the terminal and desktop app.

By default, AURA uses the installed Windows SAPI voice engine and automatically prefers Microsoft David, Mark, or Guy when one is available. It speaks at 165 words per minute for a deeper, composed profile. This is the recommended Windows setup because it works offline and has no account or network dependency.

Configure the voice in `.env`:

```dotenv
AURA_TTS_PROVIDER=local
AURA_TTS_VOICE=auto
AURA_TTS_RATE=165
AURA_TTS_VOLUME=1.0
```

To see the exact installed Windows voice names, open **Settings → Time & language → Speech → Manage voices**. Set `AURA_TTS_VOICE` to part of an installed voice's name (for example, `Microsoft David`) to force it. If that voice is unavailable, AURA keeps speaking with Windows' default voice instead of becoming silent.

For an optional natural cloud enhancement, install Azure's SDK and configure an Azure Speech resource. Cloud speech is used only when both `AURA_TTS_PROVIDER=azure` (or `auto`) and `AURA_ALLOW_CLOUD=true` are set. If Azure is unavailable, playback automatically falls back to Windows SAPI.

```powershell
.\AURA.venv\Scripts\python.exe -m pip install azure-cognitiveservices-speech
```

```dotenv
AURA_ALLOW_CLOUD=true
AURA_TTS_PROVIDER=azure
AZURE_SPEECH_KEY=your_azure_speech_key
AZURE_SPEECH_REGION=your_azure_region
AZURE_SPEECH_VOICE=en-US-GuyNeural
```

## Offline voice setup (Windows)

1. Install [Ollama](https://ollama.com/download) and start it.
2. In a terminal, download a local chat model. The default is Qwen3 4B Instruct:

   ```powershell
   ollama pull qwen3:4b-instruct
   ```

   The model download is about 2.5 GB. Choose a smaller model if your computer has limited memory or storage, then set `OLLAMA_MODEL` in `.env` to the model you downloaded.
3. In the project folder, install AURA's Python packages into the existing Python 3.11 environment:

   ```powershell
   .\AURA.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

4. Copy `.env.example` to `.env` if you do not already have a `.env`. Set `AURA_PROVIDER=ollama` and leave `AURA_ALLOW_CLOUD=false`.
5. Start the always-listening voice conversation:

   ```powershell
   .\AURA.venv\Scripts\python.exe -m aura.app --voice
   ```

The first Whisper model load may need internet access to download its files. Let it finish once before disconnecting. Ollama must also have the chosen model downloaded already. After both model files are cached, microphone transcription, local AI responses, and speech output run on the computer. Press Ctrl+C to stop listening.

You can also start in text mode and type `/voice` to record a five-second microphone prompt. AURA reads every assistant response aloud, including responses to typed prompts. In text mode, use `/reset` to clear conversation history and `/quit` to exit.

In the PySide6 GUI, click the orb once to enter hands-free listening mode. Say “Hey AURA” or “Jarvis” followed by a command. AURA ignores unrelated speech, executes the command, speaks the response, and returns to listening automatically. Click the orb again to stop hands-free listening.

Hands-free wake-word listening now starts automatically in the desktop app. Say “Hello AURA”, “Hey AURA”, “Hello Jarvis”, or “Jarvis”, followed by your request—for example: “Hello AURA, open Notepad.” Say only the wake word and AURA replies, “At your service. What would you like me to do?” To disable always-listening mode, set `AURA_WAKE_WORD_LISTENING=false` in `.env`; the orb and Voice Mode button can still start it manually.

For the most reliable recognition on Windows, AURA uses CPU INT8 Whisper by default and automatically raises unusually quiet microphone audio before transcription. It uses the Windows default microphone unless `AURA_MIC_DEVICE` is set. Your current Realtek Microphone Array is the default input; if you later need to choose the WASAPI version explicitly, add `AURA_MIC_DEVICE=9` to `.env`.

AURA uses continuous eight-second listening windows and restarts only after each microphone capture ends. Set `AURA_VOICE_LISTEN_SECONDS` between 3 and 30 in `.env` if you prefer a longer command window.

After a successful “Hello AURA” command, AURA keeps a 60-second conversation window open. During that time, follow-up commands are sent directly without repeating the wake word. Set `AURA_VOICE_FOLLOW_UP_SECONDS` between 10 and 300 to adjust this. After it expires, say the wake word again.

## Provider settings

- `AURA_PROVIDER=ollama` uses the local Ollama server and is the default. It never falls back to a cloud model.
- `AURA_PROVIDER=auto` currently also uses local Ollama only.
- `AURA_PROVIDER=gemini` uses Gemini only when `AURA_ALLOW_CLOUD=true` and a valid `GEMINI_API_KEY` is configured.
- `AURA_PROVIDER=offline` gives a fixed setup message and does not run an AI model.

Set `OLLAMA_URL` and `OLLAMA_MODEL` in `.env` to match your Ollama setup. AURA does not download models automatically.

## Application discovery and desktop safety

AURA discovers desktop applications from Start Menu shortcuts, Windows App Paths registrations, and the built-in Notepad path. It launches only a resolved existing `.exe`; it does not search the whole disk or launch scripts, archives, or installers. If a name matches multiple applications or multiple windows, AURA asks you to choose. Shortcuts that point outside common installation folders require confirmation. Store-only applications without a supported executable shortcut may not appear.

You can add explicit aliases in `.env` using a JSON object. Values can be another installed application name or an exact executable path. For example:

```dotenv
AURA_APPLICATION_ALIASES={"my editor":"C:\\Program Files\\Editor\\Editor.exe","browser":"Google Chrome"}
```

Before typing, AURA must identify and focus the intended window and checks focus while sending input. It reads back text from supported Notepad edit controls when Windows exposes it. Other applications may report that keystrokes were sent while the resulting document state remains unverified. AURA does not repeat typing just because readback is unavailable. If focus or window identity is uncertain, it stops and asks you to focus or choose the intended window.

The screen-observation feature can send a screenshot to Gemini after confirmation; keep cloud disabled for fully offline use. Speech output runs through one background queue, and AURA tracks when queued playback finishes. The speech recognizer uses five-second recording windows; voice mode returns to idle after each recording, so click the microphone/orb again for another interaction.

`main.py` remains a standalone speech-recognition prototype. The integrated assistant is `aura.app`.
