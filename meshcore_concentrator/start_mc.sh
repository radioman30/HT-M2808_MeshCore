#!/bin/sh
cd /opt/lorawan-gw
pkill -f "python3 -u mc_listen" ; pkill -x lora_pkt_fwd
rm -f /tmp/mc.log /tmp/fwd.log
setsid nohup timeout 1800 python3 -u mc_listen.py > /tmp/mc.log 2>&1 < /dev/null &
/opt/sx1302_reset.sh
setsid nohup timeout 1800 ./lora_pkt_fwd -c meshcore_rx.json > /tmp/fwd.log 2>&1 < /dev/null &
