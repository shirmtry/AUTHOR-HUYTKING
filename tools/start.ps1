param([switch]$NoSync, [switch]$SelfTest, [switch]$NoAgent, [switch]$Sandbox)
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
function Clear-ProjectStopRequest {
    param([ValidateSet('STOP', 'STOP_SYNC')][string]$Name)
    $sentinelPath = Join-Path $rootPath ('artifacts\' + $Name)
    Assert-ProjectPath $sentinelPath
    if (Test-Path -LiteralPath $sentinelPath -PathType Leaf) {
        $sentinel = Get-Item -LiteralPath $sentinelPath -Force
        if (($sentinel.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw ('Refusing a linked stop sentinel: ' + $sentinelPath) }
        [System.IO.File]::Delete($sentinelPath)
    }
}
if (-not $NoSync -and -not (Test-ProjectProcess (Join-Path $rootPath 'artifacts\auto_push.pid') (Join-Path $rootPath 'tools\auto_push.ps1'))) {
    Clear-ProjectStopRequest 'STOP_SYNC'
    $sessionLauncher = Start-Process -FilePath $pythonPath -ArgumentList @((Join-Path $rootPath 'tools\repo_session.py'), '--start-sync') -WorkingDirectory $rootPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $rootPath 'logs\repo_session_stdout.log') -RedirectStandardError (Join-Path $rootPath 'logs\repo_session_stderr.log') -Wait -PassThru
    if ($sessionLauncher.ExitCode -ne 0) { Write-Output 'GitHub session setup reported an issue; see logs\repo_session_stdout.log. The retry worker may still be running.' }
}
if (-not $NoAgent -and -not (Test-ProjectProcess (Join-Path $rootPath 'artifacts\agent.pid') $pythonPath)) {
    Clear-ProjectStopRequest 'STOP'
    $agentArguments = @('-m', 'auto_agent')
    if ($Sandbox) { $agentArguments += '--sandbox' }
    $agentProcess = Start-Process -FilePath $pythonPath -ArgumentList $agentArguments -WorkingDirectory $rootPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $rootPath 'logs\agent_stdout.log') -RedirectStandardError (Join-Path $rootPath 'logs\agent_stderr.log') -PassThru
    [System.IO.File]::WriteAllText((Join-Path $rootPath 'artifacts\agent.pid'), [string]$agentProcess.Id)
}
Write-Output 'AUTHOR-HUYTKING background processes started. Runtime output: D:\AUTHOR-HUYTKING\logs.'
