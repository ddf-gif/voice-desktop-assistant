@echo off
chcp 65001 >nul
setlocal
call "%~dp0prototype\runtime.bat" voice
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" echo 操作未完成，请查看上方提示。
if not "%RESULT%"=="0" if /i not "%~1"=="--no-pause" pause
exit /b %RESULT%
