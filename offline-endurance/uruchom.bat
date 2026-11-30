@echo off
cd /d "%~dp0"
python app.py
if errorlevel 1 (
  echo.
  echo Nie udalo sie uruchomic aplikacji. Sprawdz Python i instrukcje w README.md.
  pause
)
