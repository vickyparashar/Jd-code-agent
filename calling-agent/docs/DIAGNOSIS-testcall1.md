# Test call 1 diagnosis — 28 Dec 2026 ~05:56 IST

Call rang Vicky's personal number, answered, agent voice NOT heard by callee.
No further call placed.

## Evidence
- SIP registration green, Asterisk contact Avail (RTT ~40ms).
- Originate that worked: `channel originate PJSIP/+91...@gateway extension 700@agent-bridge`
- Agent ran full script (greeting→price→time→warranty), prompts sent via
  AudioSocket 8kHz slin, Asterisk transcoding to G.722. Server side OK.
- Recording (caller audio received at agent, 40.7s, 8kHz): mostly digital
  silence (RMS ~1) with speech bursts at ~0s, 3s, 26-28s, 32-34s.
  => Downlink capture (callee -> agent) partially works; Vosk Hindi heard
  garbled fragments. Uplink injection (agent -> callee) does NOT work.
- Asterisk log "Failed to receive frame from channel" at hangup = normal
  AudioSocket teardown, not the cause.
- RTP ports 10000-10100 open on wg0; audio reached agent, so RTP path fine.
- Codec G.722 vs 8kHz prompts: Asterisk transcodes; not the blocker
  (would garble, not silence). Still, switch app to G.711-only for next
  test to remove one variable + better Vosk input.

## Root cause (high confidence)
A30s (universal7904/Exynos 7904) is NOT a supported gsm2sip device.
DeviceProfile.detect() matches only exact Galaxy A10 (SM-A105FN,
exynos7884b, CVH1 build) for the Samsung CALLFWD route
(A10Bridge: HAL param `g_call_forwarding_enable=true`).
A30s falls to `genericExynos()`: mutes Main/Sub/Third Mic Switch via
tinymix, sets incall_music_enabled + g_call_path/abox_incall_music
best-effort params, speaker mode. On A30s stock HAL those params
apparently do not route playback into GSM uplink, and mic is muted,
so callee hears silence. That also satisfies Vicky's mic-mute
requirement already — but injection must replace mic, not just mute it.

audio_policy_configuration.xml/_sec.xml have no callfwd/telephony on
A30s (checked). A10 route is a HAL parameter, not policy XML, so A30s
may still support `g_call_forwarding_enable` — untested.

## Fix paths, in order
1. Test A10 CALLFWD route on A30s: fork gsm2sip, add A30s match
   (SM-A307FN / universal7904) to a10Cvh1()-style profile
   (a10Bridge=true, no mic-switch mixer writes, media vol handling),
   build, install via Magisk module update. Verify HAL accepts
   g_call_forwarding_enable (getParameters readback in logcat).
2. If param rejected/no effect: inspect ABOX mixer controls on 7904
   (tinymix list | grep -i abox), mixer_paths.xml call paths; may need
   S10e-style ABOX NSRC routing profile for 7904 (different PCMs).
3. Fallback if A30s injection impossible: supported cheap Qualcomm
   phone (Poco X3 NFC reference) or Plivo. Do not buy without Vicky.

## Phone-side checks (Antigravity/adb, no call needed for 1-4)
1. logcat: which profile selected? grep DeviceProfile/RtpSession/Gateway
2. adb shell su -c '/data/local/tmp/tinymix' | grep -iE 'abox|call|mic switch|nsrc|sifs'
3. adb shell su -c 'grep -iE "callfwd|call_forward|incall" /vendor/etc/mixer_paths.xml /vendor/etc/audio_policy*.xml'
4. adb shell getprop ro.hardware; getprop ro.board.platform; getprop ro.build.display.id
5. In Gateway settings: codec -> G.711 only. STUN off.
6. Next test call ONLY after Vicky confirms; watch logcat live for
   incall_music / g_call_forwarding_enable readback + routedDevice.

## Direct-listening transcription
Not possible in this environment: muse.read rejects wav/mp3 (UTF-8
error), no audio-input tool. Honest alternative: Vosk/faster-whisper
transcript + RMS analysis, or Vicky plays recording to Muse in voice
chat. Do not claim Muse listened directly.
