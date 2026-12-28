import json,re,unicodedata,os
from vosk import KaldiRecognizer
def norm(text):
    return unicodedata.normalize('NFD',text).replace('़','').replace('ँ','ं').replace('हज़ार','हजार').strip()
NUM='शून्य एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस'.split()
NUMBERS={n:i for i,n in enumerate(NUM)}
NUMBERS.update({'चालीस':40,'पचास':50,'साठ':60,'सत्तर':70,'अस्सी':80,'नब्बे':90,'छः':6,'छे':6})
units='घंटा घंटे दिन हफ्ते हफ्ता सप्ताह मिनट महीने महीना साल वर्ष माह'.split()
words='रुपये रुपए रुपया हजार हज़ार सौ ढाई डेढ़ साढ़े करीब लगभग से लेकर तक और फॉग लाइट का काम लगेगा लगेंगे समय में गारंटी वारंटी की मिलेगी मिल जायेगी मिल जाएगी है नहीं हां जी सामान समेत कुल दाम खर्च लेबर अलग साथ ठीक कर देंगे नैनो टाटा गाड़ी उपलब्ध स्टॉक ओरिजिनल कंपनी फिटिंग वायरिंग स्विच रिले बल्ब एलईडी जोड़ी सिंगल दोनों तरफ भैया कितने पैसे पड़ेंगे हो जाएगा रखते अवेलेबल'.split()
def decoder(model):
    r=KaldiRecognizer(model,8000)
    g=KaldiRecognizer(model,8000,json.dumps([' '.join(NUM+list(NUMBERS)[31:]+units+words+['पाँच','छह','हज़ार','गारन्टी']),'[unk]'],ensure_ascii=False))
    for rec in (r,g):rec.SetWords(True)
    return r,g
def recognize(model,pcm):
    out=[]
    for rec in decoder(model):
        rec.AcceptWaveform(pcm)
        out.append(json.loads(rec.FinalResult()))
    return out

# Keep open vocabulary primary. A narrow second pass can suggest a clarification,
# never establish a fact on its own.
DURATION=re.compile(r'(?<!\S)('+'|'.join(NUMBERS)+r'|डेढ|ढाई|\d+) ('+'|'.join(units)+r')(?=\s|$)')
def amount(text):
    tokens=norm(text).split()
    # range like "तीन चार हजार" or "तीन से चार हजार": uncertain, do not guess
    if re.search(r'(एक|दो|तीन|चार|पांच|छह|सात|आठ|नौ|दस) (से )?(एक|दो|तीन|चार|पांच|छह|सात|आठ|नौ|दस) हजार',norm(text)):return None
    # साढ़े तीन हजार = 3500, ढाई हजार = 2500, डेढ़ हजार = 1500
    m=re.search(r'साढे (\S+) हजार',norm(text))
    if m and NUMBERS.get(m[1]):return NUMBERS[m[1]]*1000+500
    if re.search(r'ढाई हजार',norm(text)):return 2500
    if re.search(r'डेढ हजार',norm(text)):return 1500
    if any(x in tokens for x in ('अलग','या')):return None
    values=[]
    for i,w in enumerate(tokens):
        if w not in ('हजार','सौ') or i==0:continue
        prev=tokens[i-1]
        n=NUMBERS.get(prev) or (int(prev) if prev.isdigit() else None)
        if not n:continue
        if w=='सौ' and i>=3 and tokens[i-2]=='हजार' and values:
            values[-1]+=100*n
        else:values.append(n*(1000 if w=='हजार' else 100))
    # repeated same price ("तीन हजार तीन हजार") is one value
    if values and len(set(values))==1:return values[0]
    if not values:
        for i,w in enumerate(tokens):
            if i and w in ('रुपए','रुपये','रुपया') and tokens[i-1].isdigit():return int(tokens[i-1])
    return None

def fields(text,topic):
    s=norm(text);out={}
    cost=amount(s)
    if cost:out['price']=cost
    for m in DURATION.finditer(s):
        unit=m[2]
        label='warranty' if unit in ('महीने','महीना','माह','वर्ष','साल') else 'time'
        if 'गारंटी' in s[max(0,m.start()-12):m.start()] or 'गारंटी' in s[m.end():m.end()+13] and 'दिन' not in unit:label='warranty'
        if topic=='warranty' and not re.search('लगेगा|लगेंगे|तैयार',s):label='warranty'
        out[label]=m[0]
    if re.search(r'(गारंटी|वारंटी|गारन्टी)( की| तो| कोई| भी)? नहीं|नहीं मिलेगी',s) or (topic=='warranty' and s in ('नहीं','नहीं जी','जी नहीं')):out['warranty']='नहीं'
    if topic=='time' and 'time' not in out:
        for x in ['परसों','आज शाम','कल शाम','आज','कल']:
            if x in s.split() or (' ' in x and x in s):out['time']=x;break
    return out

