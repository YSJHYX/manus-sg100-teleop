param([string]$SdkRoot = "$env:USERPROFILE\Desktop\SG100_SDK_Publish")
$ErrorActionPreference = 'Stop'
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'checksums.json') -Raw | ConvertFrom-Json
foreach ($entry in $manifest.files.PSObject.Properties) {
    $p = Join-Path $PSScriptRoot $entry.Name
    if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.Value) { throw "Package hash mismatch: $p" }
}
$dll = Join-Path $SdkRoot 'lib\win-mingw32\libsg100_sdk.dll'
if ((Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLowerInvariant() -ne $manifest.sdk_mingw_dll_sha256) { throw 'SDK DLL differs from reviewed version' }
Copy-Item -LiteralPath $dll -Destination (Join-Path $PSScriptRoot 'bin\libsg100_sdk.dll') -Force
Write-Host 'PREPARED: continuous constrained IK sender/controller. J2 [-150, configured upper bound -65 or -40], post-IK offset 0, J1 [0,125], current1A.'
Write-Host 'No serial opened; old runtime directories untouched. Start BOTH new sender and new receiver.'
