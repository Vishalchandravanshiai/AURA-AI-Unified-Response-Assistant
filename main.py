from faster_whisper import WhisperModel
import sounddevice as sd
import numpy as np


# Load Whisper
print("Loading AURA's speech recognition...")

model = WhisperModel(
    "base",
    device="cuda",
    compute_type="float16"
)

print("AURA is ready!")
print("Speak something...")


# Record voice
sample_rate = 16000
duration = 5

audio = sd.rec(
    int(duration * sample_rate),
    samplerate=sample_rate,
    channels=1,
    dtype="float32"
)

sd.wait()


# Convert audio to Whisper format
audio = np.squeeze(audio)


# Transcribe
segments, info = model.transcribe(audio)

text = ""

for segment in segments:
    text += segment.text

print()
print("You said:", text.strip())