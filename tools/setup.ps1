param([switch]$SkipPackages)
$ErrorActionPreference = 'Stop'
$rootPath = 'D:\AUTHOR-HUYTKING'
New-Item -ItemType Directory -Path $rootPath -Force | Out-Null
. (Join-Path $PSScriptRoot 'env.ps1')
$portablePython = Join-Path $rootPath 'tools\python\python.exe'
$venvPython = Join-Path $rootPath 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $portablePython -PathType Leaf)) {
    throw 'Place a complete portable Windows CPython distribution at D:\AUTHOR-HUYTKING\tools\python first. The embeddable package does not include venv.'
}
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & $portablePython -m venv (Join-Path $rootPath 'venv')
    if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
}
if (-not $SkipPackages) {
    & (Join-Path $rootPath 'venv\Scripts\pip.exe') install --no-cache-dir --target=(Join-Path $rootPath 'venv\Lib\site-packages') -r (Join-Path $rootPath 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
Write-Output 'Portable Windows environment is ready at D:\AUTHOR-HUYTKING.'
