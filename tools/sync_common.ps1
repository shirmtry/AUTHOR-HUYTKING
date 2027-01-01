function ConvertTo-NativeArgument {
    param([AllowEmptyString()][string]$Value)
    if ($Value.Length -gt 0 -and $Value -notmatch '[\s"]') { return $Value }
    $escapedValue = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escapedValue = [regex]::Replace($escapedValue, '(\\+)$', '$1$1')
    return '"' + $escapedValue + '"'
}

function Invoke-ProjectGit {
    param([string]$Executable, [string]$Root, [string[]]$Arguments, [int]$TimeoutSeconds = 25)
    $processInfo = New-Object System.Diagnostics.ProcessStartInfo
    $processInfo.FileName = $Executable
    $allArguments = @('-c', ('core.hooksPath=' + (Join-Path $Root 'tools\no-hooks')), '-c', 'core.fsmonitor=false', '-c', 'credential.helper=') + $Arguments
    $processInfo.Arguments = ($allArguments | ForEach-Object { ConvertTo-NativeArgument $_ }) -join ' '
    $processInfo.WorkingDirectory = $Root
    $processInfo.UseShellExecute = $false
    $processInfo.CreateNoWindow = $true
    $processInfo.RedirectStandardOutput = $true
    $processInfo.RedirectStandardError = $true
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $processInfo
    try {
        [void]$process.Start()
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            $process.Kill()
            $process.WaitForExit()
            return @{ exit_code = 124; stdout = ''; stderr = 'Git command timed out.' }
        }
        return @{ exit_code = $process.ExitCode; stdout = $stdoutTask.Result.Trim(); stderr = $stderrTask.Result.Trim() }
    } finally { $process.Dispose() }
}

function Write-SyncError {
    param([string]$Root, [string]$Message)
    $line = '[' + [DateTimeOffset]::Now.ToString('o') + '] ' + $Message + [Environment]::NewLine
    for ($writeAttempt = 0; $writeAttempt -lt 10; $writeAttempt++) {
        try {
            [System.IO.File]::AppendAllText((Join-Path $Root 'logs\push_errors.log'), $line, (New-Object System.Text.UTF8Encoding($false)))
            return
        } catch [System.IO.IOException] {
            if ($writeAttempt -eq 9) { throw }
            [System.Threading.Thread]::Sleep(20)
        }
    }
}

function Write-SyncStatus {
    param([string]$Root, [hashtable]$Status)
    $destination = Join-Path $Root 'artifacts\sync_status.json'
    $temporaryPath = Join-Path $Root ('.tmp\sync_status_' + [guid]::NewGuid().ToString('N') + '.json')
    [System.IO.File]::WriteAllText($temporaryPath, ($Status | ConvertTo-Json -Depth 8), (New-Object System.Text.UTF8Encoding($false)))
    if ([System.IO.File]::Exists($destination)) {
        [System.IO.File]::Replace($temporaryPath, $destination, [NullString]::Value)
    } else {
        [System.IO.File]::Move($temporaryPath, $destination)
    }
}
