@echo off
setlocal
cd /d "%~dp0"
if exist .venv\ready goto launch
echo Setting up HUD Translator. This happens once and downloads a couple hundred MB.
py -3 -m venv .venv || python -m venv .venv
if not exist .venv\Scripts\python.exe goto nopython
.venv\Scripts\python -m pip install --disable-pip-version-check -e .
if errorlevel 1 goto failed
echo ok> .venv\ready
:launch
start "" .venv\Scripts\pythonw.exe -m hudtranslator
exit /b 0
:nopython
echo Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/
pause
exit /b 1
:failed
echo Setup did not finish. The lines above say why.
pause
exit /b 1
