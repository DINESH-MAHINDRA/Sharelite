@echo off
REM Builds a single-file Windows app: dist\ShareLite.exe  (run this on Windows)
python -m pip install -r requirements.txt
python -m PyInstaller --noconfirm --onefile --windowed --name ShareLite --collect-all customtkinter app.py
echo.
echo Done. Share this file: dist\ShareLite.exe
pause
