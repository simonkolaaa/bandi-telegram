# setup_startup.ps1
# Registra un Task Scheduler di Windows per avviare PM2 al login.
# Deve essere eseguito come Amministratore.

$pm2Cmd = "$env:APPDATA\npm\pm2.cmd"

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NonInteractive -WindowStyle Hidden -Command `"& '$pm2Cmd' resurrect`""

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$Settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Hours 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable

$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -RunLevel Highest `
    -LogonType Interactive

Register-ScheduledTask `
    -TaskName   "PM2-BandiMonitor" `
    -Action     $Action `
    -Trigger    $Trigger `
    -Settings   $Settings `
    -Principal  $Principal `
    -Description "Avvia PM2 e ripristina bandi-monitor al login di Windows" `
    -Force

Write-Host ""
Write-Host "✅ Task 'PM2-BandiMonitor' registrato correttamente."
Write-Host "   Verificato: " -NoNewline
Get-ScheduledTask -TaskName "PM2-BandiMonitor" | Select-Object -ExpandProperty State
