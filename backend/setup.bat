@echo off
REM Setup script for World Chess backend

echo Setting up World Chess Backend...

REM Create virtual environment
python -m venv venv
call venv\Scripts\activate

REM Install dependencies
pip install -r requirements.txt

echo Backend setup complete!
echo To start the server, run: venv\Scripts\python run.py
