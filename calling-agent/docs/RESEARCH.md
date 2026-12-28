# Calling Agent Research — Galaxy A30s (SM-A307FN, Android 11, Exynos 7904) + Hostinger server

Date: 27 Dec 2026. Goal: outbound cellular calls from Jio SIM in a rooted spare phone at home
(charging + WiFi, screen off), agent talks Hindi to callee (e.g. dealers, price enquiry),
records/transcribes, reports summary. Clean digital audio even if room is noisy.
Server: Hostinger Linux, 4 CPU / 15 GB RAM / no GPU, local 7B LLM via llama.cpp
(OpenAI-compatible, localhost).

## TL;DR — best path

**Do not build the Android gateway from scratch. Use `pulpoff/gsm2sip`** (MIT, 219 stars,
95 forks, 182 commits, created Feb 2026, actively developed — v1.4.20 current at research
time): https://github.com/pulpoff/gsm2sip

It is exactly this project: a rooted Android phone with a local SIM acts as a SIP↔GSM
gateway. Outbound: server sends SIP INVITE (number in Request-URI or `X-GSM-Forward`
header) → phone dials over cellular → audio bridged back over SIP/RTP (G.722 wideband
16 kHz default, G.711 optional). Inbound and SMS-over-SIP also supported. Audio never
goes through speaker/mic on supported devices — agent is injected digitally into the
modem/DSP uplink, caller captured digitally from downlink, handset stays silent.
Ships as a Magisk module (APK installed as privileged system app + permissions + root
audio tools tinymix/tinycap). Prebuilt APK + module in GitHub releases; build needs JDK 17+.

