$ErrorActionPreference = 'Stop'
$projectRoot = 'D:\AUTHOR-HUYTKING'
function Assert-ProjectPath {
    param([string]$Path)
    $absolutePath = [System.IO.Path]::GetFullPath($Path)
    if ($absolutePath -ne $projectRoot -and -not $absolutePath.StartsWith($projectRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'A requested path is outside the project directory.' }
    $ancestorPath = $absolutePath
    while ($ancestorPath -and $ancestorPath.Length -ge $projectRoot.Length) {
        if (Test-Path -LiteralPath $ancestorPath) {
            $ancestor = Get-Item -LiteralPath $ancestorPath -Force
            if (($ancestor.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw ('A project path uses a link or junction: ' + $ancestorPath) }
        }
        if ($ancestorPath -eq $projectRoot) { break }
        $ancestorPath = [System.IO.Path]::GetDirectoryName($ancestorPath)
    }
}
Assert-ProjectPath $projectRoot
if (-not (Test-Path -LiteralPath $projectRoot -PathType Container)) {
    throw 'The required project directory D:\AUTHOR-HUYTKING does not exist.'
}
$env:PYTHONPATH = $projectRoot + ';' + (Join-Path $projectRoot 'src')
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PIP_CACHE_DIR = Join-Path $projectRoot '.cache\pip'
$env:PIP_CONFIG_FILE = Join-Path $projectRoot 'pip.ini'
$env:TMP = Join-Path $projectRoot '.tmp'
$env:TEMP = $env:TMP
$env:HOME = Join-Path $projectRoot 'home'
$env:USERPROFILE = $env:HOME
$env:APPDATA = Join-Path $projectRoot 'home\AppData\Roaming'
$env:LOCALAPPDATA = Join-Path $projectRoot 'home\AppData\Local'
$env:GIT_CONFIG_GLOBAL = Join-Path $projectRoot '.gitconfig'
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'Never'
$env:GH_CONFIG_DIR = Join-Path $projectRoot 'home\gh'
$env:GOCACHE = Join-Path $projectRoot '.gocache'
$env:GOPATH = Join-Path $projectRoot '.gopath'
$env:npm_config_cache = Join-Path $projectRoot '.npm'
$env:XDG_CACHE_HOME = Join-Path $projectRoot '.cache'
foreach ($directoryPath in @($env:PIP_CACHE_DIR, $env:TMP, $env:APPDATA, $env:LOCALAPPDATA, $env:GH_CONFIG_DIR, $env:GOCACHE, $env:GOPATH, $env:npm_config_cache, $env:XDG_CACHE_HOME, (Join-Path $projectRoot 'logs'), (Join-Path $projectRoot 'artifacts'), (Join-Path $projectRoot 'tools\no-hooks'))) {
    Assert-ProjectPath $directoryPath
    New-Item -ItemType Directory -Path $directoryPath -Force | Out-Null
}
Set-Location -LiteralPath $projectRoot
