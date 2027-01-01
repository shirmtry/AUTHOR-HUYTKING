$ErrorActionPreference = 'Stop'
. 'D:\AUTHOR-HUYTKING\tools\env.ps1'
. 'D:\AUTHOR-HUYTKING\tools\sync_common.ps1'
$scriptPaths = @('env.ps1', 'sync_common.ps1', 'auto_push.ps1', 'start.ps1', 'stop.ps1')
foreach ($scriptName in $scriptPaths) {
    $tokens = $null
    $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path 'D:\AUTHOR-HUYTKING\tools' $scriptName), [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count -gt 0) { throw ($scriptName + ': ' + ($parseErrors | Out-String)) }
}
if ((ConvertTo-NativeArgument 'alpha beta') -ne '"alpha beta"') { throw 'Argument with spaces was not quoted.' }
if ((ConvertTo-NativeArgument '') -ne '""') { throw 'Empty argument was not preserved.' }
if ((ConvertTo-NativeArgument 'plain') -ne 'plain') { throw 'Plain argument was changed.' }
foreach ($variableName in @('PYTHONPATH','PIP_CACHE_DIR','TMP','TEMP','HOME','USERPROFILE','APPDATA','LOCALAPPDATA','GIT_CONFIG_GLOBAL','GH_CONFIG_DIR','GOCACHE','GOPATH','npm_config_cache','XDG_CACHE_HOME')) {
    $variableValue = [Environment]::GetEnvironmentVariable($variableName)
    if (-not $variableValue.StartsWith('D:\AUTHOR-HUYTKING', [StringComparison]::OrdinalIgnoreCase)) { throw ('Environment escaped the project: ' + $variableName) }
}
$nativeResult = Invoke-ProjectGit -Executable 'D:\AUTHOR-HUYTKING\venv\Scripts\python.exe' -Root 'D:\AUTHOR-HUYTKING' -Arguments @('--version')
# Python rejects git-specific flags, and its nonzero exit must be reported without raising.
if ($nativeResult.exit_code -eq 0) { throw 'Native nonzero return was not preserved.' }
if ([string]::IsNullOrWhiteSpace($nativeResult.stderr)) { throw 'Native stderr was lost.' }
Write-Output 'PASS: PowerShell parse, native quoting, environment confinement, and native failure reporting.'

