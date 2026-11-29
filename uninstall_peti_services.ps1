$ErrorActionPreference = "SilentlyContinue"

$TaskName = "Peti_services"
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false

$StartupShortcut = Join-Path ([Environment]::GetFolderPath("Startup")) "Peti_services.lnk"
if (Test-Path $StartupShortcut) {
    Remove-Item $StartupShortcut -Force
    Write-Host "✅ Acceso directo de Inicio eliminado: $StartupShortcut"
}

$ShortcutPath = Join-Path (Join-Path ([Environment]::GetFolderPath("Desktop")) "MySoftware") "Peti_services.lnk"
if (Test-Path $ShortcutPath) {
    Remove-Item $ShortcutPath -Force
    Write-Host "✅ Acceso directo eliminado: $ShortcutPath"
}

Write-Host "✅ Auto-inicio de '$TaskName' desinstalado."
