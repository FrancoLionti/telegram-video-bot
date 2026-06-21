@echo off
title VideoBot - Telegram
cd /d "%~dp0"
echo =====================================
echo  VideoBot - Telegram Audio Converter
echo =====================================
echo.
echo Leyendo token desde .env ...
python bot.py
echo.
echo Bot cerrado. Presione cualquier tecla para salir.
pause >nul
