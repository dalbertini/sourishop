@echo off
cd /d %~dp0
git pull
python server.py
pause
