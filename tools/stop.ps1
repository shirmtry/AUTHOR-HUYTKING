param([switch]$SyncOnly)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'env.ps1')
$rootPath = 'D:\AUTHOR-HUYTKING'
$processKinds = @(@{ file = 'auto_push.pid'; marker = (Join-Path $rootPath 'tools\auto_push.ps1') })
if (-not $SyncOnly) { $processKinds += @{ file = 'agent.pid'; marker = (Join-Path $rootPath 'venv\Scripts\python.exe') } }
foreach ($kind in $processKinds) {
    $pidPath = Join-Path $rootPath ('artifacts\' + $kind.file)
    if (-not (Test-Path -LiteralPath $pidPath)) { continue }
    $pidText = [System.IO.File]::ReadAllText($pidPath).Trim()
    if ($pidText -notmatch '^\d+$') { continue }
    $candidate = Get-CimInstance -ClassName Win32_Process -Filter ('ProcessId = ' + $pidText) -ErrorAction SilentlyContinue
    $matchesMarker = ($candidate -and $candidate.CommandLine -like ('*' + $kind.marker + '*'))
    if ($kind.file -eq 'agent.pid' -and $candidate.CommandLine -notmatch '(?i)\s-m\s+auto_agent(?:\s|$)') { $matchesMarker = $false }
    if ($matchesMarker) {
        Stop-Process -Id ([int]$pidText) -ErrorAction Stop
        Write-Output ('Stopped verified project process ' + $pidText + '.')
    } elseif ($candidate) {
        Write-Output ('Skipped unrelated process with reused PID ' + $pidText + '.')
    }
}
