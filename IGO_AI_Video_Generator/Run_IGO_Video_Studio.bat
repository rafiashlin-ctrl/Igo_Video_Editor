
@echo off
title IGO Video Studio
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python environment...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"

echo Installing required packages...
python -m pip install -r requirements.txt

echo Starting IGO Video Studio...
python -m streamlit run app.py

pause
