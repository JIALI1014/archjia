# ArchJIA existing-session selection and non-mutating ActiveX capability probes.
# This file never activates a new COM server, launches CAD, or edits registration.
function Get-CadVendorCatalog {
    $path=Join-Path $PSScriptRoot '../../core/cad-vendors.json'
    $catalog=Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($catalog.schema_version -ne 'archjia-cad-vendors/1') { Reject 'CAD_VENDOR_CATALOG_INVALID' 'Unsupported CAD vendor catalog' }
    return @($catalog.vendors)
}
function Find-CadVendor($catalog,[string]$progid) {
    foreach ($vendor in $catalog) {
        foreach ($prefix in $vendor.progid_prefixes) {
            if ($progid -match ('^(?i)'+[regex]::Escape($prefix)+'(?:\.\d+)*$')) { return $vendor }
        }
    }
    return $null
}
function Get-CadRegisteredProgIds {
    $names=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64,[Microsoft.Win32.RegistryView]::Registry32)) {
        $key=$null
        try {
            $key=[Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::ClassesRoot,$view)
            foreach ($name in $key.GetSubKeyNames()) { [void]$names.Add($name) }
        } catch { } finally { if ($null -ne $key) { $key.Dispose() } }
    }
    return @($names)
}
function Get-CadProgIdCandidates($catalog,$selection,$registered) {
    $vendorId='auto'
    if ($null -ne $selection.vendor) { $vendorId=[string]$selection.vendor }
    if ($vendorId -ne 'auto' -and @($catalog | Where-Object {$_.id -eq $vendorId}).Count -ne 1) { Reject 'CAD_SELECTION_INVALID' 'Unknown CAD vendor' }
    if ($null -ne $selection.process_id -and (($selection.process_id -isnot [int] -and $selection.process_id -isnot [long]) -or $selection.process_id -le 0)) { Reject 'CAD_SELECTION_INVALID' 'CAD process_id must be a positive integer' }
    if ($null -ne $selection.progid) {
        $vendor=Find-CadVendor $catalog ([string]$selection.progid)
        if ($null -eq $vendor -or ($vendorId -ne 'auto' -and $vendor.id -ne $vendorId)) { Reject 'CAD_SELECTION_INVALID' 'ProgID conflicts with vendor allowlist' }
        return ,@(@{vendor=$vendor;progid=[string]$selection.progid})
    }
    $result=New-Object System.Collections.Generic.List[object]
    $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($vendor in $catalog) {
        if ($vendorId -ne 'auto' -and $vendor.id -ne $vendorId) { continue }
        # Registered versions supplement known generic identifiers; no guessed
        # version range is activated and unrelated COM classes are excluded.
        foreach ($progid in @($vendor.fallback_progids)+@($registered | Sort-Object -Descending)) {
            $owner=Find-CadVendor $catalog ([string]$progid)
            if ($null -ne $owner -and $owner.id -eq $vendor.id -and $seen.Add($progid)) { $result.Add(@{vendor=$vendor;progid=[string]$progid}) }
        }
    }
    return ,$result.ToArray()
}
function Get-CadExistingSessions($candidates,[scriptblock]$resolveActive,[scriptblock]$resolveProcess) {
    $sessions=New-Object System.Collections.Generic.List[object]
    $failures=New-Object System.Collections.Generic.List[string]
    $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($candidate in $candidates) {
        try {
            $application=& $resolveActive $candidate.progid
            if ($null -eq $application) { continue }
            $window=[long]$application.HWND
            $process=& $resolveProcess $window
            if ($window -eq 0 -or $process.process_id -le 0) { throw 'CAD process/window identity unavailable' }
            if (@($candidate.vendor.executables | Where-Object {$_ -ieq $process.executable}).Count -eq 0) { throw 'CAD process does not match the selected vendor' }
            $key=([string]$process.process_id)+':'+([string]$window)
            if ($seen.Add($key)) { $sessions.Add(@{application=$application;vendor=[string]$candidate.vendor.id;progid=[string]$candidate.progid;process_id=[int]$process.process_id;window=$window}) }
        } catch {
            $cause=$_.Exception
            while ($null -ne $cause.InnerException) { $cause=$cause.InnerException }
            $failures.Add(([string]$candidate.progid)+':0x'+$cause.HResult.ToString('X8'))
        }
    }
    return @{sessions=$sessions.ToArray();failures=$failures.ToArray()}
}
function Select-CadSession($sessions,$selection,$expected) {
    $requiredPid=$selection.process_id
    if ($null -ne $expected.process_id) {
        if ($null -ne $requiredPid -and $requiredPid -ne $expected.process_id) { Reject 'DOCUMENT_CHANGED' 'Configured CAD PID conflicts with the bound request' }
        $requiredPid=$expected.process_id
    }
    $matches=@($sessions | Where-Object {$null -eq $requiredPid -or $_.process_id -eq $requiredPid})
    if ($matches.Count -eq 0) { Reject 'HOST_UNAVAILABLE' 'No accessible matching existing CAD session; no application was created' }
    if ($matches.Count -ne 1) {
        $summary=@($matches | ForEach-Object {@{vendor=$_.vendor;process_id=$_.process_id;progid=$_.progid}}) | ConvertTo-Json -Compress
        Reject 'CAD_SESSION_AMBIGUOUS' ('Select cad_vendor/cad_process_id/cad_progid explicitly; accessible sessions: '+$summary)
    }
    return $matches[0]
}
function Test-CadMethod($object,[string]$name) {
    if ($null -eq $object) { return $false }
    # ModelSpace and other COM collections are enumerable. A pipeline inspects
    # their entities (or nothing when empty), not the collection's own API.
    return $null -ne (Get-Member -InputObject $object -Name $name -MemberType Method -ErrorAction SilentlyContinue)
}
function Assert-CadMethod($object,[string]$name,[string]$scope) {
    if (!(Test-CadMethod $object $name)) { Reject 'CAD_CAPABILITY_UNSUPPORTED' ($scope+'.'+$name+' is not exposed by this vendor/version; no operation submitted') }
}
function Get-CadCapabilities($application,$document) {
    $plot=$null;try { $plot=$document.Plot } catch { }
    $modelSpace=$null;try { $modelSpace=$document.ModelSpace } catch { }
    $readOnly=$null;try { $value=$document.ReadOnly;if ($value -is [bool]) { $readOnly=$value } } catch { }
    $methods=@{}
    foreach ($name in @('AddLine','AddLightWeightPolyline','AddText','AddMText','AddDimAligned','AddCircle','AddArc','AddHatch')) { $methods[$name]=Test-CadMethod $modelSpace $name }
    return @{probe_scope='Read-only ActiveX member discovery, not native behavioral certification';native_behavior_verified=$false;
        read_only=$readOnly;read_only_verified=($readOnly -is [bool]);get_variable=(Test-CadMethod $document 'GetVariable');
        entity_methods=$methods;undo=(Test-CadMethod $document 'StartUndoMark') -and (Test-CadMethod $document 'EndUndoMark');
        handle_readback=(Test-CadMethod $document 'HandleToObject');command_submission=(Test-CadMethod $document 'SendCommand');
        open_drawing=(Test-CadMethod $application.Documents 'Open');save_as=(Test-CadMethod $document 'SaveAs');
        pdf_plot=(Test-CadMethod $plot 'PlotToFile')}
}
function Get-CadMutationReadiness($application,$document,$capabilities=$null) {
    if ($null -eq $capabilities) { $capabilities=Get-CadCapabilities $application $document }
    $blockers=New-Object System.Collections.Generic.List[string]
    if (!$capabilities.read_only_verified) { $blockers.Add('READ_ONLY_STATE_UNKNOWN') }
    elseif ($capabilities.read_only) { $blockers.Add('DOCUMENT_READ_ONLY') }
    if (!$capabilities.undo) { $blockers.Add('UNDO_API_MISSING') }
    if (!$capabilities.entity_methods.AddLine) { $blockers.Add('BASIC_LINE_API_MISSING') }
    if (!$capabilities.get_variable) { $blockers.Add('UNIT_READBACK_API_MISSING') }
    return @{mutation_ready=($blockers.Count -eq 0);blockers=$blockers.ToArray();
        scope='Basic native 2D edit API and known writable document; each requested operation still has its own capability preflight'}
}
function Assert-CadWritable($application,$document) {
    $ready=Get-CadMutationReadiness $application $document
    if (!$ready.mutation_ready) { Reject 'CAD_DOCUMENT_NOT_WRITABLE' ('Current document is not ready for native geometry edits: '+($ready.blockers -join ', ')) }
}
function Assert-CadDrawingCollections($document,$arguments) {
    # These collections are also used after entity creation. Probe predictable
    # dependencies now so an unsupported vendor cannot fail only after geometry
    # has already been submitted. No Item lookup here creates or changes data.
    if (@($arguments.plan.entities).Count -gt 0) {
        Assert-CadMethod $document.Layers 'Item' 'Layers'
        foreach ($entry in $arguments.plan.entities) {
            $name=[string]$entry.layer;if (!$name) { $name='AJ-DRAWING' }
            if ($name -notmatch '^[A-Za-z0-9_-]{1,80}$') { Reject 'INVALID_LAYER' 'Use a bounded plain layer name' }
            $existing=$null;try { $existing=$document.Layers.Item($name) } catch { }
            if ($null -eq $existing) { Assert-CadMethod $document.Layers 'Add' 'Layers' }
        }
    }
    if ($arguments.drafting_profile.text_style) {
        Assert-CadMethod $document.TextStyles 'Item' 'TextStyles'
        $style=$null;try { $style=$document.TextStyles.Item([string]$arguments.drafting_profile.text_style.name) } catch { }
        if ($null -eq $style) { Assert-CadMethod $document.TextStyles 'Add' 'TextStyles' }
    }
}
function Assert-CadOperation($application,$document,[string]$method,$arguments,[bool]$actualTarget=$false) {
    switch ($method) {
        'run_command' { Assert-CadMethod $document 'SendCommand' 'Document';Assert-CadWritable $application $document }
        'open_drawing' { Assert-CadMethod $application.Documents 'Open' 'Documents' }
        'draw_plan' {
            Assert-CadMethod $document 'StartUndoMark' 'Document';Assert-CadMethod $document 'EndUndoMark' 'Document'
            Assert-CadMethod $document 'GetVariable' 'Document'
            # VerifyGeometry always resolves every created handle, even when
            # there is no drafting profile. Hatch boundaries also use this API.
            Assert-CadMethod $document 'HandleToObject' 'Document'
            if ($arguments.use_active_document -ne $true) {
                if (!$actualTarget) { Assert-CadMethod $application.Documents 'Add' 'Documents' }
                Assert-CadMethod $document 'SetVariable' 'Document'
            }
            if ($arguments.save_as) { Assert-CadMethod $document 'SaveAs' 'Document' }
            $entityMethods=@{line='AddLine';polyline='AddLightWeightPolyline';dimension='AddDimAligned';circle='AddCircle';arc='AddArc';hatch='AddHatch'}
            foreach ($entry in $arguments.plan.entities) {
                $name=$entityMethods[[string]$entry.type]
                if ($entry.type -eq 'text') { $name=if ($null -ne (ResolvedTextWidth $entry)) {'AddMText'} else {'AddText'} }
                if ($name) { Assert-CadMethod $document.ModelSpace $name 'ModelSpace' }
                if ($entry.type -eq 'hatch') { Assert-CadMethod $document.ModelSpace 'AddLightWeightPolyline' 'ModelSpace' }
            }
            if ($arguments.use_active_document -eq $true -or $actualTarget) { Assert-CadWritable $application $document }
            Assert-CadDrawingCollections $document $arguments
        }
        'verify_plan' { Assert-CadMethod $document 'HandleToObject' 'Document' }
        'sync_dimensions' {
            foreach ($name in @('StartUndoMark','EndUndoMark','HandleToObject')) { Assert-CadMethod $document $name 'Document' }
            Assert-CadWritable $application $document
        }
        'export_pdf' { Assert-CadMethod $document.Plot 'PlotToFile' 'Plot' }
    }
}
function New-CadDrawingTarget($application,$arguments) {
    Assert-CadMethod $application.Documents 'Add' 'Documents'
    $target=$application.Documents.Add()
    if ($null -eq $target) { Reject 'CAD_DOCUMENT_REQUIRED' 'CAD did not return the new drawing document' }
    # A template or vendor may expose a different document/ModelSpace interface.
    # Recheck the REAL target, before SetVariable, styles or any geometry writes.
    Assert-CadOperation $application $target 'draw_plan' $arguments $true
    return $target
}
