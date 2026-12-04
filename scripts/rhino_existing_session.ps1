# Read-only attachment diagnostics for an already running Rhino process.
# Uses the Running Object Table only. Never creates a COM host or runs a macro.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidateRange(1,2147483647)][int]$ExpectedProcessId,
    [string]$OutputPath
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$process=Get-Process -Id $ExpectedProcessId -ErrorAction Stop
if ($process.ProcessName -ne 'Rhino') { throw 'Selected PID is not an existing Rhino process' }
$major=[Diagnostics.FileVersionInfo]::GetVersionInfo($process.Path).ProductMajorPart
if ($major -notin @(6,7,8)) { throw 'This diagnostic supports Rhino 6/7/8 only' }
if (-not ('ArchJiaRhinoRotProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ArchJiaRhinoRotProbe {
    [DllImport("oleaut32.dll", PreserveSig=false)]
    private static extern void GetActiveObject(ref Guid clsid, IntPtr reserved,
        [MarshalAs(UnmanagedType.IUnknown)] out object value);
    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    public static object Existing(string registeredClsid) {
        Guid clsid = new Guid(registeredClsid);
        object value;
        GetActiveObject(ref clsid, IntPtr.Zero, out value);
        return value;
    }
}
'@
}
$candidates=@()
foreach ($progId in @("Rhino.Interface.$major","Rhino.Application.$major",'Rhino.Interface','Rhino.Application')) {
    $row=[ordered]@{prog_id=$progId;registered=$false;existing_object_found=$false;selected_pid_matches=$false;macro_executed=$false}
    $key=$null
    try {
        # Read registered CLSIDs directly: no class registration or COM instance creation.
        $key=[Microsoft.Win32.Registry]::ClassesRoot.OpenSubKey($progId+'\CLSID')
        if ($null -eq $key) { $row.code='PROGID_NOT_REGISTERED' }
        else {
            $registered=[string]$key.GetValue('')
            if ([string]::IsNullOrWhiteSpace($registered)) { throw 'Registered COM class has no CLSID' }
            $row.registered=$true
            $application=[ArchJiaRhinoRotProbe]::Existing($registered)
            $row.existing_object_found=$true
            $script=$application.GetScriptObject()
            $window=[IntPtr][long]$script.WindowHandle()
            [uint32]$actualProcess=0
            [void][ArchJiaRhinoRotProbe]::GetWindowThreadProcessId($window,[ref]$actualProcess)
            $row.actual_process_id=[int]$actualProcess
            $row.window_handle=[long]$window
            $row.selected_pid_matches=($actualProcess -eq $ExpectedProcessId)
            if ($row.selected_pid_matches) {
                $row.in_command=[int]$script.InCommand()
                $row.readonly_attach_ready=($row.in_command -eq 0)
                $row.code=if($row.readonly_attach_ready){'EXISTING_COM_READY'}else{'EXISTING_HOST_BUSY'}
            } else { $row.readonly_attach_ready=$false;$row.code='OTHER_PROCESS_RETURNED' }
            $script=$null;$application=$null
        }
    } catch {
        $exception=$_.Exception
        while($null -ne $exception.InnerException){$exception=$exception.InnerException}
        $row.code='EXISTING_COM_UNAVAILABLE'
        $row.hresult=('0x{0:X8}' -f ($exception.HResult -band 0xffffffffL))
        $row.error=$exception.Message
    } finally { if($null -ne $key){$key.Dispose()} }
    $candidates+=$row
}
$matching=@($candidates | Where-Object {$_.selected_pid_matches -eq $true -and $_.readonly_attach_ready -eq $true})
$result=[ordered]@{schema_version='archjia-rhino-existing-session-diagnostic/1';observed_at=[DateTime]::UtcNow.ToString('o');
    expected_process_id=$ExpectedProcessId;major_version=$major;executable=$process.Path;
    existing_com_available=($matching.Count -gt 0);candidates=$candidates;
    new_process_started=$false;com_instance_created=$false;macro_executed=$false;model_modified=$false;
    connection_or_geometry_certified=$false;
    next_action=if($matching.Count -gt 0){'A selected idle COM object is readable; any macro requires a separately reviewed explicit action and fresh PID check.'}else{'No accessible matching idle COM object; retain the existing process and use its normal command UI or a compatible RhinoCode server.'}}
$json=$result | ConvertTo-Json -Depth 8
if ($OutputPath) {
    $absolute=[IO.Path]::GetFullPath($OutputPath)
    if ([IO.File]::Exists($absolute)) { throw 'Use a new diagnostic output path' }
    $parent=[IO.Path]::GetDirectoryName($absolute)
    if (-not [IO.Directory]::Exists($parent)) { throw 'Diagnostic parent directory must already exist' }
    # CreateNew prevents a race from replacing another file.
    $stream=[IO.File]::Open($absolute,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
    try { $bytes=[Text.UTF8Encoding]::new($false).GetBytes($json+"`n");$stream.Write($bytes,0,$bytes.Length) } finally {$stream.Dispose()}
}
[Console]::WriteLine($json)
