#!/root/code-agent-model/venv/bin/python
"""Pre-render Hindi script prompts with Piper -> 8 kHz mono s16 WAV."""
import audioop, os, wave
from piper import PiperVoice
from agent import SCRIPT, PROMPTS

BASE = os.path.dirname(os.path.abspath(__file__))
voice = PiperVoice.load(os.path.join(BASE, "models", "hi_IN-pratham-medium.onnx"))
os.makedirs(PROMPTS, exist_ok=True)
for name, text in SCRIPT:
    chunks = list(voice.synthesize(text))
    pcm = b"".join(c.audio_int16_bytes for c in chunks)
    rate = chunks[0].sample_rate
    pcm8k, _ = audioop.ratecv(pcm, 2, 1, rate, 8000, None)
    out = os.path.join(PROMPTS, name + ".wav")
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(pcm8k)
    print(name, f"{len(pcm8k)/16000:.1f}s", out)
