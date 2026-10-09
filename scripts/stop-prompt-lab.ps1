$ErrorActionPreference = 'Stop'
$Root = Split-Path $PSScriptRoot -Parent
$PidFile = Join-Path $Root 'logs\prompt-lab\web.pid'
$Script = Join-Path $Root 'collector\eval\prompt_lab.py'
if (Test-Path -LiteralPath $PidFile) {
    $LabPid = [int](Get-Content -LiteralPath $PidFile -Raw)
    $Process = Get-CimInstance Win32_Process -Filter "ProcessId=$LabPid"
    if ($Process) {
        if (-not $Process.CommandLine.Contains($Script)) { throw 'PID does not belong to Prompt Lab; refusing to stop it.' }
        Stop-Process -Id $LabPid
    }
    Remove-Item -LiteralPath $PidFile
}
$WslScript = (& wsl.exe -d Ubuntu-22.04 -- wslpath -a $Root.Replace('\','/')).Trim() + '/inference/install/prompt-lab-runtime.sh'
& wsl.exe -d Ubuntu-22.04 -- bash $WslScript stop
if ($LASTEXITCODE -ne 0) { throw 'Could not stop the isolated model.' }
Write-Host 'Prompt Lab stopped. Existing production services were not targeted.'
