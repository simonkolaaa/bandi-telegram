# watchdog.ps1
# Controlla se Bandi Monitor e' attivo (porta locale 47829 o processo python main.py).
# Se non e' attivo (es. dopo riavvio, crash o batteria), lo avvia in background con pythonw.exe.

$WorkDir   = "c:\Users\Utente\Desktop\bandi\bandi-telegram"
$PythonW   = "C:\Users\Utente\AppData\Local\Programs\Python\Python312\pythonw.exe"
$LockPort  = 47829

$isAlive = $false

# 1. Controllo porta TCP single-instance
$client = New-Object System.Net.Sockets.TcpClient
try {
    $connect = $client.BeginConnect("127.0.0.1", $LockPort, $null, $null)
    $wait = $connect.AsyncWaitHandle.WaitOne(500, $false)
    if ($wait -and $client.Connected) {
        $isAlive = $true
    }
} catch {
    $isAlive = $false
} finally {
    $client.Close()
}

# 2. Controllo processo WMI di sicurezza
if (-not $isAlive) {
    $proc = Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match "main\.py" }
    if ($proc) {
        $isAlive = $true
    }
}

if (-not $isAlive) {
    Start-Process -FilePath $PythonW `
        -ArgumentList "-X", "utf8", "`"$WorkDir\main.py`"" `
        -WorkingDirectory $WorkDir `
        -WindowStyle Hidden
}
