@echo off
title Hover recorder
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install it from python.org, then run this again.
  pause
  exit /b 1
)
py -m pip install mss pillow numpy
if errorlevel 1 (
  echo Setup failed. Copy the message above and send it to Claude.
  pause
  exit /b 1
)
py hover_recorder.py %*
pause
