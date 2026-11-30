# Installs the Windows SDK that Chromium requires (build/vs_toolchain.py) when
# the hosted runner does not have it. Chromium 156 requires 10.0.28000.
$ErrorActionPreference = 'Stop'
$sdk = "${env:ProgramFiles(x86)}\Windows Kits\10\Include\10.0.28000.0\um\dcomp.h"
if (-not (Test-Path $sdk)) {
    $setup = Join-Path ([IO.Path]::GetTempPath()) 'winsdksetup.exe'
    Invoke-WebRequest 'https://go.microsoft.com/fwlink/?linkid=2370315' -OutFile $setup
    $process = Start-Process $setup -Wait -PassThru -ArgumentList @(
        '/features', 'OptionId.DesktopCPPx64', 'OptionId.DesktopCPPx86',
        'OptionId.DesktopCPParm64', 'OptionId.WindowsDesktopDebuggers',
        'OptionId.SigningTools', '/quiet', '/norestart', '/ceip', 'off')
    if ($process.ExitCode -ne 0) { throw "winsdksetup failed: $($process.ExitCode)" }
    if (-not (Test-Path $sdk)) { throw "Windows SDK 10.0.28000 headers missing after install" }
}
