[CmdletBinding()]
param(
    [ValidateSet('sketchup','rhino','blender','revit','cad')][string[]]$Targets=@(),
    [ValidateSet('sketchup','rhino','blender','revit','cad')][string[]]$Exclude=@(),
    [switch]$Plan,
    [switch]$StartHosts,
    [ValidateSet('auto','file','interactive')][string]$CadBackend='auto',
    [string]$CadExecutable=''
)
$ErrorActionPreference='Stop'
# Configures only this extracted project and owned host entries.
# No vendor application, commercial license, user model or global AI trust is installed.
$arguments=@{Action='Install';CadBackend=$CadBackend}
if ($Targets.Count -gt 0) { $arguments.Targets=$Targets }
if ($Exclude.Count -gt 0) { $arguments.Exclude=$Exclude }
if ($Plan) { $arguments.Plan=$true }
if ($StartHosts) { $arguments.StartHosts=$true }
if ($CadExecutable) { $arguments.CadExecutable=$CadExecutable }
try {
    & (Join-Path $PSScriptRoot 'ArchJIA.Setup.ps1') @arguments
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
