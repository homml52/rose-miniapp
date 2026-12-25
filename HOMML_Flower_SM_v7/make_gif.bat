@echo off
cd /d "%~dp0"
py bloom.py --export-gif flower.gif --fps 8 --duration 22.0
pause
