param([switch]$SyncOnly)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'env.ps1')
$rootPath = 'D:\AUTHOR-HUYTKING'
Assert-ProjectPath (Join-Path $rootPath 'artifacts\STOP_SYNC')
Assert-ProjectPath (Join-Path $rootPath 'artifacts\STOP')
[System.IO.File]::WriteAllText((Join-Path $rootPath 'artifacts\STOP_SYNC'), [DateTimeOffset]::Now.ToString('o'))
if (-not $SyncOnly) { [System.IO.File]::WriteAllText((Join-Path $rootPath 'artifacts\STOP'), [DateTimeOffset]::Now.ToString('o')) }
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
        $projectProcess = Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue
        if ($projectProcess -and -not $projectProcess.WaitForExit(10000)) {
            $latest = Get-CimInstance -ClassName Win32_Process -Filter ('ProcessId = ' + $pidText) -ErrorAction SilentlyContinue
            $stillMatches = ($latest -and $latest.CommandLine -like ('*' + $kind.marker + '*'))
            if ($kind.file -eq 'agent.pid' -and $latest.CommandLine -notmatch '(?i)\s-m\s+auto_agent(?:\s|$)') { $stillMatches = $false }
            if ($stillMatches) { Stop-Process -Id ([int]$pidText) -ErrorAction Stop; Write-Output ('Stopped unresponsive verified project process ' + $pidText + '.') }
        } else { Write-Output ('Project process exited after its stop request: ' + $pidText + '.') }
    } elseif ($candidate) {
        Write-Output ('Skipped unrelated process with reused PID ' + $pidText + '.')
    }
}
