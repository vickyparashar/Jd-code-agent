# JD Calling Agent

Vicky's calling-agent project: spare rooted Galaxy A30s (Jio SIM) as GSM gateway
(gsm2sip) -> WireGuard -> Asterisk on Hostinger -> Python Hindi agent
(Tiny Voca female TTS + Vosk STT + scripted dialogue), controlled via MCP.

## Status (28 Dec 2026)
- SIP registration green, MCP sample call connected, female voice audible,
  route verified, physical mic muted automatically, restore on hangup.
- Hindi STT still weak/fragmented; price/time confirmation needs improvement.
- Human-1 (Josh Talks Moshi) 8-bit conversion works on Colab T4
  (VRAM ~8.4GB) but 139ms/step vs 80ms frame = 1.7x slow, not realtime for calls.
  CPU pipeline is production; Human-1 needs faster/paid GPU.
- Future calls MUST go via MCP start_call (applies Samsung audio route);
  direct Asterisk originate = silence.

## Layout
- docs/ research, status, diagnosis, phone steps
- server/ Asterisk agent code + setup
- mcp/ MCP connector doc + SSH helper (token stays on server, never in repo)
- human1/ Human-1 q8 loader
- phone/ watcher/boot scripts

## Rules
- No secrets in repo. Tokens/passwords/keys live only on server.
- Test on own number first; dealer calls only with explicit list+approval.
- Agent truthfully identifies as AI calling on Vicky's behalf.

## Update 28 Dec 2026 — big Hindi STT
- Live STT upgraded: vosk-model-small-hi-0.22 (79MB) -> vosk-model-hi-0.22
  (big Hindi, 2.8GB on disk, ~3.3GB RAM). Agent auto-selects big model if
  present, small as fallback. Load ~8-60s at service start.
- Recordings A/B test: big model correctly heard price range
  "teen hazaar rupay se lekar saat hazaar rupay tak" and
  "Vicky ji ko bolo mere se baat karne ke liye"; small model garbled both.
  Decode RTF 0.14-0.40 on 4 CPU — realtime OK.
- Big model does not support runtime grammar graphs, so live path now uses
  a single open-vocab decoder (less CPU, same/better accuracy).
- Price-range handling: if shop quotes a range, agent stores it as
  unconfirmed and asks a natural follow-up instead of repeating the price
  question. New female prompt `range.wav` rendered with Tiny Voca.
- Post-call verifier: server/conversation/postcall_whisper.py
  (faster-whisper medium int8, Hindi) writes <recording>.whisper.json.
  ~59s for a 36s call incl. model load — post-call only, not live.
- 10 Gurgaon shop calls done for Nano fog light (first question:
  availability). One shop quoted ~Rs3,000 range / 1 hour (unconfirmed),
  one clearly unavailable, rest unclear/no-answer. Shop numbers scrubbed.
- Gateway verified ready=true after upgrade. No shop calls after upgrade yet.
