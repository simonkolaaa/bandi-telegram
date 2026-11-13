# setup_startup.ps1
# Configura l'avvio automatico e il watchdog periodico (ogni 30 minuti + al login)
# funzionante anche a batteria e dopo Sospensione/Standby.

$WorkDir      = "c:\Users\Utente\Desktop\bandi\bandi-telegram"
$WatchdogPath = "$WorkDir\watchdog.ps1"
$StartupDir   = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup"
$VbsPath      = "$StartupDir\BandiMonitor-Autostart.vbs"

# 1. Crea launcher silenzioso nella cartella Esecuzione Automatica di Windows (Startup)
$VbsContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""$WatchdogPath""", 0, False
"@
Set-Content -Path $VbsPath -Value $VbsContent -Encoding ASCII
Write-Host "[OK] Launcher registrato in Esecuzione Automatica: $VbsPath"

# 2. Registra Task Scheduler Utente (AtLogOn + ripetizione ogni 30 minuti, attivo anche a batteria)
try {
    $Action = New-ScheduledTaskAction `
        -Execute "powershell.exe" `
        -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$WatchdogPath`"" `
        -WorkingDirectory $WorkDir

    $TriggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $TriggerPeriodic = New-ScheduledTaskTrigger -Once -At (Get-Date).Date `
        -RepetitionInterval (New-TimeSpan -Minutes 30) `
        -RepetitionDuration (New-TimeSpan -Days 3650)

    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Hours 0) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew

    Register-ScheduledTask `
        -TaskName    "BandiMonitor-Watchdog" `
        -Action      $Action `
        -Trigger     @($TriggerLogon, $TriggerPeriodic) `
        -Settings    $Settings `
        -Description "Mantiene sempre attivo Bandi Monitor (controllo ogni 30 min e al login, anche a batteria)" `
        -Force -ErrorAction Stop | Out-Null

    Write-Host "[OK] Task 'BandiMonitor-Watchdog' registrato in Utilità di Pianificazione."
} catch {
    Write-Host "[WARN] Registrazione Task Scheduler richiede terminale fuori sandbox: $($_.Exception.Message)"
}

# 3. Avvia subito il watchdog per far partire immediatamente il bot se non e' attivo
& $WatchdogPath
Write-Host "[OK] Watchdog eseguito - Bandi Monitor avviato in background."
