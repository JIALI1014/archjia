[CmdletBinding()]
param(
    [ValidateSet('Install','Check','Repair')][string]$Action='Install',
    [ValidateSet('sketchup','rhino','blender','revit','cad')][string[]]$Targets=@(),
    [ValidateSet('sketchup','rhino','blender','revit','cad')][string[]]$Exclude=@(),
    [switch]$StartHosts,
    [switch]$Plan,
    [ValidateSet('auto','file','interactive')][string]$CadBackend='',
    [string]$CadExecutable=''
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$OutputEncoding=[Console]::OutputEncoding
$python=Join-Path $PSScriptRoot 'runtime\python\python.exe'
$connect=Join-Path $PSScriptRoot 'scripts\connect_hosts.py'
$env:PYTHONDONTWRITEBYTECODE='1'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { Write-Error 'ArchJIA embedded Python is missing. Extract the entire ZIP before configuring.'; exit 1 }
$selected=@($Targets | Where-Object { $_ -notin $Exclude })
if ($Targets.Count -gt 0 -and $selected.Count -eq 0) { Write-Error 'All requested host targets were excluded.'; exit 1 }
$deployExit=0
if ($Action -ne 'Check' -and -not $Plan) {
    & $python -X utf8 -B (Join-Path $PSScriptRoot 'scripts\setup.py') --skills
    if ($LASTEXITCODE -ne 0) { exit 1 }
}
if ($Plan -or $Targets.Count -eq 0) {
    $planArgs=@('plan')
    if ($Targets.Count -gt 0) { $planArgs+=@('--hosts')+$Targets }
    else { $planArgs+=@('--auto-targets') }
    if ($Exclude.Count -gt 0) { $planArgs+=@('--exclude')+$Exclude }
    if ($CadBackend) { $planArgs+=@('--cad-backend',$CadBackend) }
    if ($CadExecutable) { $planArgs+=@('--cad-executable',$CadExecutable) }
    $planRaw=& $python -X utf8 -B $connect @planArgs
    $planExit=$LASTEXITCODE
    Write-Output $planRaw
    if ($planExit -eq 1) { exit 1 }
    try { $selection=($planRaw -join "`n") | ConvertFrom-Json }
    catch { Write-Error 'ArchJIA discovery did not return a readable setup plan.'; exit 1 }
    $selected=@($selection.selected_hosts)
    if ($selected.Count -eq 0) { exit 2 }
    if ($Plan) { exit 2 }
    if ($selection.cad_backend -and (-not $CadBackend -or $CadBackend -eq 'auto')) { $CadBackend=[string]$selection.cad_backend }
    if (-not $CadExecutable) { $CadExecutable=[string]$selection.cad_executable }
}
if ($Action -ne 'Check') {
    $deployArgs=@('deploy','--hosts')+$selected+@('--enable-blender','--confirmed')
    if ($CadBackend) { $deployArgs+=@('--cad-backend',$CadBackend) }
    if ($CadExecutable) { $deployArgs+=@('--cad-executable',$CadExecutable) }
    & $python -X utf8 -B $connect @deployArgs
    $deployExit=$LASTEXITCODE
    if ($LASTEXITCODE -eq 1) { exit 1 }
}
$checkArgs=@('connect','--hosts')+$selected
if ($CadBackend) { $checkArgs+=@('--cad-backend',$CadBackend) }
if ($CadExecutable) { $checkArgs+=@('--cad-executable',$CadExecutable) }
if ($StartHosts) { $checkArgs+=@('--start','--confirmed','--wait-seconds','20') }
& $python -X utf8 -B $connect @checkArgs
$checkExit=$LASTEXITCODE
# A ready old session does not erase a pending requested deployment.
if ($checkExit -eq 1) { exit 1 }
if ($deployExit -eq 2 -or $checkExit -eq 2) { exit 2 }
exit $checkExit
