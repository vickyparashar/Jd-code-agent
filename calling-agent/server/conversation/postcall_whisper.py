"""Post-call verification with faster-whisper medium (Hindi).
Usage: postcall_whisper.py [recording.wav ...]  (default: latest recording)
Writes <name>.whisper.json next to recording. Not in live call path.
"""
import sys, wave, json, glob, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from recognition import fields

def load16k(f):
    w = wave.open(f)
    pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return np.repeat(pcm, 2) if w.getframerate() == 8000 else pcm

def main():
    files = sys.argv[1:] or [max(glob.glob('/root/calling-agent/recordings/*.wav'), key=os.path.getmtime)]
    from faster_whisper import WhisperModel
    m = WhisperModel('medium', device='cpu', compute_type='int8', cpu_threads=4)
    for f in files:
        segs, info = m.transcribe(load16k(f), language='hi', beam_size=5, vad_filter=True,
                                  initial_prompt='नैनो गाड़ी की फॉग लाइट, कीमत रुपये, फिटिंग, गारंटी, वारंटी')
        parts = [{'start': round(s.start,1), 'end': round(s.end,1), 'text': s.text.strip()} for s in segs]
        text = ' '.join(p['text'] for p in parts)
        out = {'file': os.path.basename(f), 'model': 'faster-whisper-medium-int8',
               'text': text, 'segments': parts, 'fields_hint': fields(text, 'price')}
        dest = f.rsplit('.',1)[0] + '.whisper.json'
        with open(dest, 'w') as fh: json.dump(out, fh, ensure_ascii=False, indent=2)
        print(dest); print(text[:800]); print(out['fields_hint'])

if __name__ == '__main__':
    main()
