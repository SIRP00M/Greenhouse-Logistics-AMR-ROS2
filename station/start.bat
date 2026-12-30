@echo off
python -c "import PySide6" || (echo Run: python -m pip install -r "%~dp0requirements.txt" & pause & exit /b 1)
start "" pythonw "%~dp0app.py"
