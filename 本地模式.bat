@echo off
chcp 65001 >nul
setlocal
set "VOICE_ASSISTANT_LOCAL_ONLY=1"
set "VOICE_ASSISTANT_AUTO_INSTALL=0"
call "%~dp0prototype\runtime.bat" start
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" echo 操作未完成，请查看上方提示。
if not "%RESULT%"=="0" if /i not "%~1"=="--no-pause" pause
exit /b %RESULT%
