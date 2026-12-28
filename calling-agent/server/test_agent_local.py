#!/root/code-agent-model/venv/bin/python
"""Local fake-call test: no phone, no SIP. Feeds synthesized Hindi replies
into the AudioSocket agent and checks it plays prompts + transcribes."""
import audioop, os, socket, struct, threading, time, uuid, wave
from piper import PiperVoice

BASE = os.path.dirname(os.path.abspath(__file__))
voice = PiperVoice.load(os.path.join(BASE, "models", "hi_IN-pratham-medium.onnx"))

def synth8k(text):
    chunks = list(voice.synthesize(text))
    pcm = b"".join(c.audio_int16_bytes for c in chunks)
    out, _ = audioop.ratecv(pcm, 2, 1, chunks[0].sample_rate, 8000, None)
    return out

REPLIES = ["हाँ जी, बताइए", "पाँच सौ रुपये लगेंगे", "एक घंटा लगेगा", "हाँ, छह महीने की गारंटी है"]
sock = socket.create_connection(("127.0.0.1", 9092))
sock.sendall(struct.pack(">BH", 0x01, 16) + uuid.uuid4().bytes)
received = bytearray()
stop = False
def reader():
    global stop
    while not stop:
        try:
            head = sock.recv(3)
            if len(head) < 3: break
            typ, length = struct.unpack(">BH", head)
            data = b""
            while len(data) < length:
                part = sock.recv(length - len(data))
                if not part: break
                data += part
            if typ == 0x10: received.extend(data)
            if typ == 0x00: break
        except Exception:
            break
threading.Thread(target=reader, daemon=True).start()

# greeting ~9.4s, then each prompt; reply after each
waits = [11, 5, 3, 3.5]
for reply, wait in zip(REPLIES, waits):
    time.sleep(wait)
    pcm = synth8k(reply)
    for i in range(0, len(pcm), 320):
        chunk = pcm[i:i+320].ljust(320, b"\x00")
        sock.sendall(struct.pack(">BH", 0x10, 320) + chunk)
        time.sleep(0.02)
    silence = b"\x00" * 320
    for _ in range(60):
        sock.sendall(struct.pack(">BH", 0x10, 320) + silence)
        time.sleep(0.02)
time.sleep(7)  # closing prompt
stop = True
sock.close()
print(f"agent audio received: {len(received)/16000:.1f}s")
