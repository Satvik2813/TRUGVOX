@echo off
title TRUGVOX
cd /d "%~dp0"
echo Starting TRUGVOX. Choose Online or Offline in the browser window.
echo Keep this window open while you use TRUGVOX. Close it to stop.
".venv\Scripts\python.exe" scripts\launcher.py
