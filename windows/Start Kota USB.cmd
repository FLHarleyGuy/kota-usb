@echo off
title Kota USB - Claude usage to Flipper
cd /d "%~dp0.."
.venv\Scripts\python.exe -u host\kota_usb.py %*
pause
