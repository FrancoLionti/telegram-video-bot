$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$TaskName = "Peti_services"
$ScriptPath = Join-Path $ProjectDir "peti_service.py"
$IconPath = Join-Path $ProjectDir "assets\peti_icon.ico"

$Pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $Pythonw) {
    throw "No se encontró pythonw.exe en PATH."
}

function New-PetiShortcut($DestinationPath) {
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($DestinationPath)
    $Shortcut.TargetPath = $Pythonw
    $Shortcut.Arguments = "`"$ScriptPath`""
    $Shortcut.WorkingDirectory = $ProjectDir
    $Shortcut.Description = "Peti_services (Telegram Bot silencioso en segundo plano)"
    if (Test-Path $IconPath) {
        $Shortcut.IconLocation = "$IconPath,0"
    }
    $Shortcut.Save()
}

# Intentar Tarea Programada (con reinicio automático); si falta elevación, usar carpeta Inicio de Windows
$taskRegistered = $false
try {
    $CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $Action = New-ScheduledTaskAction -Execute $Pythonw -Argument "`"$ScriptPath`"" -WorkingDirectory $ProjectDir
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
    $Principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType Interactive -RunLevel Limited
    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $Action `
        -Trigger $Trigger `
        -Principal $Principal `
        -Settings $Settings `
        -Description "Peti_services: Bot de Telegram silencioso en standby (MP3 + QRs persistentes en Google Drive)." `
        -Force | Out-Null

    $taskRegistered = $true
    Write-Host "✅ Tarea programada '$TaskName' registrada para arrancar al iniciar sesión ($CurrentUser)."
} catch {
    Write-Host "ℹ️ No se pudo registrar tarea programada sin permisos de administrador; usando carpeta Inicio de Windows..."
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $StartupShortcut = Join-Path $StartupDir "Peti_services.lnk"
    New-PetiShortcut $StartupShortcut
    Write-Host "✅ Auto-inicio configurado en: $StartupShortcut"
}

# Si se registró la tarea programada, evitar duplicado en carpeta Startup
if ($taskRegistered) {
    $OldStartup = Join-Path ([Environment]::GetFolderPath("Startup")) "Peti_services.lnk"
    if (Test-Path $OldStartup) {
        Remove-Item $OldStartup -Force
    }
}

# Crear acceso directo silencioso con ícono en Escritorio\MySoftware
$MySoftwareDir = Join-Path ([Environment]::GetFolderPath("Desktop")) "MySoftware"
if (Test-Path $MySoftwareDir) {
    $ShortcutPath = Join-Path $MySoftwareDir "Peti_services.lnk"
    New-PetiShortcut $ShortcutPath
    Write-Host "✅ Acceso directo creado en: $ShortcutPath"
}
