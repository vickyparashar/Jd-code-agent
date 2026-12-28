# Test call 2 diagnosis — 28 Dec 2026 06:07 IST

Callee heard silence again. No new call placed by this diagnosis.

## Root cause found: A10 spoof never took effect in app
Logcat 06:07:31 during call:
```
DeviceProfile: Detecting device: hw=exynos7904 board=exynos7904 model=SM-A307FN device=a30s platform=universal7904
DeviceProfile: Selected profile: Generic Exynos
Audio bridge: speaker, mode=2, profile=Generic Exynos
Mixer: Main Mic Switch / Sub Mic Switch NOT FOUND (controls don't exist on A30s)
RtpSession: playUsage=MEDIA routedTo=2, incall_music_enabled/g_call_path/abox_incall_music set, no mixer commands
RTP tx=664 rx=517 playRMS=5060 capRMS=0 rawCapRMS=3-4 (agent audio played to phone, caller audio near-silent)
```
Previous spoof only set ro.product.model/device, ro.hardware, display.id.
App reads vendor/odm/system_ext model+device, ro.hardware.chipname,
ro.product.board, ro.board.platform, fingerprint — all still A30s/7904.
So call 2 was identical Generic Exynos path as call 1. CALLFWD never tried yet.

## Fix applied (config level, verified)
- Full identity spoof via resetprop (in PATH /vendor/bin/resetprop, not
  /data/adb/magisk/resetprop): all ro.product.*.model=SM-A105FN,
  device=a10, name=a10xx; ro.product.board / ro.board.platform /
  ro.hardware / ro.hardware.chipname / ro.arch / ro.boot.hardware =
  exynos7884b; fingerprints + incremental = A105FNXXS8CVH1.
  Verified getprop readback for vendor model, chipname, platform, board,
  arch, fingerprint.
- Script saved /data/adb/muse-spoof.sh; boot service
  /data/adb/service.d/muse-calling.sh updated to run it + adb tcp 5555.
  (Writing /data/adb needs runcon u:r:magisk:s0 under su.)
- Gateway force-stopped + relaunched; SIP re-registered, Asterisk
  contact Avail RTT ~34ms. codec=g711, STUN off, call_monitor=false
  unchanged (speaker silent; Monitor OFF logged call 2).

## Recording note
No new wav/json for call 2: agent writes recording only at script end;
15s call ended early, nothing saved. Consider flush-on-hangup later.

## Next
Test call ONLY after Vicky confirms. Watch logcat: expect
model=SM-A105FN, A10 profile selected, g_call_forwarding_enable set.
If still silence with A10 profile actually active: HAL param rejected on
7904 -> ABOX NSRC/mixer_paths call_forwarding_capture_link=9 profile
needs app fork/build (approval) or Antigravity build.
Speaker+mic silent: call_monitor off; A10 bridge replaces mic digitally;
verify physically on test call.
