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
