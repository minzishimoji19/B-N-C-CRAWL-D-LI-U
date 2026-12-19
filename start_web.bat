@echo off
setlocal
title WebDatVe3D - API (8000) + Vite (5173)
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  if exist "C:\Program Files\nodejs\node.exe" (
    set "PATH=C:\Program Files\nodejs;%PATH%"
  )
)

where node >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Khong tim thay Node.js trong PATH hoac C:\Program Files\nodejs.
  echo Vui long cai dat Node.js roi thu lai.
  pause
  exit /b 1
)

echo ==================================================
echo   Dang khoi dong WebDatVe3D...
echo   - Web: http://127.0.0.1:5173/
echo   - API: http://127.0.0.1:8000/
echo   Nhan Ctrl+C de dung ca 2 dich vu.
echo ==================================================

start "" /b powershell.exe -NoProfile -WindowStyle Hidden -Command "for ($i=0; $i -lt 30; $i++) { Start-Sleep -Milliseconds 500; try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 5173); $c.Close(); Start-Process 'http://127.0.0.1:5173/'; break } catch {} }"

call npm run dev:all
if errorlevel 1 (
  echo.
  echo [ERROR] Khoi chay that bai (ma loi %ERRORLEVEL%).
  pause
  exit /b %ERRORLEVEL%
)
