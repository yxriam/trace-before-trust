param([string]$Message = '', [switch]$CheckOnly, [switch]$Push)
$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$TaskRoot = Split-Path $PSScriptRoot -Parent
$TaskPython = Join-Path $TaskRoot 'collector\.venv\Scripts\python.exe'
$TaskScript = Join-Path $PSScriptRoot 'auto-commit-prompt-lab.py'
if (-not (Test-Path -LiteralPath $TaskPython)) { throw 'Run scripts/setup.ps1 first.' }
$TaskArguments = @($TaskScript, '--repo', $TaskRoot)
if ($Message) { $TaskArguments += @('--message', $Message) }
if ($CheckOnly) { $TaskArguments += '--check-only' }
if ($Push) { $TaskArguments += '--push' }
$env:PYTHONIOENCODING = 'utf-8'
& $TaskPython @TaskArguments
exit $LASTEXITCODE
