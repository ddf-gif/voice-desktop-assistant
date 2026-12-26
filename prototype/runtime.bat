@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.." || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "RUNTIME=%VOICE_ASSISTANT_PYTHON%"
if defined RUNTIME goto selected
set "RUNTIME=%CD%\.venv\Scripts\python.exe"
if exist "%RUNTIME%" goto selected
set "RUNTIME=%LOCALAPPDATA%\Programs\DeepSeek Harness\resources\runtime\primary-runtime\dependencies\python\python.exe"
if exist "%RUNTIME%" goto selected
set "RUNTIME=python.exe"
where py.exe >nul 2>nul
if not errorlevel 1 set "RUNTIME=py.exe"
:selected
"%RUNTIME%" -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 3.11 或以上版本，请安装带 Tk 的 Python 3.12，或设置 VOICE_ASSISTANT_PYTHON。
  exit /b 1
)
if /i "%~1"=="voice" goto voice
if /i "%~1"=="check" goto check
if /i "%~1"=="install" goto install
if /i not "%~1"=="start" exit /b 2
"%RUNTIME%" -m prototype.assistant_float
exit /b %errorlevel%
:voice
"%RUNTIME%" -m prototype.voice_check
exit /b %errorlevel%
:check
"%RUNTIME%" check.py
exit /b %errorlevel%
:install
if defined VOICE_ASSISTANT_PYTHON goto explicit
if not exist ".venv\Scripts\python.exe" "%RUNTIME%" -m venv .venv
if not exist ".venv\Scripts\python.exe" exit /b 1
set "RUNTIME=%CD%\.venv\Scripts\python.exe"
:explicit
"%RUNTIME%" -m pip install -r prototype\requirements.txt
exit /b %errorlevel%
