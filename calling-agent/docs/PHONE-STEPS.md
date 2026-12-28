# Phone steps for Vicky (A30s, rooted, USB to Windows laptop)
# One block at a time. Command Prompt folder:
# C:\Users\soura\Downloads\platform-tools-latest-windows\platform-tools
# Server SIP is ONLY reachable inside WireGuard tunnel (10.66.0.1:5060).
# SIP username: gateway. SIP password + WireGuard config: on server at
# /root/calling-agent/sip-password.txt and phone-wg.conf (parent to hand over).

## Block 1 — device check (no install yet)
adb shell getprop ro.board.platform
adb shell getprop ro.product.model
adb shell "grep -iE 'callfwd|telephony|voice_call|incall' /vendor/etc/audio_policy_configuration.xml | head"
Success: model SM-A307FN; note platform value + any CALLFWD/telephone lines.
Send screenshot. (Full check-device.sh needs bash; these are its key checks.)

## Block 2 — download gsm2sip module on laptop, push to phone
curl -L -o gateway-magisk.zip https://github.com/pulpoff/gsm2sip/releases/download/v1.4.20/gateway-magisk.zip
adb push gateway-magisk.zip /sdcard/Download/
Success: file ~6.9 MB pushed, "1 file pushed".

## Block 3 — install module on phone (manual taps)
Magisk app -> Modules -> Install from storage -> Download/gateway-magisk.zip
-> reboot phone. After reboot, app "gsm2sip"/gateway should appear.
Settings -> Apps -> Default apps -> Phone app -> select gateway app.
Success: gateway app opens, globe badge red/yellow (not registered yet).

## Block 4 — WireGuard tunnel
Install WireGuard app (Play Store) on A30s. Import phone-wg.conf
(parent provides file content / QR). Turn tunnel ON.
Success: WireGuard shows handshake + transfer; phone IP 10.66.0.2.

## Block 5 — SIP settings in gateway app
Server: 10.66.0.1   Port: 5060   Username: gateway   Password: REDACTED server file)
Own Number: Jio SIM number in +91 format. Codec: G.722 preferred.
Save/start. Success: globe badge GREEN = registered on Asterisk.
Parent verifies server-side: asterisk -rx "pjsip show contacts"

## Block 6 — FIRST TEST CALL (only after Vicky confirms, own number only)
Server command (Muse runs, Vicky's own number only):
asterisk -rx "channel originate PJSIP/+91XXXXXXXXXX@gateway extension 700@agent-bridge"
Vicky answers his own phone: check (1) Hindi greeting audible,
(2) his reply transcribed in /root/calling-agent/recordings/*.json,
(3) A30s speaker/mic silent, (4) screen-off still works.
If one-way/silent audio: A30s profile issue (Exynos 7904 untested;
A10 Exynos 7884 CALLFWD profile is template) -> tinymix dump during call,
fork gsm2sip DeviceProfile. Do NOT call dealers until this passes.
