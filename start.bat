@echo off
title FitPal AI Launcher
color 0B

echo ===================================================
echo       Starting FitPal AI (Frontend and Backend)
echo ===================================================
echo.

echo [1/2] Starting React Frontend (Vite)...
start "FitPal Frontend" cmd /k "npm run dev"

echo [2/2] Updating Python packages and starting FastAPI Backend...
start "FitPal Backend" cmd /k "cd backend && .\venv\Scripts\python.exe -m pip install -r requirements.txt && .\venv\Scripts\python.exe -m uvicorn main:app --reload"

echo.
echo Success! Both servers are starting in new windows.
echo ===================================================
echo Frontend available at: http://localhost:5173
echo Backend API available at: http://localhost:8000
echo Close the black command windows when you want to stop the servers.
echo ===================================================
echo.
pause
