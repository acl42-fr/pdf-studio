@echo off
rem Construit dist\PDF Studio\PDF Studio.exe
cd /d "%~dp0"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name "PDF Studio" ^
  --icon assets\pdfstudio.ico --add-data "tessdata;tessdata" ^
  --collect-data pdf2docx ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtWebEngineQuick --exclude-module PySide6.Qt3DCore ^
  --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml --exclude-module PySide6.QtMultimedia ^
  --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtPdf ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module onnxruntime --exclude-module pymupdf_layout ^
  run.py
