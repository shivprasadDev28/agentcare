@echo off
cd /d "%~dp0..\mobile"
if not exist node_modules call npm install
call "%~dp0adb_reverse.bat"
call npx expo start --localhost --android
