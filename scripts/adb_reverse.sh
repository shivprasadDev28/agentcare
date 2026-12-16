#!/usr/bin/env bash
# Tunnel the phone's localhost:8000 (backend) and :8081 (Metro) to this computer over USB.
set -e
adb start-server >/dev/null
adb devices
adb reverse tcp:8000 tcp:8000
adb reverse tcp:8081 tcp:8081
echo "OK. On the phone, http://localhost:8000 now reaches the backend."
adb reverse --list
