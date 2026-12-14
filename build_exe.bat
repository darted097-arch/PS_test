@echo off
rem ============================================================
rem  Power Supply Tester - build Windows executable
rem  Double-click this file. Result: dist\PowerTester.exe
rem ============================================================
cd /d %~dp0
echo [1/3] Installing packages (pyserial, pyinstaller)...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto fail

echo [2/3] Building PowerTester.exe ...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name PowerTester app.py
if errorlevel 1 goto fail

echo [3/3] Done: dist\PowerTester.exe
echo settings.ini, results\ and logs\ are created next to the exe on first run.
echo To test without instruments: PowerTester.exe --sim
pause
exit /b 0

:fail
echo BUILD FAILED. Check the messages above.
pause
exit /b 1
