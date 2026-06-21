@echo off
cd /d "%~dp0"
set STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
copy "start_bot.bat" "%STARTUP_DIR%\VideoBot.bat" >nul
echo =====================================
echo  Instalado en inicio de Windows
echo =====================================
echo.
echo El bot arrancara automaticamente al
echo iniciar sesion en Windows.
echo.
echo Para desinstalar, borra:
echo   %STARTUP_DIR%\VideoBot.bat
echo.
pause
