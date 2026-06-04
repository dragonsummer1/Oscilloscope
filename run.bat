@echo off
title Simple Oscilloscope Launcher

echo ========================================
echo     Simple Oscilloscope Launcher
echo ========================================
echo.
echo  Select mode:
echo    [1] Start waveform sender (simulate hardware)
echo    [2] Start oscilloscope
echo    [3] Install dependencies
echo    [q] Quit
echo.

:menu
set /p choice="Enter choice (1/2/3/q): "

if "%choice%"=="1" (
    echo.
    echo Starting waveform sender...
    start "WaveformSender" cmd /k "python "virtual_serial_sender.py""
    goto menu
)
if "%choice%"=="2" (
    echo.
    echo Starting oscilloscope...
    start "Oscilloscope" cmd /k "python "oscilloscope_tcp.py""
    goto menu
)
if "%choice%"=="3" (
    echo.
    echo Installing dependencies...
    pip install -r requirements.txt
    if !ERRORLEVEL! EQU 0 (
        echo Done.
    ) else (
        echo Install failed. Try: pip install numpy matplotlib pyserial
    )
    echo.
    pause
    goto menu
)
if /i "%choice%"=="q" (
    echo Bye!
    exit /b
)
echo Invalid input, please try again.
goto menu