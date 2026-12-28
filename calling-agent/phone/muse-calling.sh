#!/system/bin/sh
sleep 20
sh /data/adb/muse-spoof.sh
setprop service.adb.tcp.port 5555
stop adbd; start adbd
nohup sh /data/local/tmp/callfwd_watch.sh >/dev/null 2>&1 &
sleep 10
am start-foreground-service -n com.callagent.gateway/.service.GatewayService
