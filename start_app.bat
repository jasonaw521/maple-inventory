@echo off
title MIMS - MapleStory Inventory Management System
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install it from python.org, then run this again.
  pause
  exit /b 1
)
py -m pip install --quiet mss pillow numpy PySide6
if errorlevel 1 (
  echo Setup failed. Copy the message above and send it to Claude.
  pause
  exit /b 1
)
echo Starting the app. Windows will ask to run it as administrator (needed for F8 in the game).
py app.py %*
