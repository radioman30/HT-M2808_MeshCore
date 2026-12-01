#!/bin/sh
cd /opt/lorawan-gw
pkill -f "u mc_listen"
setsid nohup timeout 1800 /opt/meshpoint/venv/bin/python -u mc_listen.py >> /tmp/mc.log 2>&1 < /dev/null &