# Exercise the actual runspace worker with a local fake transport, without a network or repository mutation.
$fixtureRoot = Join-Path 'D:\AUTHOR-HUYTKING\.tmp' ('sync-test-' + [guid]::NewGuid().ToString('N'))
foreach ($relativeDirectory in @('tools','logs','artifacts','.tmp')) { New-Item -ItemType Directory -Path (Join-Path $fixtureRoot $relativeDirectory) -Force | Out-Null }
$fakeTransport = @'
$script:fakePushCount = 0
$script:fakeHash = ''
function Invoke-ProjectGit {
    param([string]$Executable, [string]$Root, [string[]]$Arguments, [int]$TimeoutSeconds = 25)
    [System.IO.File]::AppendAllText((Join-Path $Root 'artifacts\calls.jsonl'), (($Arguments | ConvertTo-Json -Compress) + [Environment]::NewLine))
    if ($Arguments[0] -eq 'push') {
        $script:fakePushCount++
        $script:fakeHash = ($Arguments[2] -split ':')[0]
        if ($script:fakePushCount -eq 1) {
            Start-Sleep -Milliseconds 300
            return @{exit_code=1; stdout=''; stderr='Simulated transient failure'}
        }
        return @{exit_code=0; stdout=''; stderr=''}
    }
    return @{exit_code=0; stdout=($script:fakeHash + [char]9 + 'refs/heads/main'); stderr=''}
}
'@
[System.IO.File]::WriteAllText((Join-Path $fixtureRoot 'tools\sync_common.ps1'), ([System.IO.File]::ReadAllText('D:\AUTHOR-HUYTKING\tools\sync_common.ps1') + [Environment]::NewLine + $fakeTransport))
$treeTokens = $null
$treeErrors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseFile('D:\AUTHOR-HUYTKING\tools\auto_push.ps1', [ref]$treeTokens, [ref]$treeErrors)
$workerAssignment = $tree.Find({ param($node) $node -is [System.Management.Automation.Language.AssignmentStatementAst] -and $node.Left -is [System.Management.Automation.Language.VariableExpressionAst] -and $node.Left.VariablePath.UserPath -eq 'workerScript' }, $true)
$workerExpression = $workerAssignment.Right.Find({param($node) $node -is [System.Management.Automation.Language.ScriptBlockExpressionAst]}, $true)
$workerBlock = $workerExpression.ScriptBlock.GetScriptBlock()
$queue = New-Object 'System.Collections.Concurrent.ConcurrentQueue[object]'
$queue.Enqueue(@{hash=('a' * 40); cycle=1})
$queue.Enqueue(@{hash=('b' * 40); cycle=2})
$signal = New-Object System.Threading.ManualResetEvent($false)
$workerHost = [PowerShell]::Create()
[void]$workerHost.AddScript($workerBlock.ToString()).AddArgument($fixtureRoot).AddArgument('fake-git-not-executed').AddArgument($queue).AddArgument($signal).AddArgument(0).AddArgument($false)
try {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    $workerHandle = $workerHost.BeginInvoke()
    if ($watch.ElapsedMilliseconds -gt 200) { throw 'Push worker blocked the caller at startup.' }
    $historyFile = Join-Path $fixtureRoot 'logs\push_history.jsonl'
    do {
        Start-Sleep -Milliseconds 50
        $historyLines = @()
        if (Test-Path -LiteralPath $historyFile) { $historyLines = [System.IO.File]::ReadAllLines($historyFile) }
    } while ($historyLines.Count -lt 2 -and $watch.Elapsed.TotalSeconds -lt 10 -and -not $workerHandle.IsCompleted)
    [void]$signal.Set()
    $workerHost.EndInvoke($workerHandle) | Out-Null
    if ($workerHost.HadErrors) { throw ($workerHost.Streams.Error | Out-String) }
    if ($historyLines.Count -ne 2) { throw 'The worker did not preserve one successful push per queued commit.' }
    $firstPush = $historyLines[0] | ConvertFrom-Json
    $secondPush = $historyLines[1] | ConvertFrom-Json
    if ($firstPush.hash -ne ('a' * 40) -or $secondPush.hash -ne ('b' * 40)) { throw 'The worker changed commit ordering.' }
    $calls = [System.IO.File]::ReadAllLines((Join-Path $fixtureRoot 'artifacts\calls.jsonl'))
    $pushCalls = @($calls | Where-Object { ($_ | ConvertFrom-Json)[0] -eq 'push' })
    if ($pushCalls.Count -ne 3) { throw 'The failed push was not retried exactly once.' }
    $syncState = [System.IO.File]::ReadAllText((Join-Path $fixtureRoot 'artifacts\sync_status.json')) | ConvertFrom-Json
    if ($syncState.state -ne 'pushed' -or $syncState.last_pushed_hash -ne ('b' * 40)) { throw 'Last verified push status is incorrect.' }
    Write-Output 'PASS: independent runspace, transient retry, commit ordering, separate pushes, and verified remote status.'
} finally {
    [void]$signal.Set()
    $workerHost.Stop()
    $workerHost.Dispose()
    $signal.Dispose()
}

$startTokens = $null
$startErrors = $null
$startTree = [System.Management.Automation.Language.Parser]::ParseFile('D:\AUTHOR-HUYTKING\tools\start.ps1', [ref]$startTokens, [ref]$startErrors)
$clearFunction = $startTree.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Clear-ProjectStopRequest' }, $true)
$clearBody = $clearFunction.Body.GetScriptBlock()
$rootPath = $fixtureRoot
$stopFixture = Join-Path $fixtureRoot 'artifacts\STOP'
$unrelatedFixture = Join-Path $fixtureRoot 'artifacts\keep.txt'
[System.IO.File]::WriteAllText($stopFixture, 'owned test sentinel')
[System.IO.File]::WriteAllText($unrelatedFixture, 'preserve this file')
& $clearBody 'STOP'
if (Test-Path -LiteralPath $stopFixture) { throw 'Owned stop sentinel was not cleared.' }
$invalidNameBlocked = $false
try { & $clearBody '..\keep.txt' } catch { $invalidNameBlocked = $true }
if (-not $invalidNameBlocked -or [System.IO.File]::ReadAllText($unrelatedFixture) -ne 'preserve this file') { throw 'Stop-sentinel cleanup affected another file.' }
Write-Output 'PASS: restart clears only an owned stop sentinel and rejects other filenames.'
