param([int]$Context = 32768, [switch]$NoModel)
$ErrorActionPreference = 'Stop'
$Root = Split-Path $PSScriptRoot -Parent
$Python = Join-Path $Root 'collector\.venv\Scripts\python.exe'
$Script = Join-Path $Root 'collector\eval\prompt_lab.py'
$LogFolder = Join-Path $Root 'logs\prompt-lab'
if (-not (Test-Path -LiteralPath $Python)) { throw 'Run scripts/setup.ps1 first.' }
New-Item -ItemType Directory -Force -Path $LogFolder | Out-Null
if (-not $NoModel) {
    $WslScript = (& wsl.exe -d Ubuntu-22.04 -- wslpath -a $Root.Replace('\','/')).Trim() + '/inference/install/prompt-lab-runtime.sh'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve repository path in WSL.' }
    & wsl.exe -d Ubuntu-22.04 -- bash $WslScript start $Context
    if ($LASTEXITCODE -ne 0) { throw 'Model startup failed; see the isolated model log.' }
    $Ready = $false
    for ($Try = 0; $Try -lt 45; $Try++) {
        try {
            $Models = Invoke-RestMethod -Uri 'http://127.0.0.1:8015/v1/models' -TimeoutSec 2
            if ($Models.data.id -contains 'qwen3.5-2b-prompt-lab') { $Ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $Ready) { throw 'Model not ready after startup; inspect /opt/media-models/prompt-lab/server.log.' }
}
$Manifest = & wsl.exe -d Ubuntu-22.04 -- cat /opt/media-models/prompt-lab/install-manifest.json
if ($LASTEXITCODE -eq 0) { [System.IO.File]::WriteAllText((Join-Path $LogFolder 'model-install.json'), ($Manifest -join [Environment]::NewLine), [System.Text.UTF8Encoding]::new($false)) }
try {
    $Existing = Invoke-RestMethod -Uri 'http://127.0.0.1:8016/api/health' -TimeoutSec 2
    if ($Existing.model -eq 'qwen3.5-2b-prompt-lab') {
        Write-Host 'Prompt Lab: http://127.0.0.1:8016 (already running)'
        exit 0
    }
    throw 'Port 8016 is occupied by another service.'
} catch {
    if ($_.Exception.Message -like 'Port 8016*') { throw }
}
$env:PYTHONIOENCODING = 'utf-8'
$Process = Start-Process -FilePath $Python -ArgumentList @('"' + $Script + '"', 'serve') -WorkingDirectory $Root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogFolder 'web.stdout.log') -RedirectStandardError (Join-Path $LogFolder 'web.stderr.log')
$Process.Id | Set-Content -LiteralPath (Join-Path $LogFolder 'web.pid') -Encoding ascii
for ($Try = 0; $Try -lt 15; $Try++) {
    try {
        $Status = Invoke-RestMethod -Uri 'http://127.0.0.1:8016/api/health' -TimeoutSec 3
        Write-Host ('Prompt Lab: http://127.0.0.1:8016 · model ready=' + $Status.ready)
        exit 0
    } catch { Start-Sleep -Seconds 1 }
}
throw 'Web startup failed; inspect logs/prompt-lab/web.stderr.log.'
