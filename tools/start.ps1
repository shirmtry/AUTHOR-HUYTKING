param([switch]$NoSync, [switch]$SelfTest, [switch]$NoAgent)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'env.ps1')
$rootPath = 'D:\AUTHOR-HUYTKING'
$pythonPath = Join-Path $rootPath 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) { throw 'Missing project venv interpreter. Run tools\setup.ps1 first.' }
if ($SelfTest) {
    & $pythonPath -m auto_agent --self-test
    exit $LASTEXITCODE
}
function Test-ProjectProcess {
    param([string]$PidPath, [string]$Marker)
    if (-not (Test-Path -LiteralPath $PidPath)) { return $false }
    $value = [System.IO.File]::ReadAllText($PidPath).Trim()
    if ($value -notmatch '^\d+$') { return $false }
    $candidate = Get-CimInstance -ClassName Win32_Process -Filter ("ProcessId = " + $value) -ErrorAction SilentlyContinue
    $matchesMarker = ($candidate -and $candidate.CommandLine -like ('*' + $Marker + '*'))
    if ($Marker -eq $pythonPath) { return ($matchesMarker -and $candidate.CommandLine -match '(?i)\s-m\s+auto_agent(?:\s|$)') }
    return $matchesMarker
}
if (-not $NoSync -and -not (Test-ProjectProcess (Join-Path $rootPath 'artifacts\auto_push.pid') (Join-Path $rootPath 'tools\auto_push.ps1'))) {
    Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $rootPath 'tools\auto_push.ps1')) -WorkingDirectory $rootPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $rootPath 'logs\sync_stdout.log') -RedirectStandardError (Join-Path $rootPath 'logs\sync_stderr.log') | Out-Null
}
if (-not $NoAgent -and -not (Test-ProjectProcess (Join-Path $rootPath 'artifacts\agent.pid') $pythonPath)) {
    $agentProcess = Start-Process -FilePath $pythonPath -ArgumentList @('-m', 'auto_agent') -WorkingDirectory $rootPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $rootPath 'logs\agent_stdout.log') -RedirectStandardError (Join-Path $rootPath 'logs\agent_stderr.log') -PassThru
    [System.IO.File]::WriteAllText((Join-Path $rootPath 'artifacts\agent.pid'), [string]$agentProcess.Id)
}
Write-Output 'AUTHOR-HUYTKING background processes started. Runtime output: D:\AUTHOR-HUYTKING\logs.'
