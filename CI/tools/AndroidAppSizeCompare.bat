@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "GUI=%~dp0AndroidAppSizeCompare.py"
if not exist "%GUI%" (
  echo Missing %GUI%
  pause
  exit /b 1
)

for /f "delims=" %%I in ('where pythonw 2^>nul') do (
  start "" "%%I" "%GUI%" %*
  exit /b 0
)

for /f "delims=" %%I in ('where pyw 2^>nul') do (
  start "" "%%I" "%GUI%" %*
  exit /b 0
)

for /f "delims=" %%I in ('where python 2^>nul') do (
  if exist "%%~dpIpythonw.exe" (
    start "" "%%~dpIpythonw.exe" "%GUI%" %*
    exit /b 0
  )
)

echo pythonw not found. Install Python 3 with tcl/tk, then double-click again.
pause
exit /b 1
