@echo off
setlocal
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -X utf8 "%~dp0aiv2.py" %*
) else (
  python -X utf8 "%~dp0aiv2.py" %*
)
exit /b %errorlevel%
