@echo off
cd /d %~dp0
git pull
python client.py
pause
