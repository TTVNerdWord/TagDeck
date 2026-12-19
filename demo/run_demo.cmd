@echo off
setlocal
cd /d "%~dp0\.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run TagDeck from the project root first: see README.md
  pause
  exit /b 1
)
set "TAGDECK_DATA_DIR=%CD%\demo\.appdata"
start "" ".venv\Scripts\pythonw.exe" "%~dp0..\run.py" --config "%~dp0config.toml"
