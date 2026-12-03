# AURA — AI Unified Response Assistant

AURA is a Windows desktop AI assistant that combines natural-language conversation, voice input, speech output, and controlled computer automation in one modern PySide6 application.

It can understand requests such as:

> “Hey AURA, open Notepad and type my meeting notes.”

AURA plans the request, uses only its registered tools, reports progress, and verifies actions whenever Windows makes verification possible.

## Highlights

- Voice-first interaction with local Whisper transcription.
- Continuous wake-word mode for “Hello AURA”, “Hey AURA”, “Hello Jarvis”, and “Jarvis”.
- Local AI mode through Ollama.
- Explicit opt-in cloud mode through Google Gemini.
- Windows speech output for every assistant response.
- Multi-step task execution with tool results passed back to the model.
- Installed Windows application discovery from Start Menu shortcuts and registered application paths.
- Safe launching of applications such as Notepad, Chrome, Edge, and other supported installed programs.
- Target-window tracking before typing or pressing keys.
- Website opening, browser selection, URL-safe YouTube search, and Gmail opening.
- Optional screen observation with confirmation before a screenshot is shared with Gemini.
- Fail-safe desktop controls, confirmation dialogs, and structured error messages.
- Premium black-and-silver PySide6 interface with an animated AURA orb.

## Safety and privacy

AURA is designed to keep computer actions visible to the user:

- Cloud access is disabled by default.
- Local Ollama and cloud Gemini are separate modes; AURA does not silently switch between them.
- API keys are read from the local `.env` file and are never meant to be committed.
- Screenshot sharing requires confirmation.
- Browser typing, clicks, form-like key presses, and unverified application paths require confirmation.
- AURA refuses to type when it cannot identify the intended foreground window.
- Gmail can be opened, but AURA does not send email automatically.
- The desktop fail-safe stops automation when the configured safety condition is triggered.

## Requirements

- Windows 10 or Windows 11
- Python 3.11 or newer
- A working microphone for voice input
- Ollama for local AI mode, or a Gemini API key for cloud mode
- Windows Speech/SAPI voice for offline speech output

## Installation

```powershell
git clone https://github.com/Vishalchandravanshiai/AURA-AI-Unified-Response-Assistant.git
cd AURA-AI-Unified-Response-Assistant
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Never commit `.env`. It is ignored by Git.

## Local mode with Ollama

Install Ollama, start it, and download the configured model:

```powershell
ollama pull qwen3:4b-instruct
```

Use these settings for a fully local assistant:

```dotenv
AURA_PROVIDER=ollama
AURA_ALLOW_CLOUD=false
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:4b-instruct
```

Ollama must be running before AURA starts. AURA reports a provider error if the selected local service is unavailable.

## Cloud mode with Gemini

To use Gemini, add a valid Google AI Studio key to `.env` and explicitly enable cloud access:

```dotenv
AURA_PROVIDER=gemini
AURA_ALLOW_CLOUD=true
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-flash-latest
```

Cloud mode is selected only when `AURA_PROVIDER=gemini` and `AURA_ALLOW_CLOUD=true`. Do not share your `.env` file publicly.

## Run AURA

Launch the graphical assistant:

```powershell
python -m aura.ui_app
```

Launch the graphical assistant and explicitly start voice mode:

```powershell
python -m aura.ui_app --voice
```

Launch the terminal assistant:

```powershell
python -m aura.app
```

The PySide6 interface is the main application. The terminal entry point is useful for testing the assistant without the full GUI.

## Voice settings

The default voice configuration is local Windows speech output:

```dotenv
AURA_TTS_PROVIDER=local
AURA_TTS_VOICE=auto
AURA_TTS_RATE=165
AURA_TTS_VOLUME=1.0
AURA_WAKE_WORD_LISTENING=true
AURA_VOICE_LISTEN_SECONDS=8
AURA_VOICE_FOLLOW_UP_SECONDS=60
```

Click the central orb to start or stop hands-free listening. When wake-word listening is enabled, AURA listens locally for a supported wake word and then transcribes the request. After a successful command, follow-up requests can be spoken without repeating the wake word during the configured follow-up window.

For an optional Azure neural voice, install its package and configure the Azure key, region, and voice in `.env`. Cloud access must also be explicitly enabled.

## Desktop actions

AURA exposes an allowlisted tool layer rather than giving the model unrestricted shell access. Registered actions include:

- Discover and open installed Windows applications.
- Observe the screen after user approval.
- Move, click, and scroll the mouse.
- Type into an identified target window.
- Press safe keyboard keys and shortcuts.
- Open a website in the default browser or a selected browser.
- Search YouTube using an encoded query.
- Open Gmail without sending messages.
- Wait for an application or website to load.

If an application is not discovered automatically, add a trusted alias in `.env`:

```dotenv
AURA_APPLICATION_ALIASES={"my editor":"C:\\Program Files\\Editor\\Editor.exe","browser":"Google Chrome"}
```

Only add paths you trust.

## Project structure

```text
AURA/
├── aura/
│   ├── agent.py              # Multi-step reasoning and tool orchestration
│   ├── app.py                # Terminal assistant entry point
│   ├── applications.py       # Installed Windows application discovery
│   ├── config.py             # Environment settings and validation
│   ├── desktop.py            # Windows focus, keyboard, mouse, and screen control
│   ├── providers.py          # Ollama, Gemini, and offline providers
│   ├── speech.py             # Whisper input and queued speech output
│   ├── tool_registry.py      # Validated computer-use tools
│   └── ui/                   # PySide6 window, theme, workers, and orb
├── assets/                   # AURA icon and orb artwork
├── tests/                    # Unit and integration tests
├── main.py                  # Standalone speech prototype
├── requirements.txt
├── requirements-build.txt
├── build_app.ps1             # Windows packaging script
└── .env.example              # Safe configuration template
```

## Testing

```powershell
python -m pytest -q
```

The tests cover provider selection, configuration validation, speech delivery, application discovery, desktop safety checks, agent tools, and UI behavior.

## Build a Windows application

```powershell
.\build_app.ps1
```

The packaged application is created under `dist\AURA`. Keep the required configuration beside the executable and review the generated build before distributing it.

## Limitations

- Browser page contents are not generally read back after opening a URL.
- Verification depends on what Windows exposes for the target application. Notepad text can be read back in supported cases; other applications may only confirm that keystrokes were sent.
- Store-only applications without a supported executable shortcut may not be discoverable.
- Whisper may download its model the first time it is used.
- AURA is a desktop automation project, not a general-purpose unrestricted shell agent.

## License

Add the project license before distributing AURA publicly. Until a license is added, the repository should be treated as source-available rather than automatically open source.

## Author

Vishal Chandravanshi
