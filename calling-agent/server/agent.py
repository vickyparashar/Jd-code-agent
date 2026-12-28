#!/root/code-agent-model/venv/bin/python
"""Calling-agent skeleton: Asterisk AudioSocket server (localhost only).

Protocol: frame = 1B type + 2B big-endian length + payload.
  0x00 hangup, 0x01 call UUID (16B), 0x10 audio (slin s16le, 8 kHz, 20 ms = 320 B)
Dialogue: scripted Hindi price-enquiry. Piper TTS prompts pre-rendered to
prompts/*.wav (8 kHz mono s16). Vosk small-Hindi streaming STT for caller
turns; energy VAD for endpointing. Records caller audio + JSON log per call.
No outbound dialling here: Asterisk originates, this only talks once answered.
"""
import audioop, json, os, socket, struct, threading, time, wave, uuid
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(BASE, "prompts")
RECORDINGS = os.path.join(BASE, "recordings")
_big = os.path.join(BASE, "models", "vosk-model-hi-0.22")
VOSK_MODEL = os.environ.get("VOSK_MODEL_PATH") or (_big if os.path.isdir(_big) else os.path.join(BASE, "models", "vosk-model-small-hi-0.22"))
HOST, PORT = "127.0.0.1", 9092
FRAME = 320  # 20 ms @ 8 kHz s16le

SCRIPT = [
    ("greeting", "नमस्ते जी। मैं विक्की जी की तरफ से बात करने वाला एक ए आई सहायक हूँ। "
                 "मुझे गाड़ी की फॉग लाइट ठीक करवाने का खर्च जानना था। क्या आप बता सकते हैं?"),
    ("price", "धन्यवाद। कुल कितने रुपये लगेंगे, सामान समेत?"),
    ("time", "और कितना समय लगेगा?"),
    ("warranty", "क्या इस पर कोई गारंटी भी मिलेगी?"),
    ("closing", "बहुत धन्यवाद जी। मैं विक्की जी को बता देता हूँ। नमस्ते।"),
]

def load_prompt(name):
    path = os.path.join(PROMPTS, name + ".wav")
    if not os.path.exists(path):
        return b""
    with wave.open(path) as w:
        assert w.getframerate() == 8000 and w.getnchannels() == 1, path
        return w.readframes(w.getnframes())

def send_audio(conn, pcm):
    for i in range(0, len(pcm), FRAME):
        chunk = pcm[i:i + FRAME].ljust(FRAME, b"\x00")
        conn.sendall(struct.pack(">BH", 0x10, len(chunk)) + chunk)
        time.sleep(0.02)  # pace at real time

def recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        part = conn.recv(n - len(buf))
        if not part:
            raise ConnectionError("closed")
        buf += part
    return buf

class Call:
    def __init__(self, conn):
        self.conn = conn
        self.id = str(uuid.uuid4())
        self.started = datetime.now(timezone.utc).isoformat()
        self.turns = []
        self.caller_pcm = bytearray()
        self.alive = True
        self.lock = threading.Lock()
        self.inbox = []          # caller audio chunks from reader thread
        self.reader = threading.Thread(target=self._read, daemon=True)

    def _read(self):
        try:
            while self.alive:
                typ, length = struct.unpack(">BH", recv_exact(self.conn, 3))
                payload = recv_exact(self.conn, length) if length else b""
                if typ == 0x00:
                    break
                if typ == 0x01 and len(payload) == 16:
                    self.id = str(uuid.UUID(bytes=payload))
                elif typ == 0x10:
                    with self.lock:
                        self.inbox.append(payload)
                        self.caller_pcm += payload
        except Exception:
            pass
        self.alive = False

    def listen_turn(self, recognizer, timeout=20.0, silence_end=0.9):
        """Collect one caller turn; return Vosk transcript (may be '')."""
        deadline = time.time() + timeout
        heard_speech = False
        last_voice = time.time()
        while self.alive and time.time() < deadline:
            with self.lock:
                chunks, self.inbox = self.inbox, []
            if not chunks:
                if heard_speech and time.time() - last_voice > silence_end:
                    break
                time.sleep(0.02)
                continue
            for chunk in chunks:
                if audioop.rms(chunk, 2) > 350:
                    heard_speech = True
                    last_voice = time.time()
                if recognizer is not None:
                    recognizer.AcceptWaveform(chunk)
            if heard_speech and time.time() - last_voice > silence_end:
                break
        if recognizer is None:
            return ""
        try:
            return json.loads(recognizer.FinalResult()).get("text", "")
        except Exception:
            return ""

    def run(self, vosk_model):
        self.reader.start()
        time.sleep(0.3)
        for name, _text in SCRIPT:
            if not self.alive:
                break
            send_audio(self.conn, load_prompt(name))
            if name == "closing":
                break
            rec = None
            if vosk_model is not None:
                from vosk import KaldiRecognizer
                rec = KaldiRecognizer(vosk_model, 8000)
            transcript = self.listen_turn(rec)
            self.turns.append({"prompt": name, "heard": transcript})
            print(f"[{self.id}] {name} -> {transcript!r}", flush=True)
        self.save()
        try:
            self.conn.sendall(struct.pack(">BH", 0x00, 0))
        except Exception:
            pass
        self.alive = False
        self.conn.close()

    def save(self):
        os.makedirs(RECORDINGS, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if self.caller_pcm:
            with wave.open(os.path.join(RECORDINGS, f"{stamp}-{self.id}.wav"), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
                w.writeframes(bytes(self.caller_pcm))
        with open(os.path.join(RECORDINGS, f"{stamp}-{self.id}.json"), "w") as f:
            json.dump({"id": self.id, "started": self.started, "turns": self.turns},
                      f, ensure_ascii=False, indent=2)

def main():
    vosk_model = None
    if os.path.isdir(VOSK_MODEL):
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        vosk_model = Model(VOSK_MODEL)
        print("Vosk Hindi model loaded:", VOSK_MODEL, flush=True)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT)); srv.listen(2)
    print(f"AudioSocket agent listening {HOST}:{PORT}", flush=True)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=Call(conn).run, args=(vosk_model,), daemon=True).start()

if __name__ == "__main__":
    main()
