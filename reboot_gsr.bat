@echo off
REM — switch to this script’s folder
cd /d "%~dp0"

REM — activate your Python 3.13 venv
call .venv13\Scripts\activate.bat

REM — launch your GSR app
python gsr.py