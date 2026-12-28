"""Adaptive Hindi AudioSocket handler. Reuse installed agent transport and recording."""
from pathlib import Path
import sys,time,struct,threading,json,audioop,wave,collections,os
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
import agent
from recognition import stream_decoders,norm
from responses import LocalDialogue
from local_model import classify
def prompt(name):
    with wave.open(str(BASE/'female-hi'/(name+'.wav'))) as w:
        assert (w.getframerate(),w.getnchannels(),w.getsampwidth())==(8000,1,2)
        return w.readframes(w.getnframes())
class Floor:
    def __init__(self):
        self.history=collections.deque(maxlen=12)
        self.last=-100.;self.started=False
    def put(self,t,level):
        self.history.append((t,level))
        if sum(v>340 and t-ts<.55 for ts,v in self.history)>=11:
            self.started=True
        if self.started and level>180:self.last=t
    def ready(self,t,partial=''):
        pause=2.6 if norm(partial).endswith((' और',' लेकिन',' मतलब',' फिर',' क्योंकि',' उसके बाद',' तो',' कि')) else 1.6
        return self.started and t-self.last>=pause

class Interactive(agent.Call):
    def __init__(self,conn):
        super().__init__(conn)
        self.dialogue=LocalDialogue()
        self.floor=Floor()
    def _read(self):
        try:
            while self.alive:
                kind,n=struct.unpack('>BH',agent.recv_exact(self.conn,3))
                payload=agent.recv_exact(self.conn,n) if n else b''
                if kind==0:break
                if kind==1 and n==16:self.id=str(agent.uuid.UUID(bytes=payload))
                if kind==16 and n%2==0:
                    with self.lock:
                        self.caller_pcm+=payload
                        for i in range(0,n,320):
                            b=payload[i:i+320];t=time.monotonic()
                            self.floor.put(t,audioop.rms(b,2))
                            self.inbox.append((t,b))
        except (OSError,ConnectionError):pass
        finally:self.alive=False
    def speak(self,name):
        pcm=prompt(name);t0=time.monotonic()
        for i in range(0,len(pcm),320):
            if not self.alive:return False
            if self.floor.started and time.monotonic()-t0>0.9:return False
            self.conn.sendall(b'\x10\x01\x40'+pcm[i:i+320].ljust(320,b'\0'))
            time.sleep(.02)
        return True
    def listen(self,model,name):
        dec=stream_decoders(model,"warranty" if name=="cover" else name)
        begin=time.monotonic();partial=''
        while self.alive:
            now=time.monotonic()
            with self.lock:
                if not self.floor.started:
                    self.inbox=[p for p in self.inbox if now-p[0]<.45]
                    if now-begin>(21 if name=='wait' else 10):return '',''
                    chunks=[]
                else:
                    chunks,self.inbox=self.inbox,[]
            if chunks:
                audio=b''.join(p[1] for p in chunks)
                for r in dec:r.AcceptWaveform(audio)
            if self.floor.started and now-self.floor.last>1.25:
                partial=json.loads(dec[0].PartialResult()).get('partial','')
                if self.floor.ready(time.monotonic(),partial):
                    with self.lock:
                        if not self.floor.ready(time.monotonic(),partial):continue
                        self.floor=Floor();self.inbox=[]
                    break
            time.sleep(.02)
        out=tuple(json.loads(r.FinalResult()).get('text','').replace('[unk]','').strip() for r in dec)
        return out if len(out)>1 else (out[0],out[0])
    def run(self,model):
        self.reader.start();time.sleep(.3)
        name='greeting'
        try:
            for _ in range(12):
                if not self.alive:break
                complete=self.speak(name)
                if complete and name in ('stop','bye','later','noquote','unavailable'):break
                heard,hint=self.listen(model,name)
                if not self.alive:break
                nxt=self.dialogue.reply(name,heard,hint)
                if not complete and name in ('greeting','price','time','warranty','howlong','cover') and self.dialogue.repeats.get(name,0)<1 and not self.dialogue.answers.get({'greeting':'available','howlong':'time','cover':'warranty'}.get(name,name)):
                    self.dialogue.repeats[name]=self.dialogue.repeats.get(name,0)+1
                    nxt=name
                elif heard.strip() and nxt in ("howlong","cover","time","warranty","extra","inspect","model","side","price") and complete:
                    self.ack_i=getattr(self,'ack_i',0)+1
                    self.speak(("ack_achha","ack_hmm","ack_samajh")[self.ack_i%3])
                self.turns.append(dict(prompt=name,heard=heard,interrupted=not complete,
                                       understood=dict(self.dialogue.answers),unconfirmed={k:v for k,v in self.dialogue.unconfirmed.items() if k not in self.dialogue.answers},next_prompt=nxt,dialogue_intent=self.dialogue.intent))
                name=nxt
        except (OSError,ConnectionError):pass
        finally:
            self.alive=False
            try:self.conn.sendall(b'\0\0\0')
            except OSError:pass
            self.conn.close()
            self.save()
if __name__=='__main__':
    os.umask(0o077)
    threading.Thread(target=classify,args=('नमस्ते',12),daemon=True).start()
    agent.Call=Interactive
    agent.main()
