# Opened by the desktop shortcut: starts the program and, once it answers,
# opens it in the browser. If it is already running, only opens the browser.
# Text shown here has no accents: PowerShell 5.1 reads a file without BOM as ANSI.
$Url = "http://127.0.0.1:8000/"
$Host.UI.RawUI.WindowTitle = "Cotejo (close this window to stop / feche para encerrar)"

$Answers = {
    param($Url)
    try {
        (Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 2).Content -match "<title>Cotejo</title>"
    } catch { $false }
}

if (& $Answers $Url) {
    Start-Process $Url
    exit
}

# The server keeps this window busy, so a job waits for it. The first run builds
# the interface, which may take minutes.
$null = Start-Job -ArgumentList $Url, $Answers.ToString() -ScriptBlock {
    param($Url, $Answers)
    $Check = [scriptblock]::Create($Answers)
    $Until = (Get-Date).AddMinutes(10)
    while ((Get-Date) -lt $Until) {
        if (& $Check $Url) { Start-Process $Url; return }
        Start-Sleep -Milliseconds 500
    }
}

try { & (Join-Path $PSScriptRoot "start.ps1") } catch { Write-Host $_ -ForegroundColor Red }

# Only reached when the server stopped by itself: keep the error on the screen.
Read-Host "Cotejo stopped: Enter closes this window / O Cotejo parou: Enter fecha esta janela"
