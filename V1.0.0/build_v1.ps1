# Clean PyInstaller build script for TagForge (no UPX to reduce AV false positives)
$ErrorActionPreference = "Stop"

pyinstaller `
  --noconfirm `
  --onedir `
  --windowed `
  --noupx `
  --name "TagForge" `
  --icon "icon.ico" `
  --add-data "icon.ico;." `
  --add-data "icon.png;." `
  app.py

Write-Host "Build complete: dist\TagForge\TagForge.exe" -ForegroundColor Green
Write-Host "Generating SHA-256 checksum..."
Get-FileHash "dist\TagForge\TagForge.exe" -Algorithm SHA256 | Format-List