class Dialogue:
    def __init__(self):
        self.answers={};self.asked={};self.silent=0;self.questions=0
    def next(self,prompt,heard,hint=''):
        t=norm(heard)
        if re.search('फोन रख|गलत नंबर|गलत नम्बर|बाद में (फोन|कॉल)|मत कर|बंद करो|बिजी हूं|काम नहीं करते',t):return 'stop'
        if not t and not hint:
            self.silent+=1
            if self.silent>=2:return 'stop'
            return 'quiet'
        self.silent=0
        topic={'greeting':'price','quiet':'price','unknown':'price'}.get(prompt,prompt.split('_')[0])
        if re.search('कौन सी|कौन सा|किस (कंपनी|मॉडल|गाडी)|मॉडल क्या',t) and not self.questions:
            self.questions+=1;return 'unknown'
        extracted=fields(t,topic)
        if re.search('गलत|नहीं नहीं|सुधार',t) and not extracted:
            self.answers.pop(topic,None);return 'repair'
        self.answers.update(extracted)
        if t.endswith((' और',' लेकिन',' फिर',' उसके बाद',' मतलब',' क्योंकि')):return 'continue'
        for name in ('price','time','warranty'):
            if name in self.answers:continue
            n=self.asked.get(name,0)
            if n>=2:continue
            self.asked[name]=n+1
            if n or (name==topic and ('रुप' in t or 'हजार' in norm(hint) or 'गारंटी' in t)):return name+'_again'
            return name
        return 'bye'

def stream_decoders(model,topic):
    if os.path.isdir('/root/calling-agent/models/vosk-model-hi-0.22') and not os.environ.get('VOSK_SMALL'):
        r=KaldiRecognizer(model,8000);r.SetWords(True);return (r,)
    if topic.startswith('warranty'):
        grammar='गारंटी वारंटी की जी महीने महीना साल वर्ष एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह मिल जाएगी जायेगी है हां नहीं आप आपको मिलेगी दिन'
        return KaldiRecognizer(model,8000),KaldiRecognizer(model,8000,json.dumps([grammar,'[unk]'],ensure_ascii=False))
    return decoder(model)

class Adaptive(Dialogue):
    def __init__(self):
        super().__init__()
        self.pending=None
        self.attempted=set()
        self.reintroduced=False
    def reply(self,prompt,heard,hint):
        s=norm(heard)
        if prompt=='greeting' and not self.reintroduced and s in ('हलो','हेलो','हैलो','हां','जी','हां जी','जी बताइए'):
            self.reintroduced=True
            return 'greeting'
        if self.pending:
            topic,value=self.pending
            self.pending=None
            if re.search(r'(^| )(हां|जी हां|बिल्कुल|सही|ठीक है)( |$)',s) and not re.search('नहीं|गलत',s) and not fields(s,topic):
                self.answers[topic]=value
                return self.next(topic,'जी')
            if not s or 'नहीं' in s or 'गलत' in s:
                if not fields(s,topic).get(topic) or s in ('नहीं','नहीं जी','जी नहीं'):
                    return topic+'_again'
            prompt=topic
        topic='price' if prompt=='greeting' else prompt.split('_')[0]
        primary=fields(heard,topic)
        secondary=fields(hint,topic)
        if re.search('मत कर|फोन रख|गलत नंबर|बंद करो|बाद में|बिजी',s):
            return 'stop'
        if not s.endswith((' और',' लेकिन',' फिर',' मतलब',' क्योंकि')):
            for k in ('price','warranty'):
                v=primary.get(k) or secondary.get(k)
                if not v or k in self.attempted or k in self.answers:continue
                if k=='price' and v%1000==0 and 1<=v//1000<=12 and not re.search('साढे|ढाई|डेढ|अलग|लेबर|मजदूरी| से | तक ',s):
                    audio=NUM[v//1000]+'_हजार'
                elif k=='warranty' and v!='नहीं' and topic=='warranty' and 'नहीं' not in s:
                    audio=v.replace(' ','_')
                else:continue
                from pathlib import Path
                name='confirm_'+audio
                if (Path(__file__).parent/'female-hi'/(name+'.wav')).is_file():
                    self.pending=(k,v); self.attempted.add(k)
                    self.answers.update({a:b for a,b in primary.items() if a!=k})
                    return name
        return self.next(prompt,heard,hint)
