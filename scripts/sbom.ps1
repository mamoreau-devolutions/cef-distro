# Writes the SPDX SBOM of a finished build tree with scripts/sbom.py, scanning
# the GN target that produces the shipped CEF library.
param(
    [Parameter(Mandatory)][string]$Directory,
    [Parameter(Mandatory)][ValidateSet('linux-x64', 'linux-arm64', 'windows-x64', 'windows-arm64', 'macos-x64', 'macos-arm64')][string]$Target,
    [Parameter(Mandatory)][string]$Revision,
    [Parameter(Mandatory)][string]$Repository,
    [Parameter(Mandatory)][string]$Output
)

$ErrorActionPreference = 'Stop'
if ($Revision -cnotmatch '^[0-9a-f]{40}$') { throw 'Expected a full repository commit SHA' }
$Directory = (Resolve-Path -LiteralPath $Directory).ProviderPath
$platform, $arch = $Target.Split('-')
. (Join-Path $PSScriptRoot 'build-env.ps1')
# gn desc evaluates the build files, which needs the same environment as the build.
Set-CefBuildEnvironment $Directory $Target
$repo = Split-Path $PSScriptRoot -Parent
# The commit time, so the same commit and tree always give the same document.
$time = & git -C $repo log -1 --format=%ct $Revision
if ($LASTEXITCODE -ne 0) { throw "Cannot read the time of commit $Revision" }
$created = [DateTimeOffset]::FromUnixTimeSeconds([long]$time).UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
$src = Join-Path $Directory 'chromium' 'src'
$gnTarget = if ($platform -eq 'macos') { '//cef:cef_framework' } else { '//cef:libcef' }
& python (Join-Path $PSScriptRoot 'sbom.py') --src $src --out-dir (Join-Path $src 'out' "Release_GN_$arch") `
    --gn-target $gnTarget --target $Target --pins (Join-Path $repo 'pins.json') --revision $Revision `
    --repository $Repository --created $created --output $Output
if ($LASTEXITCODE -ne 0) { throw "sbom.py failed with exit code $LASTEXITCODE" }
