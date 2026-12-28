from pathlib import Path
import re,json,time,threading,logging
from recognition import Adaptive,norm,fields
from local_model import classify
LINES={
'model':'गाड़ी का मॉडल अभी मेरे पास नहीं है। मोटा मोटा कितना खर्च मानें?',
'inspect':'जी, समझ गया। देखने के बाद ही पक्का बता पाएँगे। फिर भी कोई अंदाज़ा मिल सकता है?',
'who':'मैं विक्की जी का ए आई सहायक हूँ। उनकी गाड़ी की फॉग लाइट के बारे में पूछ रहा हूँ।',
'wait':'जी, मैं लाइन पर हूँ।',
'side':'किस तरफ की है, ये अभी पता नहीं। एक लाइट का हिसाब बता दीजिए।',
'extra':'अच्छा, तो सब मिलाकर कुल कितना पड़ेगा?',
'location':'जगह की जानकारी मेरे पास नहीं है। अभी सिर्फ़ खर्च का अंदाज़ा चाहिए।',
'later':'जी ठीक है, मैं विक्की जी को बता दूँगा। धन्यवाद।',
'howlong':'ठीक है। अगर गाड़ी सुबह दें, तो काम कब तक हो जाएगा?',
'cover':'समझ गया। इस पर गारंटी भी देते हैं क्या?',
'noquote':'ठीक है जी, मैं उन्हें बता दूँगा कि पहले गाड़ी दिखानी पड़ेगी। धन्यवाद।',
}
def render():
    import audioop,wave,onnxruntime as ort
    from piper_tts import PiperVoice
    from piper_tts.config import PiperConfig
    base=Path(__file__).resolve().parent
    path=str(base.parent/'models/hi_IN-pratham-medium.onnx')
    cfg=ort.SessionOptions();cfg.intra_op_num_threads=2;cfg.inter_op_num_threads=1
    v=PiperVoice(ort.InferenceSession(path,cfg),PiperConfig.from_dict(json.load(open(path+'.json'))))
    for name,text in LINES.items():
        chunks=list(v.synthesize(text))
        pcm=audioop.ratecv(b''.join(c.audio_int16_bytes for c in chunks),2,1,chunks[0].sample_rate,8000,None)[0]
        with wave.open(str(base/'audio'/(name+'.wav')),'wb') as w:
            w.setparams((1,2,8000,0,'NONE',''));w.writeframes(pcm)
class LocalDialogue(Adaptive):
    def __init__(self):
        super().__init__();self.unconfirmed={};self.used=set();self.intent='';self.last_question='greeting';self.repeats={}
    def reply(self,prompt,heard,hint):
        s=norm(heard);self.intent='rules'
        topic={'howlong':'time','cover':'warranty','model':'price','extra':'price','inspect':'price','side':'price','location':'price','who':'price'}.get(prompt,prompt)
        if topic in ('wait','continue'):topic=self.last_question
        if topic in ('time','price','warranty','greeting','price_again','time_again','warranty_again'):self.last_question=topic
        if prompt=='greeting' and s:
            if re.search(r'नहीं (है|मिलेगी|मिलेगा|रखते|मिलती)|नही (है|मिलेगी)|स्टॉक नहीं|खत्म|नोट अवेलेबल|अवेलेबल नहीं|नहीं मिल पाएगी',s) and not re.search(r'हजार|सौ|रुप',s):
                self.answers['available']='नहीं';return 'unavailable'
            if re.search(r'(हां|हाँ|जी हां|मिल जाएगी|मिल जाएगा|मिल जायेगी|है जी|उपलब्ध|मिल जाएगी जी|है भैया|रखते हैं)',s) and not re.search(r'नहीं',s):
                self.answers['available']='हां'
        if re.search('मत कर|फोन रख|गलत नंबर|बंद करो|बाद में|बिजी|व्यस्त',s):return 'later'
        if re.search('रुक|इंतजार|देखता हूं|चेक कर|पता करके',s):
            return 'wait'
        if re.search('मजदूरी|लेबर|सामान',s) and 'अलग' in s:
            return 'extra'
        if re.search(r'(एक|दो|तीन|चार|पांच|छह|सात|आठ|नौ|दस) (हजार )?(रुपए )?(से लेकर|से|तक|और) (एक|दो|तीन|चार|पांच|छह|सात|आठ|नौ|दस) हजार( रुपए)?( तक)?',s) and 'range' not in self.used:
            self.used.add('range');self.unconfirmed['price_range']=s;return 'range'
        if self.pending and not s:
            # Keep an uncertain value separate. Do not force another answer.
            key,value=self.pending
            self.pending=None
            self.asked[key]=2
            self.unconfirmed[key]=value
            return self.next(key,'जी')
        if s and not self.pending and not fields(s,topic) and not (topic.startswith('warranty') and (fields(hint,topic).get('warranty') or re.search('गारंटी|वारंटी|गारन्टी',s))):
            label=classify(heard,1.45)
            self.intent=label
            if 'कहां से' in s:label='E'
            elif label=='D' and not re.search('नंबर|नम्बर|बाद|समय नहीं|कॉल|फोन|काम नहीं|फुर्सत',s):label='A'
            if label=='offline' and re.search('कौन सी गाडी|मॉडल',s):label='B'
            if label=='offline' and re.search('गाडी.*लानी|गाडी.*देख',s):label='C'
            if label=='G' and not re.search('ठहर|होल्ड|मिनट|सेकंड|पूछ कर|देख कर',s):label='A'
            if label=='D':return 'later'
            if label=='F' and 'repeat' not in self.used:
                self.used.add('repeat');return self.last_question
            key={'B':'model','C':'inspect','E':'who','G':'wait','H':'side','I':'extra','J':'location'}.get(label)
            if key=='inspect' and key in self.used:return 'noquote'
            if key and key not in self.used:
                self.used.add(key);return key
        nxt=super().reply(topic,heard,hint)
        if nxt=='time' and 'price' in self.answers:return 'howlong'
        if nxt=='warranty' and 'time' in self.answers:return 'cover'
        return nxt
if __name__=='__main__':render()
