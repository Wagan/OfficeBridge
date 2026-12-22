# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
param(
    [string]$Compiler = "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe",
    [string]$Python = "python.exe"
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$version = (Get-Content "$root\packaging\release\components.json" -Raw | ConvertFrom-Json).agent.version
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid version' }
if ((Get-FileHash -LiteralPath $Compiler).Hash -ne 'E0F9F1DC32032650C6629F6DEE41EB6D20BA140E4E3C07C25D8A24F9BA781644') {
    throw 'Expected the approved Inno Setup 7.1.1 x64 compiler.'
}
if ((& $Compiler --version) -ne '7.1.1') { throw 'Unexpected compiler version' }
$work = Join-Path $root 'build'
$dist = Join-Path $root 'dist'
$venv = Join-Path $work ("venv-" + [guid]::NewGuid().ToString('N'))
$py = "$venv\Scripts\python.exe"
$payload = "$dist\OfficeBridgeAgent"
$release = "$dist\release"
$setup = "$release\OfficeBridge-Agent-$version-win-x64-Setup.exe"
if ((Test-Path $payload) -or (Test-Path $setup)) { throw 'Archive the previous output before building.' }
function Assert-BuildResult {
    if ($LASTEXITCODE -ne 0) { throw "Build step failed ($LASTEXITCODE)" }
}
& $Python -I -m venv $venv
Assert-BuildResult
& $py -I -c "import sys,platform,ssl,tkinter; assert sys.prefix!=sys.base_prefix and sys.version_info[:3]==(3,12,10) and platform.machine()=='AMD64' and sys.maxsize>2**32 and tkinter.Tcl().eval('info patchlevel')=='8.6.15' and ssl.OPENSSL_VERSION_INFO[:4]==(3,0,0,16)"
Assert-BuildResult
& $py -I -m pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r "$PSScriptRoot\requirements-build.txt"
Assert-BuildResult
& $py -I -m pip --disable-pip-version-check check
Assert-BuildResult
& $py -I -B "$root\officebridge_i18n.py" --check
Assert-BuildResult

$env:OB_ISCC = (Resolve-Path $Compiler).Path
$env:PYINSTALLER_CONFIG_DIR = "$work\cache"
& $py -I -B -m PyInstaller --clean --log-level WARN --workpath "$work\freeze" --distpath $dist "$PSScriptRoot\agent.spec"
Assert-BuildResult
[void][IO.Directory]::CreateDirectory($release)
& $Compiler --quiet --no-ide-signtools --no-signing "--define=AgentVersion=$version" "--define=Payload=$payload" "--output-dir=$release" "$PSScriptRoot\agent.iss"
Assert-BuildResult
$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $(Split-Path $setup -Leaf)" | Set-Content -Encoding Ascii -LiteralPath "$setup.sha256"
Get-Item -LiteralPath $setup | Select-Object FullName,Length
Write-Output "SHA-256 $hash"
