@echo off
REM Drag-and-drop a photo onto this file, or set as a Lightroom External Editor ("Edit In...").
REM It overwrites the exported TIFF/PNG/JPEG in-place with the LaMa-cleaned result.
if "%~1"=="" (
    echo Usage: drag and drop a photo onto clean_inplace.bat, or pass a file path.
    pause
    exit /b 1
)
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
".venv\Scripts\python.exe" -m backscatter_cleaner.pipeline clean "%~1" -o "%~1" --healer hybrid --sensitivity 0.55 --halo 3
if errorlevel 1 (
    echo Backscatter cleaning failed.
    pause
)
