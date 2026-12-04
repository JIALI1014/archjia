[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$RevitInstallDir,[string]$BuildTag='')
$ErrorActionPreference='Stop'
if ($BuildTag -and $BuildTag -notmatch '^[A-Za-z0-9_-]{1,60}$') {throw 'Invalid build tag'}
$buildSuffix=if ($BuildTag) {'-'+$BuildTag} else {''}
$apiPath=Join-Path $RevitInstallDir 'RevitAPI.dll'
$apiUiPath=Join-Path $RevitInstallDir 'RevitAPIUI.dll'
if (!(Test-Path -LiteralPath $apiPath -PathType Leaf) -or !(Test-Path -LiteralPath $apiUiPath -PathType Leaf)) { throw 'HOST_SDK_MISSING: provide the matching Revit installation directory.' }
$apiVersion=[Reflection.AssemblyName]::GetAssemblyName($apiPath).Version
$uiVersion=[Reflection.AssemblyName]::GetAssemblyName($apiUiPath).Version
if ($apiVersion.Major -lt 18 -or $apiVersion.Major -gt 27 -or $apiVersion.Major -ne $uiVersion.Major) { throw ('SDK_VERSION_UNSUPPORTED: expected matching API/UI major 18..27; supplied '+$apiVersion.Major+'.') }
$year=2000+$apiVersion.Major
if ($apiVersion.Major -le 24) {
    $runtime='netframework'
    $compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (!(Test-Path -LiteralPath $compiler -PathType Leaf)) { throw 'FRAMEWORK_COMPILER_MISSING: .NET Framework C# compiler is required.' }
    $outputPath=Join-Path $PSScriptRoot ('deployment\'+$year+'-'+$runtime+$buildSuffix)
    New-Item -ItemType Directory -Path $outputPath -Force | Out-Null
    $assemblyPath=Join-Path $outputPath 'ArchJIA.Revit.dll'
    & $compiler /nologo /target:library ('/out:'+$assemblyPath) ('/reference:'+$apiPath) ('/reference:'+$apiUiPath) /reference:System.Core.dll /reference:System.Web.Extensions.dll (Join-Path $PSScriptRoot 'Bridge.Framework.cs')
} else {
    $profile=Join-Path $RevitInstallDir 'Revit.runtimeconfig.json'
    if (!(Test-Path -LiteralPath $profile -PathType Leaf)) { throw 'RUNTIME_PROFILE_MISSING: inspect the installed Revit runtime; no runtime is guessed from its year.' }
    $config=Get-Content -LiteralPath $profile -Raw | ConvertFrom-Json
    $runtime=[string]$config.runtimeOptions.tfm
    if ($runtime -notin @('net8.0','net10.0')) { throw ('RUNTIME_UNSUPPORTED: matching net8.0/net10.0 host profile required; got '+$runtime) }
    $dotnet=Join-Path $env:ProgramFiles 'dotnet\dotnet.exe'
    if (!(Test-Path -LiteralPath $dotnet -PathType Leaf)) { throw 'DOTNET_SDK_MISSING: runtimes alone cannot compile the bridge.' }
    $major=if ($runtime -eq 'net10.0') {10} else {8}
    $sdks=& $dotnet --list-sdks
    if ($LASTEXITCODE -ne 0 -or !($sdks | Where-Object { $_ -match '^([0-9]+)\.' -and [int]$Matches[1] -ge $major })) { throw ('DOTNET_SDK_MISSING: install a matching .NET '+$major+' SDK to build this profile.') }
    $outputPath=Join-Path $PSScriptRoot ('deployment\'+$year+'-'+$runtime+$buildSuffix)
    $assemblyPath=Join-Path $outputPath 'ArchJIA.Revit.dll'
    & $dotnet build (Join-Path $PSScriptRoot 'ArchJIA.Revit.csproj') --configuration Release --output $outputPath ('-p:TargetFramework='+$runtime+'-windows') ('-p:RevitInstallDir='+[IO.Path]::GetFullPath($RevitInstallDir))
}
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $assemblyPath -PathType Leaf)) { throw 'BUILD_FAILED: no add-in was installed; inspect compiler diagnostics.' }
$manifestPath=Join-Path $outputPath 'ArchJIA.Revit.addin'
$manifest=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'ArchJIA.Revit.addin.template')).Replace('__ABSOLUTE_ASSEMBLY_PATH__',[Security.SecurityElement]::Escape($assemblyPath))
[xml]$verifiedManifest=$manifest
[IO.File]::WriteAllText($manifestPath,$manifest,(New-Object Text.UTF8Encoding($false)))
$root=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$nativeConfig=Join-Path $root 'state\native\bridge.json'
if (Test-Path -LiteralPath $nativeConfig -PathType Leaf) { Copy-Item -LiteralPath $nativeConfig -Destination (Join-Path $outputPath 'bridge.json') }
$record=@{ok=$true;status='BUILT_NOT_INSTALLED';host_year=$year;api_version=$apiVersion.ToString();runtime=$runtime;assembly=$assemblyPath;assembly_sha256=(Get-FileHash -LiteralPath $assemblyPath -Algorithm SHA256).Hash.ToLowerInvariant();manifest=$manifestPath;source_sha256=(Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $(if ($apiVersion.Major -le 24) {'Bridge.Framework.cs'} else {'Bridge.cs'})) -Algorithm SHA256).Hash.ToLowerInvariant();host_loaded=$false;live_verified=$false}
$json=$record | ConvertTo-Json -Depth 8
[IO.File]::WriteAllText((Join-Path $outputPath 'build-receipt.json'),$json,(New-Object Text.UTF8Encoding($false)))
$json
