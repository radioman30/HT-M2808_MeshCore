#!/bin/sh
# LED-uri HT-M2808: Sta = link Ethernet, WiFi = clipeste fara IP / fix cu IP. Sys = heartbeat (din overlay).
modprobe -q ledtrig_netdev; modprobe -q ledtrig_timer
L=/sys/class/leds
STA=$L/m2808:orange:sta; WIFI=$L/m2808:blue:wifi; IF=${1:-eth0}
if [ -d "$STA" ]; then
  echo netdev > $STA/trigger; echo $IF > $STA/device_name; echo 1 > $STA/link
  echo 0 > $STA/rx 2>/dev/null; echo 0 > $STA/tx 2>/dev/null
fi
state=""
while true; do
  if ip -4 -o addr show dev $IF scope global 2>/dev/null | grep -q inet; then new=ip; else new=noip; fi
  if [ "$new" != "$state" ]; then
    if [ $new = ip ]; then echo none > $WIFI/trigger; echo 1 > $WIFI/brightness
    else echo timer > $WIFI/trigger; echo 250 > $WIFI/delay_on; echo 250 > $WIFI/delay_off; fi
    state=$new
  fi
  sleep 2
done
