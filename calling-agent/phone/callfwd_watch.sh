#!/system/bin/sh
# Muse: during active GSM call, route AP playback into CP uplink (CALLFWD)
# mixer_paths.xml call_forwarding_primary: UAIF SPK0=SIFS0, NSRC1=UAIF1, Sound Type=CALLFWD
# capture call_forwarding_primary-mic: SPUS OUT4=SIFS2, SIFS2=SPUS OUT4, NSRC0=SIFS2
TM=/data/local/tmp/tinymix
LOG=/data/local/tmp/callfwd_watch.log
echo "$(date) watcher start" >> $LOG
prev=0
while true; do
  state=$(dumpsys telephony.registry 2>/dev/null | grep -m1 'mCallState=' | sed 's/.*mCallState=//;s/[^0-9].*//')
  [ -z "$state" ] && state=0
  if [ "$state" = "2" ]; then
    $TM "ABOX UAIF SPK0" "SIFS0" >/dev/null 2>&1
    $TM "ABOX NSRC1" "UAIF1" >/dev/null 2>&1
    $TM "ABOX Sound Type" "CALLFWD" >/dev/null 2>&1
    $TM "ABOX SPUS OUT4" "SIFS2" >/dev/null 2>&1
    $TM "ABOX SIFS2" "SPUS OUT4" >/dev/null 2>&1
    $TM "ABOX NSRC0" "SIFS2" >/dev/null 2>&1
    if [ "$prev" != "2" ]; then echo "$(date) call active, CALLFWD applied" >> $LOG; fi
  elif [ "$prev" = "2" ]; then
    $TM "ABOX Sound Type" "DEFAULT" >/dev/null 2>&1
    $TM "ABOX NSRC1" "UAIF0" >/dev/null 2>&1
    $TM "ABOX NSRC0" "RESERVED" >/dev/null 2>&1
    echo "$(date) call ended, restored" >> $LOG
  fi
  prev=$state
  sleep 1
done
