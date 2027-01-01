param(
    [switch]$Once,
    [ValidateRange(1, 86400)][int]$IntervalSeconds = 30,
    [ValidateRange(1, 3600)][int]$RetrySeconds = 5
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'env.ps1')
. (Join-Path $PSScriptRoot 'sync_common.ps1')
$rootPath = 'D:\AUTHOR-HUYTKING'
$syncStopPath = Join-Path $rootPath 'artifacts\STOP_SYNC'
$lockPath = Join-Path $rootPath 'artifacts\auto_push.lock'
$lockStream = $null
$worker = $null
$workerAsync = $null
$stopSignal = New-Object System.Threading.ManualResetEvent($false)
$pending = New-Object 'System.Collections.Concurrent.ConcurrentQueue[object]'
$onceSucceeded = $false
try {
    try { $lockStream = [System.IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { throw 'Another auto_push instance is running or its lock cannot be acquired.' }
    [System.IO.File]::WriteAllText((Join-Path $rootPath 'artifacts\auto_push.pid'), [string]$PID)
    $completedHashes = @{}
    $historyPath = Join-Path $rootPath 'logs\push_history.jsonl'
    if (Test-Path -LiteralPath $historyPath) {
        foreach ($historyLine in [System.IO.File]::ReadAllLines($historyPath)) {
            try { $completedHashes[($historyLine | ConvertFrom-Json).hash] = $true } catch { }
        }
    }
    $queuePath = Join-Path $rootPath 'artifacts\push_queue.jsonl'
    if (Test-Path -LiteralPath $queuePath) {
        foreach ($queuedLine in [System.IO.File]::ReadAllLines($queuePath)) {
            try {
                $queuedItem = $queuedLine | ConvertFrom-Json
                if ($queuedItem.hash -match '^[0-9a-f]{40,64}$' -and -not $completedHashes.ContainsKey($queuedItem.hash)) {
                    $pending.Enqueue(@{ hash = $queuedItem.hash; cycle = $queuedItem.cycle })
                }
            } catch { Write-SyncError -Root $rootPath -Message 'Ignored a malformed line in the persistent push queue.' }
        }
    }
    $gitExecutable = @((Join-Path $rootPath 'tools\git\cmd\git.exe'), (Join-Path $rootPath 'tools\git\git.exe')) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    $workerScript = {
        param($Root, $GitExecutable, $Queue, $StopSignal, $RetryDelay, $OneAttempt)
        . (Join-Path $Root 'tools\sync_common.ps1')
        $lastPush = $null
        $lastHash = $null
        while (-not $StopSignal.WaitOne(0)) {
            $item = $null
            if (-not $Queue.TryDequeue([ref]$item)) {
                if ($OneAttempt) { break }
                [void]$StopSignal.WaitOne(100)
                continue
            }
            do {
                $success = $false
                try {
                    $push = Invoke-ProjectGit -Executable $GitExecutable -Root $Root -Arguments @('push', 'origin', ($item.hash + ':refs/heads/main'))
                    $detail = $push.stderr
                    if ($push.exit_code -eq 0) {
                        $remote = Invoke-ProjectGit -Executable $GitExecutable -Root $Root -Arguments @('ls-remote', '--exit-code', 'origin', 'refs/heads/main')
                        $remoteHash = ($remote.stdout -split '\s+')[0]
                        $success = ($remote.exit_code -eq 0 -and $remoteHash -eq $item.hash)
                        if (-not $success) { $detail = 'Push returned success but the remote hash did not match the queued commit.' }
                    }
                } catch { $detail = $_.Exception.Message }
                if ($success) {
                    $lastPush = [DateTimeOffset]::Now.ToString('o')
                    $lastHash = $item.hash
                    Write-SyncStatus -Root $Root -Status @{ state = 'pushed'; last_pushed_hash = $lastHash; last_pushed_commit = $lastHash; last_push_at = $lastPush; cycle = $item.cycle; pending_count = $Queue.Count; touched_c_drive = $false; used_linux = $false; audit_scope = 'explicit project file IO' }
                    [System.IO.File]::AppendAllText((Join-Path $Root 'logs\push_history.jsonl'), ((@{ hash = $lastHash; pushed_at = $lastPush; cycle = $item.cycle } | ConvertTo-Json -Compress) + [Environment]::NewLine), (New-Object System.Text.UTF8Encoding($false)))
                } else {
                    Write-SyncError -Root $Root -Message ('Push failed for ' + $item.hash + ': ' + $detail)
                    Write-SyncStatus -Root $Root -Status @{ state = 'retrying'; queued_hash = $item.hash; last_pushed_hash = $lastHash; last_pushed_commit = $lastHash; last_push_at = $lastPush; pending_count = $Queue.Count; error = $detail; touched_c_drive = $false; used_linux = $false; audit_scope = 'explicit project file IO' }
                    if (-not $OneAttempt) { [void]$StopSignal.WaitOne($RetryDelay * 1000) }
                }
                if ($OneAttempt -and -not $success) { return $false }
            } while (-not $success -and -not $OneAttempt -and -not $StopSignal.WaitOne(0))
        }
        if ($OneAttempt) { return $success }
    }
    if ($gitExecutable) {
        $worker = [PowerShell]::Create()
        [void]$worker.AddScript($workerScript.ToString()).AddArgument($rootPath).AddArgument($gitExecutable).AddArgument($pending).AddArgument($stopSignal).AddArgument($RetrySeconds).AddArgument($false)
        if (-not $Once) { $workerAsync = $worker.BeginInvoke() }
    }
    $nextTick = [DateTime]::UtcNow
    $tick = 0
    do {
        if (Test-Path -LiteralPath $syncStopPath -PathType Leaf) { [void]$stopSignal.Set(); break }
        $tick++
        try {
            if (-not $gitExecutable) { throw 'Project-local git.exe is missing; install it below tools\git.' }
            if (-not (Test-Path -LiteralPath (Join-Path $rootPath '.git'))) { throw 'Project git repository has not been initialized.' }
            $cycle = $tick
            $verdict = 'WRONG'
            $statePath = Join-Path $rootPath 'logs\state.json'
            if (Test-Path -LiteralPath $statePath) {
                try {
                    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
                    if ($null -ne $state.cycle) { $cycle = $state.cycle }
                    if ($state.verdict -in @('CORRECT', 'WRONG')) { $verdict = $state.verdict }
                } catch { Write-SyncError -Root $rootPath -Message ('State could not be read: ' + $_.Exception.Message) }
            }
            $timestamp = [DateTimeOffset]::Now.ToString('o')
            $add = Invoke-ProjectGit -Executable $gitExecutable -Root $rootPath -Arguments @('add', '-A')
            if ($add.exit_code -ne 0) { throw ('git add failed: ' + $add.stderr) }
            $commit = Invoke-ProjectGit -Executable $gitExecutable -Root $rootPath -Arguments @('commit', '--allow-empty', '-m', "auto: cycle=$cycle verdict=$verdict ts=$timestamp")
            if ($commit.exit_code -ne 0) { throw ('git commit failed: ' + $commit.stderr) }
            $head = Invoke-ProjectGit -Executable $gitExecutable -Root $rootPath -Arguments @('rev-parse', 'HEAD')
            if ($head.exit_code -ne 0 -or $head.stdout -notmatch '^[0-9a-f]{40,64}$') { throw 'Could not read the new commit hash.' }
            $queueItem = @{ hash = $head.stdout; cycle = $cycle }
            [System.IO.File]::AppendAllText($queuePath, (($queueItem | ConvertTo-Json -Compress) + [Environment]::NewLine), (New-Object System.Text.UTF8Encoding($false)))
            $pending.Enqueue($queueItem)
            if ($Once) {
                $onceSucceeded = [bool](& $workerScript $rootPath $gitExecutable $pending $stopSignal $RetrySeconds $true)
            }
        } catch {
            Write-SyncError -Root $rootPath -Message $_.Exception.Message
            Write-SyncStatus -Root $rootPath -Status @{ state = 'error'; error = $_.Exception.Message; observed_at = [DateTimeOffset]::Now.ToString('o'); touched_c_drive = $false; used_linux = $false; audit_scope = 'explicit project file IO' }
        }
        if ($Once) { break }
        $nextTick = $nextTick.AddSeconds($IntervalSeconds)
        $remaining = [int][Math]::Max(0, ($nextTick - [DateTime]::UtcNow).TotalMilliseconds)
        while ($remaining -gt 0 -and -not $stopSignal.WaitOne(0)) {
            if (Test-Path -LiteralPath $syncStopPath -PathType Leaf) { [void]$stopSignal.Set(); break }
            [void]$stopSignal.WaitOne([Math]::Min(1000, $remaining))
            $remaining = [int][Math]::Max(0, ($nextTick - [DateTime]::UtcNow).TotalMilliseconds)
        }
    } while (-not $stopSignal.WaitOne(0))
} finally {
    [void]$stopSignal.Set()
    if ($worker) {
        if ($workerAsync -and $workerAsync.IsCompleted) { $worker.EndInvoke($workerAsync) | Out-Null }
        $worker.Stop()
        $worker.Dispose()
    }
    $stopSignal.Dispose()
    if ($lockStream) { $lockStream.Dispose() }
}
if ($Once -and -not $onceSucceeded) { exit 1 }
