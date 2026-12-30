@echo off
chcp 65001 >nul
title Class Board
cd /d "%~dp0"
set PYTHONUTF8=1
where python >nul 2>nul && (python server.py --open) || (py server.py --open)
pause
