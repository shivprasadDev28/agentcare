@echo off
adb start-server >nul
adb devices
adb reverse tcp:8000 tcp:8000 || (echo No device found. Check the cable and USB debugging. & exit /b 1)
adb reverse tcp:8081 tcp:8081
echo OK. On the phone, http://localhost:8000 now reaches the backend.
adb reverse --list
