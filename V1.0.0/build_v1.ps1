# Clean PyInstaller build script for TagForge (no UPX to reduce AV false positives)
$ErrorActionPreference = "Stop"

python -m PyInstaller `
  --noconfirm `
  --onedir `
  --windowed `
  --noupx `
  --name "TagForge" `
  --icon "icon.ico" `
  --version-file "version_info.txt" `
  --add-data "icon.ico;." `
  --add-data "icon.png;." `
  --add-data "LICENSE;." `
  app.py

Write-Host "Build complete: dist\TagForge\TagForge.exe" -ForegroundColor Green
Write-Host "Generating SHA-256 checksum..."
Get-FileHash "dist\TagForge\TagForge.exe" -Algorithm SHA256 | Format-List