**The catch:** A30s is not a listed supported device. But the closest possible sibling is:
**Samsung Galaxy A10 (SM-A105FN), Exynos 7884, stock Android 11** — two-way outbound audio
verified (added in v1.4.19, contributor PR #51), using Samsung's `CALLFWD` audio route for
injection + `VOICE_DOWNLINK` for capture. A30s = Exynos 7904, same Samsung audio-stack
generation, same stock Android 11 / One UI 3.1 era. Plausibly the A10 profile works or
needs a small `DeviceProfile` adaptation. This must be tested on the actual device
(see test plan). The repo ships `tools/check-device.sh` to vet a phone (audio-policy
check needs no root; HAL/mixer checks need Magisk superuser for Apps+ADB).

Server side: run **Asterisk** (PJSIP; note gsm2sip's worked example uses chan_sip, removed
in Asterisk 21 — use PJSIP endpoint) on the Hostinger box, phone registers as a SIP
client over home WiFi → internet. Agent service attaches to Asterisk via **AudioSocket**
(simplest: TCP, framed slin PCM, 20 ms frames) or ARI externalMedia (RTP). AudioSocket
recommended for v1.

Fallbacks if A30s audio path fails: (1) Bluetooth HFP to a local Linux box/laptop at home
(phone = AG, Linux = HF headset role, PipeWire/oFono) then relay to server;
(2) wired headset-jack loopback into a USB sound card on a home machine;
(3) acoustic speaker/mic in a quiet corner (last resort, breaks noise requirement);
(4) buy a known-supported cheap Qualcomm phone (e.g. Poco X3 NFC = reference device)
or use a paid telephony API (Plivo ~₹0.38/min India) and skip the SIM requirement.

---

## 1. Rooted call-audio capture + injection on Android

### How capture works (and why root/priv-app is mandatory)
- `AudioRecord` sources `VOICE_UPLINK` (2), `VOICE_DOWNLINK` (3), `VOICE_CALL` (4) are
  restricted to system/privileged apps since Android 9; third-party apps get silence or
  errors. With Magisk, installing the app as a priv-app via module + granting
  `CAPTURE_AUDIO_OUTPUT` in `privapp-permissions` XML unlocks them — *if the vendor HAL
  actually routes voice audio to a capture path*. That last part is device/vendor-image
  dependent and is the whole ballgame.
- Samsung stock dialer on A30s (India CSC) has built-in call recording, which proves the
  HAL can capture both sides somehow — encouraging, but Samsung's own app may use a
  proprietary path not exposed via `VOICE_CALL`.

### Existing recorders (capture only — none inject)
| Project | URL | Notes |
|---|---|---|
| BCR (Basic Call Recorder), chenxiaolong | https://github.com/chenxiaolong/BCR | ~3,000 stars, GPL-3.0, very active (updated Dec 2026). Magisk/KernelSU module, Android 9+, records `VOICE_CALL` PCM. Explicit non-features: no workarounds for devices without `VOICE_CALL` support; stereo uplink/downlink separation only known on newer Pixels. README: "BCR never outputs audio of any kind to the call audio stream." Useful as a **capture test** and as reference code for priv-app permissions/InCallService handling. |
| Axet's Call Recorder | https://gitlab.com/axet/android-call-recorder (F-Droid: com.github.axet.callrecorder) | Older FOSS recorder; Magisk modules install it as system app for `CAPTURE_AUDIO_OUTPUT`: https://github.com/di72nn/callrecorder-axet , https://github.com/KiralyCraft/callrecorder-axet (latter archived Aug 2023, author moved to BCR). |
| SKVALEX Call Recorder | Play Store (closed source) | Long-standing root recorder with Magisk add-on; not useful as codebase. |

### Injection (playing TTS into uplink) — the hard direction
There is **no public Android API** to inject audio into a cellular call uplink.
`AudioTrack` with `USAGE_VOICE_COMMUNICATION` / `STREAM_VOICE_CALL` normally plays to
earpiece/speaker, not into modem TX. Working approaches are all vendor-specific:

- **Qualcomm (best supported):** `incall_music` mixer → `Telephony Tx`. Set HAL parameter
  `incall_music_enabled=true` via `AudioManager.setParameters()` after an `AudioTrack`
  (USAGE_MEDIA → STREAM_MUSIC, deep-buffer/MultiMedia1) starts; the HAL mixes it into
  voice TX. Capture via `VOICE_DOWNLINK` / `VOC_REC_*` mixers. Gotcha: HAL gates in-call
  recording on `voice_is_call_state_active()`; on LineageOS the flag is never set, so
  gsm2sip announces the call itself (`vsid=<hex>;call_state=2`) before opening
  `AudioRecord`. Also seen in RishabhDotIn/Voice-Mail-AOSP (11 stars,
  https://github.com/RishabhDotIn/Voice-Mail-AOSP) using Qualcomm PAL
  `PAL_STREAM_VOICE_CALL_MUSIC` on Snapdragon 8s Gen 3 — Qualcomm-only, Android 14+.
- **Samsung Exynos:** varies wildly by generation.
  - Galaxy S10e (Exynos 9820, LineageOS): HAL has *no* telephony path at all (no
    `TELEPHONY_TX`, no `incall_rec` usecases in `audio.primary.universal9820.so`).
    gsm2sip now drives the **ABOX DSP directly** via mixer controls (agent into RDMA8→SIFS2
    replacing mic at voice-processor inputs `ABOX NSRC0/1`, downlink tapped at
    `ABOX NSRC5`→WDMA6), plus a custom kernel module `abox_pos.ko` because stock kernel
    PCMs time out. Working on LineageOS 23.2. Impressive but very device-specific.
  - **Galaxy A10 (Exynos 7884, stock Android 11): injection via Samsung `CALLFWD` audio
    route, capture via `VOICE_DOWNLINK`** — two-way outbound verified on stock firmware
    `A105FNXXS8CVH1`. Profile waits for Samsung to confirm route before opening capture
    (route-change during capture could crash Samsung audio service in an earlier build);
    media volume controls injected-speech gain, so profile raises/restores it.
    Incoming calls and other A10 variants/firmware untested. **This is the template for
    A30s (Exynos 7904, stock Android 11).**
- **MediaTek (MT6735/6753):** HAL hands `USAGE_VOICE_COMMUNICATION`/`STREAM_VOICE_CALL`
  playback to modem background-sound player; fix gains/mutes via HAL params
  (`Set_BGS_UL_Mute=0` etc.); capture `VOICE_DOWNLINK` 16 kHz.
- **Google Tensor (Pixel 7):** `incall playback` → Telephony Tx injection; capture by
  root `tinycap` on AoC telephony-rx PCM because AudioRecord routes return zeros.

Takeaway: injection+capture is a per-device-profile engineering task. gsm2sip already
encodes profiles for 4 chip families (Qualcomm, Exynos, MediaTek, Tensor) and ~10
devices; adding/adapting an A30s profile is far less work than a from-scratch app.

### ALSA/tinymix approach
Root shell tools (`tinymix`, `tinycap`, `tinyplay`) can read/write codec/DSP mixer
controls and capture/play raw PCM devices directly, bypassing AudioFlinger policy.
gsm2sip's Magisk module ships these. On Exynos, ABOX controls are the lever (see S10e).
Useful for probing the A30s: dump `tinymix` controls during a call, look for CALLFWD /
voice / ABOX routing controls, compare with A10 profile expectations.

## 2. "Android phone as GSM/SIP gateway" projects

| Project | URL | Verdict |
|---|---|---|
| **gsm2sip** (pulpoff) | https://github.com/pulpoff/gsm2sip | **The one.** MIT, 219★/95 forks, active. Rooted phone + SIM ↔ any SIP server; inbound/outbound/SMS/DTMF; digital audio both ways on supported devices; Magisk module install; prebuilt releases; `tools/check-device.sh` vetting script; worked Asterisk example in README; also a Linux daemon variant (gsm2sipd for Mobian). Designed exactly for "AI agent on SIP server talks through local SIM". |
| chan_dongle | Asterisk channel driver for Huawei USB 3G dongles | Dead end here: needs specific USB modem dongles, 2G/3G voice — Jio is VoLTE-only (no 2G/3G fallback), so dongle voice won't work on Jio at all. Same applies to most cheap GSM gateway boxes (2G/3G). |
| Linphone / baresip / Sipdroid | SIP clients | They are SIP *endpoints*, not cellular bridges. A SIP client on the phone cannot bridge a cellular call's audio to SIP without the same HAL injection/capture tricks above. Not a shortcut. |
| Asterisk / FreeSWITCH | server PBX | Right server-side half. Asterisk + AudioSocket/ARI is the recommended agent attachment (below). FreeSWITCH `mod_audio_stream`/event socket also possible but Asterisk path is documented by gsm2sip. |

Important India/Jio specifics:
- Jio voice is **VoLTE only**. The phone must register VoLTE and calls go through IMS;
  gsm2sip dials via Android Telecom, so VoLTE is fine in principle (Pixel 7 / OnePlus 6T
  profiles verified over VoLTE). Confirm A30s shows VoLTE on Jio and a normal manual
  call works before anything else.
- One SIM = one call at a time. 10 dealers = sequential calls, fine for this use case.
- Agent must truthfully identify as AI calling on Vicky's behalf; keep to genuine
  enquiries (TRAI/DND rules target promotional bulk calling).

## 3. Architecture options ranked

### (a) gsm2sip on A30s + Asterisk + agent service on Hostinger — RECOMMENDED
- Phone: Magisk module (priv-app), default phone app = gsm2sip, SIP account pointing to
  Asterisk on server, own number set. Screen off, charging, WiFi. Starts at
  `LOCKED_BOOT_COMPLETED` (v1.4.19+), so it survives reboot without unlock.
- Server: Asterisk (PJSIP endpoint for gateway; dialplan context for outbound via
  gateway; inbound SIM calls routed to agent or voicemail-style handler).
- Agent service (Python): attaches per-call via AudioSocket (TCP, slin PCM 8/16 kHz,
  20 ms frames, paced output — do not dump TTS faster than real time) or ARI
  externalMedia RTP (G.722). AudioSocket is simpler; ARI gives more call control.
  Note chan_sip removed in Asterisk 21 → use PJSIP; open SIP 5060 + RTP range in
  firewall, strong SIP credentials, consider TLS/SRTP or WireGuard tunnel from home
  (phone on home WiFi → server is over public internet; NAT: gsm2sip handles
  registration/STUN, Asterisk needs `rewrite_contact`/rport handling or tunnel.
  A WireGuard tunnel home↔server is the cleanest and also secures SIP credentials.)
- Risks: A30s profile unproven (main risk); Samsung audio service crash on route
  changes (A10 profile already mitigates); injected-audio gain via media volume;
  VoLTE codec (AMR-WB/EVS) transcoding to G.722 in Asterisk is fine.

### (b) Custom Android app from scratch (Telecom/InCallService + AudioRecord/AudioTrack)
- Same HAL problems as (a) but you re-derive everything gsm2sip already solved:
  priv-app permissions, audio concurrency props (`voice.voip.conc.disabled=false`,
  `voice.record.conc.disabled=false`), call-state announcement, route timing, gain,
  SIP stack, RTP, DTMF, reconnection, boot start. Only justified if gsm2sip's A10
  profile can't be adapted and its codebase can't be forked (it can — MIT). **Fork
  gsm2sip and add an A30s DeviceProfile instead.**

### (c) Bluetooth HFP gateway to a home Linux box
- Phone = HFP Audio Gateway (AG), Linux box/laptop at home = Hands-Free (HF) unit,
  i.e. PC pretends to be a car kit. Stack: BlueZ (pairing/RFCOMM/SCO) + oFono
  `hfp_hf` plugin (call control: dial/answer/hangup/DTMF via D-Bus
  `org.ofono.VoiceCallManager`) + PipeWire (`bluez5.hfphsp-backend = ofono`) for SCO
  audio; or PipeWire native HFP backend (audio + minimal AT subset, telephony D-Bus
  in PipeWire 1.4+). Then relay audio home→Hostinger (WebSocket/RTP) for the agent.
- Pros: no root, no HAL dependence, works on any phone, digital audio (SCO CVSD 8 kHz
  or mSBC 16 kHz wideband if both ends support), room-noise immune.
- Cons: needs an always-on Linux machine with Bluetooth at home next to the phone
  (laptop/Raspberry Pi); SCO stability/adapter quirks are a known swamp (nodes appear
  only when SCO activates; phone must route audio to BT; oFono/PipeWire config fiddly);
  extra relay hop; phone must stay in BT range. Good **fallback** if (a) fails and a
  Pi/laptop can live beside the phone.

### (d) Wired headset-jack loopback
- A30s has 3.5 mm jack. CTIA headset plug: phone's headphone-out (downlink) → USB sound
  card line-in on home machine; sound card out → phone's mic-in (uplink), with proper
  attenuation/impedance (mic bias voltage, ~ -40 dB pad) and echo handling.
- Pros: dead simple, no root, digital-ish (analog but wired, noise-immune), works
  regardless of HAL. Cons: needs home machine + USB sound card + DIY cable; analog
  levels/hum/echo tuning; phone thinks headset attached (fine); call control still
  needs app/ADB automation to dial/hang up. Viable fallback, uglier than (c).

### (e) SIP/VoIP instead of cellular (Plivo/Twilio/Exotel)
- Easiest engineering, no phone at all, but calls don't come from Vicky's Jio number,
  per-minute cost (Plivo India ~₹0.38/min call leg per earlier research), KYC/number
  provisioning. Keep as plan C / for scale.

### (f) Acoustic speaker+mic
- Rejected: fails the noise requirement; only as emergency demo.

## 4. Speech pipeline on the Hostinger server (4 CPU, no GPU)

Design principle: **don't make the 7B LLM improvise every turn.** Dealer price enquiry
is a scripted dialogue: greeting + AI disclosure → question → listen → follow-ups
(price, time, warranty, availability) → thanks/bye. Pre-render fixed prompts with TTS,
use LLM for understanding/extracting answers and for the final summary, keep live
turns short. This cuts latency and hallucination risk massively.

### STT (Hindi, telephony audio 8–16 kHz)
| Option | Latency on 4-core CPU | Quality | Notes |
|---|---|---|---|
| Vosk Hindi (`vosk-model-hi-0.22`, ~1.5 GB; small-hi-0.22 ~42 MB) | Streaming partials, final ~0.3–0.9 s after end of speech | Moderate; small model weak on names/numbers | Best latency; truly streaming; offline. Good for turn detection + rough transcript, verify numbers with confirmation question. |
| faster-whisper `small` int8 | ~2.2–3.1 s per utterance (benchmarks on 2018 4-core i5: 3.1 s Hindi; another: 3.2–4.1 s at 4 threads) | Hindi word match ~69% on long synthetic sentences; usable | Whisper always encodes 30 s window → near-constant cost. `base` is unusable for Hindi (writes Urdu script/garbage). |
| faster-whisper `large-v3-turbo` int8 | ~12.8 s/turn CPU | Hindi ~92% word match | Too slow live; great for **post-call** re-transcription of recording. |
| IndicWhisper (AI4Bharat, MIT) | Whisper-large class → slow on CPU | Best Hindi WER (Vistaar avg 13.6 vs Google 23.9) | Post-call transcript/summary stage, not live turns. |
| whisper.cpp | Similar to faster-whisper, GGML quantized | Same models | Alternative runtime; faster-whisper (CTranslate2) generally faster on CPU. |

Recommended: **Vosk Hindi streaming live** (partials + endpointing assist) **+ faster-whisper
small or large-v3-turbo post-call** on the saved recording for the report. If Vosk
accuracy disappoints on real dealer audio, live path = faster-whisper small and accept
~3 s STT per turn with filler phrases ("जी, एक सेकंड…").

### TTS (Hindi)
| Option | Latency | Quality | Notes |
|---|---|---|---|
| **Piper** `hi_IN-pratham-medium` (also priyamvada, rohan) | First audio ≤0.17 s, RTF ~0.06 (≈16× real time), 0.4 GB RAM on 2018 4-core i5 | Clear, intelligible; Hindi long-sentence word match 83% at 8 kHz; Hinglish weaker (53%) | **Recommended.** Offline, MIT, tiny. Pre-render script prompts; synthesize dynamic bits (numbers/names) on the fly. Speak mostly pure Hindi, numbers in Hindi words. |
| edge-tts (`hi-IN-SwaraNeural`, `hi-IN-MadhurNeural`) | ~1–3 s short text (network) | Most natural Hindi voices | Free but unofficial Microsoft endpoint, needs internet, throttling risk, latency jitter. Use for pre-rendering prompts offline if voice quality matters; not live dependency. |
| Coqui XTTS-v2 | Heavy on CPU (seconds), voice cloning, Hindi supported | Natural | CPML non-commercial licence; too slow/heavy for this box. Skip. |
| Kokoro-82M | CPU-feasible, Hindi voices (e.g. hm_omega) | Good | Possible Piper alternative; test if Piper voice disliked. |

### VAD / turn-taking
- **Silero VAD** (MIT, ~2 MB ONNX, <1 ms per 30 ms chunk, 8/16 kHz): default choice.
  Run ONNX directly (pip package pulls torch). Settings: min speech 0.05 s, silence
  hangover ~0.55 s, prefix padding ~0.3 s. webrtcvad is lighter but far less accurate
  (TPR ~50% vs Silero ~88% at 5% FPR) — skip unless footprint matters.
- Endpointing: VAD silence 500–800 ms is the sweet spot; shorter cuts callers off,
  longer feels dead. Add max-turn timeout (~15 s) and barge-in: if caller speaks while
  agent talks, stop TTS playback (AudioSocket pacing makes this easy) and listen.
- Echo: with digital injection/capture there should be little self-echo; still gate
  STT while agent audio is playing (half-duplex) for v1 — dealer calls are turn-based.

### LLM role + latency budget (per turn, caller stops speaking → agent starts)
| Stage | Scripted+Vosk path | faster-whisper-small path |
|---|---|---|
| VAD hangover | 0.55 s | 0.55 s |
| STT final | 0.3–0.9 s | 2.2–3.1 s |
| LLM (7B Q4 CPU, ~7–8 tok/s; short reply, stream first sentence) | 0.5–2 s (or ~0 for scripted branch) | same |
| TTS first audio (Piper) | ~0.1–0.2 s | ~0.1–0.2 s |
| Network/RTP/Asterisk/phone | 0.2–0.4 s | 0.2–0.4 s |
| **Total** | **~1.7–4 s** | **~3.5–6.5 s** |

Human-like is <1 s; 2–4 s with a natural filler ("अच्छा जी…") is acceptable for a
price-enquiry call, especially with honest AI disclosure. Keep replies 1 short sentence.
Post-call: re-transcribe with large model, LLM extracts {dealer, price, time, warranty,
notes} → summary to Vicky. Record both directions (Asterisk MixMonitor or agent-side WAV).

## 5. Recommended build plan

### Phase 0 — device tests on A30s (before building anything)
1. Jio SIM in A30s: VoLTE registered, manual call works, battery/charging OK.
2. Run gsm2sip `tools/check-device.sh` (adb): audio policy / HAL / mixer report.
3. Install BCR Magisk module, make a test call to Vicky's own number, check recording
   has **both sides** clear → proves `VOICE_CALL`/`VOICE_DOWNLINK` capture path exists.
4. Install gsm2sip Magisk module (prebuilt release), set as default phone app,
   point at a throwaway Asterisk (can be on server) or even a softphone-registered
   extension; place outbound call via SIP INVITE to Vicky's own number.
   Check: (i) callee hears injected audio (speak via softphone), (ii) caller audio
   arrives at SIP side, (iii) phone speaker/mic silent, room noise absent,
   (iv) screen-off + locked + after reboot it re-registers, (v) hangup/DTMF/no-answer/
   busy handling, (vi) 10-minute call stability, heat/battery on charger.
5. If audio one-way/silent: dump `tinymix` during call, compare A10 profile
   (`CALLFWD` route, media-volume gain, capture-open timing), fork gsm2sip, add
   `exynos7904` DeviceProfile. Budget a few evenings for this; it's the main risk.
   If still stuck after that → fallback (c) Bluetooth HFP or (d) wired loopback,
   or supported Qualcomm phone.

### Phase 1 — server telephony
- Asterisk on Hostinger: PJSIP endpoint `gateway` (strong password, TLS if possible),
  contexts: `from-gateway` (inbound SIM calls → agent/voicemail), `to-gateway`
  (agent-originated outbound). Codecs: G.722 first, G.711 fallback.
- WireGuard tunnel home↔server preferred; else NAT-friendly PJSIP config
  (rport/rewrite_contact, external media address) + firewall SIP/RTP.
- Agent service (Python, systemd): AudioSocket server; per-call state machine;
  WAV recording both legs; call log JSON.

### Phase 2 — speech + dialogue
- Silero VAD (ONNX) + Vosk Hindi streaming; Piper hi_IN-pratham-medium;
  pre-rendered prompt pack (greeting+disclosure, questions, fillers, closing).
- Dialogue script for price enquiry with slots; LLM (existing llama.cpp API) only for
  answer extraction + unexpected-question handling + final summary. Hard guardrails:
  max call duration, max retries, no commitments/purchases on call, polite exit lines.
- Queue: list of numbers → sequential calls with gap, respect calling hours,
  stop on request; per-call report → combined summary to Vicky.

### Phase 3 — hardening
- Watchdog: gateway registration monitor, auto-restart app/service, alert if offline.
- Phone: disable battery optimisation for gateway, keep WiFi always-on, charger
  always, auto-reboot recovery test, SIM balance/plan check.
- Privacy/legal: disclose AI + recording where appropriate, store recordings
  on server only, genuine enquiries only.

## Key risks
1. **A30s audio profile unproven** (Exynos 7904 ≠ tested 7884/9820). Mitigated by
   Phase-0 tests + fork-and-adapt; fallback HFP/wired/Qualcomm phone/Plivo.
2. Samsung audio-service crash on route change (seen on A10; profile mitigates timing).
3. VoLTE/IMS quirks on Jio + stock One UI (call waiting, codec negotiation).
4. Home internet/power outage = gateway offline (acceptable; monitor + alert).
5. STT errors on numbers/prices → confirmation questions + post-call large-model
   re-transcription; never report a price from live transcript alone without flagging
   confidence.
6. Latency 2–4 s/turn → scripted dialogue, fillers, short sentences.

## Sources (accessed 27 Dec 2026)
- gsm2sip repo + README (device table, A10/S10e/Qualcomm profiles, Asterisk example):
  https://github.com/pulpoff/gsm2sip
- BCR: https://github.com/chenxiaolong/BCR (~3,000★, active Dec 2026)
- Axet Call Recorder modules: https://github.com/di72nn/callrecorder-axet ,
  https://github.com/KiralyCraft/callrecorder-axet
- Voice-Mail-AOSP (Qualcomm PAL injection): https://github.com/RishabhDotIn/Voice-Mail-AOSP
- HFP on Linux (BlueZ/oFono/PipeWire roles, SCO behaviour):
  https://github.com/quad341/tincan/blob/HEAD/docs/PROTOCOLS.md ,
  https://github.com/farishijazi/robocall/blob/HEAD/docs/devlog/claude_2026-03-20T09-20-hfp-audio-gateway-research.md
- Asterisk agent attachment (AudioSocket vs ARI externalMedia):
  https://www.bridgeside.ai/blog/asterisk-ai-agent ,
  https://www.voipbuddies.com/blog/asterisk-ari-agi-audiosocket-media-path
- Piper Hindi CPU benchmark: https://www.agentropic.ai/blog/local-models/piper-tts/
- faster-whisper CPU Hindi latency/quality: https://www.agentropic.ai/blog/local-models/ ,
  https://imutechz.in/imu/docs/voice
- IndicWhisper WER: https://huggingface.co/parthiv11/indic_whisper_nodcil
- Silero VAD / endpointing: https://blogllm.com/p/vad-vs-turn-detection-how-voice-agents-know-you-finished
