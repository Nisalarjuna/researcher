# Build standalone Windows .exe (Researcher.exe)
$ErrorActionPreference = "Stop"

Write-Host "[1/2] Installing PyInstaller + PyWebView..." -ForegroundColor Cyan
python -m pip install --upgrade pyinstaller pywebview

Write-Host "[2/2] Building dist/Researcher.exe..." -ForegroundColor Cyan
python -m PyInstaller `
  --noconfirm `
  --onefile `
  --windowed `
  --name "Researcher" `
  --add-data "ui;ui" `
  --add-data "data;data" `
  --add-data "src;src" `
  src/app.py

Write-Host "Done! Executable is at: dist\Researcher.exe" -ForegroundColor Green
