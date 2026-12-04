$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$created = New-Object System.Collections.Generic.List[object]
$undoStarted = $false
$doc = $null
$operationContext = 'initialization'
function Reject([string]$code, [string]$message) { throw ($code + '|' + $message) }
function HashText([string]$text) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($text)))).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function Identity($document) {
    $window = [IntPtr]([long]$app.HWND)
    [uint32]$processNumber = 0
    [void][ArchJIAWindow]::GetWindowThreadProcessId($window, [ref]$processNumber)
    $documentWindow = [string]$document.HWND
    $path = [string]$document.FullName
    if ($processNumber -le 0 -or !$documentWindow -or $documentWindow -eq '0') { Reject 'CAD_IDENTITY_UNAVAILABLE' 'Stable process and document window identity are required' }
    $capabilities=Get-CadCapabilities $app $document
    $readiness=Get-CadMutationReadiness $app $document $capabilities
    $units=$null;try { $units=[int]$document.GetVariable('INSUNITS') } catch { }
    $count=$null;try { $count=[int]$document.ModelSpace.Count } catch { }
    return @{process_id=[int]$processNumber;document_key=(HashText (([string]$processNumber)+"`0"+$documentWindow+"`0"+$path));path=$path;title=[string]$document.Name;modified=(!$document.Saved);entity_count=$count;units=$units;mutation_ready=$readiness.mutation_ready;mutation_blockers=$readiness.blockers;mutation_readiness_scope=$readiness.scope;read_only=$capabilities.read_only;vendor=$cadSession.vendor;progid=$cadSession.progid;host_version=$cadVersion;capabilities=$capabilities}
}
function Point3($xy) {
    # AutoCAD point VARIANTs require SAFEARRAY(R8). PowerShell normally unrolls
    # function output, turning this into Object[]/SAFEARRAY(VARIANT) without the
    # unary comma even though every coordinate is a Double.
    return ,([double[]]@([double]$xy[0],[double]$xy[1],0.0))
}
function DimensionLocation($start, $end, [double]$offset) {
    $dx=[double]$end[0]-[double]$start[0]
    $dy=[double]$end[1]-[double]$start[1]
    $length=[Math]::Sqrt($dx*$dx+$dy*$dy)
    if ($length -le 0) { Reject 'DEGENERATE_DIMENSION' 'Zero-length dimension' }
    $x=([double]$start[0]+[double]$end[0])/2-$dy/$length*$offset
    $y=([double]$start[1]+[double]$end[1])/2+$dx/$length*$offset
    return ,([double[]]@($x,$y,0.0))
}
function AssertOutput([string]$path,[string]$extension) {
    if (![IO.Path]::IsPathRooted($path) -or [IO.Path]::GetExtension($path).ToLowerInvariant() -ne $extension) { Reject 'INVALID_OUTPUT' 'An absolute output path with the expected extension is required' }
    if (Test-Path -LiteralPath $path) { Reject 'OUTPUT_EXISTS' 'Existing output will not be overwritten' }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
}
# The following helpers also run in the offline COM-contract harness. They never
# acquire or launch an application; the caller supplies the bound document.
function Near($actual,$expected,[double]$tolerance=0.0001) {
    if ($null -eq $actual -or $null -eq $expected) { return $false }
    return (![double]::IsNaN([double]$actual) -and ![double]::IsInfinity([double]$actual) -and [Math]::Abs([double]$actual-[double]$expected) -le $tolerance)
}
function VectorNear($actual,$expected,[double]$tolerance=0.0001) {
    if ($null -eq $actual -or @($actual).Count -lt @($expected).Count) { return $false }
    for ($i=0;$i -lt @($expected).Count;$i++) { if (!(Near $actual[$i] $expected[$i] $tolerance)) { return $false } }
    return $true
}
function AngleNear($actual,$expected) {
    $delta=(([double]$actual-[double]$expected)%360+540)%360-180
    return (Near $delta 0 0.00001)
}
function XY($point) { return ,@([double]$point[0],[double]$point[1]) }
function PolylinePoints($object) {
    $coordinates=@($object.Coordinates);$points=New-Object System.Collections.Generic.List[object]
    if ($coordinates.Count % 2 -ne 0) { Reject 'GEOMETRY_READBACK_FAILED' 'Expected a 2D lightweight polyline' }
    for ($i=0;$i -lt $coordinates.Count;$i+=2) {
        if (!(Near ($object.GetBulge([int]($i/2))) 0)) { Reject 'GEOMETRY_READBACK_FAILED' 'Unexpected curved polyline segment' }
        $points.Add(@([double]$coordinates[$i],[double]$coordinates[$i+1]))
    }
    return ,$points.ToArray()
}
function MTextEncode([string]$text) {
    return $text.Replace('\','\\').Replace('{','\{').Replace('}','\}').Replace("`r`n","`n").Replace("`r","`n").Replace("`n",'\P')
}
function MTextDecode([string]$text) {
    $plain=New-Object Text.StringBuilder
    for ($i=0;$i -lt $text.Length;$i++) {
        $char=$text[$i]
        if ($char -eq '\') {
            $i++
            if ($i -ge $text.Length) { Reject 'GEOMETRY_READBACK_FAILED' 'Incomplete MText escape' }
            $escape=$text[$i]
            if ($escape -in @('\','{','}')) { [void]$plain.Append($escape) }
            elseif ($escape -eq 'P') { [void]$plain.Append("`n") }
            elseif ($escape -eq 'U' -and $i+5 -lt $text.Length -and $text.Substring($i,6) -match '^U\+[0-9a-fA-F]{4}$') {
                [void]$plain.Append([char][Convert]::ToInt32($text.Substring($i+2,4),16));$i+=5
            }
            else { Reject 'GEOMETRY_READBACK_FAILED' 'Unexpected inline MText formatting requires review' }
        }
        elseif ($char -in @('{','}')) { Reject 'GEOMETRY_READBACK_FAILED' 'Unexpected MText formatting group requires review' }
        else { [void]$plain.Append($char) }
    }
    return $plain.ToString()
}
function ResolvedTextWidth($entry) {
    if ($null -ne $entry.width_mm) { return [double]$entry.width_mm }
    if ([string]$entry.text -match '[\r\n]') { return [double]$entry.height_mm*12 }
    return $null
}
function EntityGeometry($object) {
    $result=@{handle=[string]$object.Handle;native_type=[string]$object.ObjectName;layer=[string]$object.Layer;supported=$true;planar=$true}
    switch -Regex ([string]$object.ObjectName) {
        '^AcDbLine$' {
            $result.type='line';$result.start_mm=XY $object.StartPoint;$result.end_mm=XY $object.EndPoint
            $result.planar=(Near $object.StartPoint[2] 0) -and (Near $object.EndPoint[2] 0)
        }
        '^AcDbPolyline$' {
            $result.type='polyline';$result.points_mm=PolylinePoints $object;$result.closed=[bool]$object.Closed
            $result.planar=(Near $object.Elevation 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbText$' {
            $result.type='text';$result.position_mm=XY $object.InsertionPoint;$result.text=[string]$object.TextString;$result.height_mm=[double]$object.Height
            $result.multiline=$false
            $result.rotation_deg=[double]$object.Rotation*180/[Math]::PI
            $result.planar=(Near $object.InsertionPoint[2] 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbMText$' {
            $result.type='text';$result.position_mm=XY $object.InsertionPoint;$result.text=MTextDecode ([string]$object.TextString)
            # ActiveX MText.Height is uppercase character height. TextHeight is a
            # dimension/tolerance API and does not exist on AcadMText.
            $result.height_mm=[double]$object.Height;$result.width_mm=[double]$object.Width;$result.resolved_width_mm=[double]$object.Width
            $result.multiline=$true;$result.attachment_point=[int]$object.AttachmentPoint
            $result.rotation_deg=[double]$object.Rotation*180/[Math]::PI
            $result.planar=(Near $object.InsertionPoint[2] 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbCircle$' {
            $result.type='circle';$result.center_mm=XY $object.Center;$result.radius_mm=[double]$object.Radius
            $result.planar=(Near $object.Center[2] 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbArc$' {
            $result.type='arc';$result.center_mm=XY $object.Center;$result.radius_mm=[double]$object.Radius
            $result.start_angle_deg=[double]$object.StartAngle*180/[Math]::PI;$result.end_angle_deg=[double]$object.EndAngle*180/[Math]::PI
            $result.planar=(Near $object.Center[2] 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbHatch$' {
            $result.type='hatch';$result.pattern=[string]$object.PatternName;$result.scale=[double]$object.PatternScale
            $result.angle_deg=[double]$object.PatternAngle*180/[Math]::PI;$result.hatch_style=[int]$object.HatchStyle
            $result.area_mm2=[double]$object.Area;$loops=New-Object System.Collections.Generic.List[object]
            for ($i=0;$i -lt [int]$object.NumberOfLoops;$i++) {
                $boundaries=$null;$object.GetLoopAt($i,[ref]$boundaries)
                $parts=@($boundaries)
                if ($parts.Count -ne 1 -or $parts[0].ObjectName -ne 'AcDbPolyline' -or !$parts[0].Closed) { Reject 'GEOMETRY_READBACK_FAILED' 'Hatch loop no longer has its owned closed polyline boundary' }
                $loops.Add((PolylinePoints $parts[0]))
            }
            $result.loops_mm=$loops.ToArray();$result.planar=(Near $object.Elevation 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        '^AcDbAlignedDimension$' {
            $result.type='dimension';$result.start_mm=XY $object.ExtLine1Point;$result.end_mm=XY $object.ExtLine2Point
            $result.text_position_mm=XY $object.TextPosition;$result.measurement_mm=[double]$object.Measurement;$result.text_override=[string]$object.TextOverride
            $result.linear_scale_factor=[double]$object.LinearScaleFactor
            $result.precision=[int]$object.PrimaryUnitsPrecision
            $result.planar=(Near $object.ExtLine1Point[2] 0) -and (Near $object.ExtLine2Point[2] 0) -and (VectorNear $object.Normal @(0,0,1))
        }
        default { $result.supported=$false;$result.planar=$null }
    }
    return $result
}
function RingNear($actual,$expected) {
    if (@($actual).Count -ne @($expected).Count) { return $false }
    # A CAD engine may rotate the first vertex or reverse loop orientation.
    $count=@($expected).Count
    for ($start=0;$start -lt $count;$start++) {
        foreach ($direction in @(1,-1)) {
            $same=$true
            for ($i=0;$i -lt $count;$i++) {
                $index=($start+$direction*$i+$count)%$count
                if (!(VectorNear $actual[$index] $expected[$i])) { $same=$false;break }
            }
            if ($same) { return $true }
        }
    }
    return $false
}
function RingArea($points) {
    $area=0.0;$count=@($points).Count
    for ($i=0;$i -lt $count;$i++) {
        $next=($i+1)%$count
        $area+=[double]$points[$i][0]*[double]$points[$next][1]-[double]$points[$next][0]*[double]$points[$i][1]
    }
    return [Math]::Abs($area)/2
}
function GeometryMismatches($entry,$actual) {
    $issues=New-Object System.Collections.Generic.List[string]
    if (!$actual.supported -or $actual.type -ne $entry.type) { $issues.Add('native_type');return ,$issues.ToArray() }
    if (!$actual.planar) { $issues.Add('not_world_xy') }
    if ($entry.layer -and $actual.layer -ne [string]$entry.layer) { $issues.Add('layer') }
    switch ([string]$entry.type) {
        'line' {
            if (!(VectorNear $actual.start_mm $entry.start_mm)) { $issues.Add('start_mm') }
            if (!(VectorNear $actual.end_mm $entry.end_mm)) { $issues.Add('end_mm') }
        }
        'polyline' {
            if ([bool]$actual.closed -ne [bool]$entry.closed) { $issues.Add('closed') }
            if ($entry.closed) { if (!(RingNear $actual.points_mm $entry.points_mm)) { $issues.Add('points_mm') } }
            else {
                if (@($actual.points_mm).Count -ne @($entry.points_mm).Count) { $issues.Add('points_mm') }
                else { for ($i=0;$i -lt @($entry.points_mm).Count;$i++) { if (!(VectorNear $actual.points_mm[$i] $entry.points_mm[$i])) { $issues.Add('points_mm');break } } }
            }
        }
        'text' {
            if (!(VectorNear $actual.position_mm $entry.position_mm)) { $issues.Add('position_mm') }
            if (!(Near $actual.height_mm $entry.height_mm)) { $issues.Add('height_mm') }
            $expectedText=([string]$entry.text).Replace("`r`n","`n").Replace("`r","`n")
            if ($actual.text -cne $expectedText) { $issues.Add('text') }
            $rotation=0.0;if ($null -ne $entry.rotation_deg) { $rotation=[double]$entry.rotation_deg }
            if (!(AngleNear $actual.rotation_deg $rotation)) { $issues.Add('rotation_deg') }
            $width=ResolvedTextWidth $entry
            if ($null -ne $width) {
                if (!$actual.multiline -or !(Near $actual.width_mm $width)) { $issues.Add('width_mm') }
                if ($actual.attachment_point -ne 1) { $issues.Add('attachment_point') }
            }
            elseif ($actual.multiline) { $issues.Add('native_text_kind') }
        }
        {$_ -in @('circle','arc')} {
            if (!(VectorNear $actual.center_mm $entry.center_mm)) { $issues.Add('center_mm') }
            if (!(Near $actual.radius_mm $entry.radius_mm)) { $issues.Add('radius_mm') }
            if ($entry.type -eq 'arc') {
                if (!(AngleNear $actual.start_angle_deg $entry.start_angle_deg)) { $issues.Add('start_angle_deg') }
                if (!(AngleNear $actual.end_angle_deg $entry.end_angle_deg)) { $issues.Add('end_angle_deg') }
            }
        }
        'hatch' {
            if ($actual.pattern -ine [string]$entry.pattern) { $issues.Add('pattern') }
            $scale=1.0;if ($null -ne $entry.scale) { $scale=[double]$entry.scale }
            $angle=0.0;if ($null -ne $entry.angle_deg) { $angle=[double]$entry.angle_deg }
            if (!(Near $actual.scale $scale)) { $issues.Add('scale') }
            if (!(AngleNear $actual.angle_deg $angle)) { $issues.Add('angle_deg') }
            if ($actual.hatch_style -ne 0) { $issues.Add('hatch_style') }
            if (@($actual.loops_mm).Count -ne @($entry.loops_mm).Count) { $issues.Add('loops_mm') }
            else { for ($i=0;$i -lt @($entry.loops_mm).Count;$i++) { if (!(RingNear $actual.loops_mm[$i] $entry.loops_mm[$i])) { $issues.Add('loops_mm');break } } }
            $area=RingArea $entry.loops_mm[0]
            for ($i=1;$i -lt @($entry.loops_mm).Count;$i++) { $area-=(RingArea $entry.loops_mm[$i]) }
            if (!(Near $actual.area_mm2 $area ([Math]::Max(0.001,[Math]::Abs($area)*1e-9)))) { $issues.Add('area_mm2') }
        }
        'dimension' {
            if (!(VectorNear $actual.start_mm $entry.start_mm)) { $issues.Add('start_mm') }
            if (!(VectorNear $actual.end_mm $entry.end_mm)) { $issues.Add('end_mm') }
            $at=DimensionLocation (Point3 $entry.start_mm) (Point3 $entry.end_mm) ([double]$entry.offset_mm)
            if (!(VectorNear $actual.text_position_mm (XY $at))) { $issues.Add('text_position_mm') }
            $dx=[double]$entry.end_mm[0]-[double]$entry.start_mm[0];$dy=[double]$entry.end_mm[1]-[double]$entry.start_mm[1]
            if (!(Near $actual.measurement_mm ([Math]::Sqrt($dx*$dx+$dy*$dy)))) { $issues.Add('measurement_mm') }
            if ($actual.text_override -notin @('','<>')) { $issues.Add('text_override') }
            if (!(Near $actual.linear_scale_factor 1)) { $issues.Add('linear_scale_factor') }
            if ($null -ne $entry.precision -and $actual.precision -ne [int]$entry.precision) { $issues.Add('precision') }
        }
    }
    return ,$issues.ToArray()
}
function ReceiptMap($report) {
    $map=@{};$handles=@{}
    foreach ($item in $report.entities) {
        if (!$item.source_id -or !$item.handle -or $map.ContainsKey([string]$item.source_id) -or $handles.ContainsKey([string]$item.handle)) { Reject 'INVALID_NATIVE_RECEIPT' 'Source and native handles must be unique' }
        $map[[string]$item.source_id]=$item;$handles[[string]$item.handle]=$true
    }
    return $map
}
function VerifyGeometry($document,$plan,$report) {
    if ($plan.schema_version -ne 'archjia-plan/1' -or $plan.units -ne 'mm') { Reject 'PLAN_REQUIRED' 'Geometry verification requires the compiled millimeter plan' }
    $map=ReceiptMap $report;$missing=@();$mismatches=@();$actual=@();$dimensions=@()
    if ($map.Count -ne @($plan.entities).Count) { $mismatches+=@{source_id='';fields=@('receipt_entity_count')} }
    foreach ($entry in $plan.entities) {
        $item=$map[[string]$entry.id]
        if (!$item) { $mismatches+=@{source_id=[string]$entry.id;fields=@('receipt_mapping_missing')};continue }
        try { $object=$document.HandleToObject([string]$item.handle) } catch { $object=$null }
        if ($null -eq $object) { $missing+=[string]$item.handle;continue }
        try {
            $geometry=EntityGeometry $object;$geometry.source_id=[string]$entry.id;$actual+=$geometry
            $issues=GeometryMismatches $entry $geometry
            if ($report.drafting_profile) {
                $styleCheck=DraftingMismatches $document $entry $object $report.drafting_profile ([string]$report.resolved_font_file)
                $geometry.drafting=$styleCheck.actual;$issues=@($issues)+@($styleCheck.issues)
            }
            if (@($issues).Count) { $mismatches+=@{source_id=[string]$entry.id;handle=[string]$item.handle;fields=@($issues)} }
            if ($entry.type -eq 'dimension') { $dimensions+=@{source_id=[string]$entry.id;handle=[string]$item.handle;measurement_mm=$geometry.measurement_mm;text_override=$geometry.text_override;verified=(@($issues).Count -eq 0)} }
        } catch { $mismatches+=@{source_id=[string]$entry.id;handle=[string]$item.handle;fields=@('geometry_readback');error=$_.Exception.Message} }
    }
    return @{verified=($missing.Count -eq 0 -and $mismatches.Count -eq 0);geometry_verified=($missing.Count -eq 0 -and $mismatches.Count -eq 0);verification_scope='native-geometry-and-measurements';missing_ids=@($missing);mismatches=@($mismatches);entities=@($actual);dimensions=@($dimensions);tolerance_mm=0.0001}
}
function AddPlanEntity($document,$entry,$owned,$auxiliary) {
    $space=$document.ModelSpace
    switch ([string]$entry.type) {
        'line' { $entity=$space.AddLine((Point3 $entry.start_mm),(Point3 $entry.end_mm)) }
        'polyline' {
            $coords=New-Object System.Collections.Generic.List[double]
            foreach ($point in $entry.points_mm) { $coords.Add([double]$point[0]);$coords.Add([double]$point[1]) }
            $entity=$space.AddLightWeightPolyline([double[]]$coords.ToArray());$owned.Add($entity);$entity.Normal=[double[]]@(0,0,1);$entity.Elevation=0.0;$entity.Closed=[bool]$entry.closed
        }
        'text' {
            $width=ResolvedTextWidth $entry
            if ($null -ne $width) {
                $entity=$space.AddMText((Point3 $entry.position_mm),$width,(MTextEncode ([string]$entry.text)));$owned.Add($entity)
                $entity.Height=[double]$entry.height_mm;$entity.Width=$width;$entity.AttachmentPoint=1;$entity.InsertionPoint=Point3 $entry.position_mm
            }
            else { $entity=$space.AddText([string]$entry.text,(Point3 $entry.position_mm),[double]$entry.height_mm);$owned.Add($entity) }
            $rotation=0.0;if ($null -ne $entry.rotation_deg) { $rotation=[double]$entry.rotation_deg }
            $entity.Rotation=$rotation*[Math]::PI/180
        }
        'circle' { $entity=$space.AddCircle((Point3 $entry.center_mm),[double]$entry.radius_mm) }
        'arc' { $entity=$space.AddArc((Point3 $entry.center_mm),[double]$entry.radius_mm,([double]$entry.start_angle_deg*[Math]::PI/180),([double]$entry.end_angle_deg*[Math]::PI/180)) }
        'dimension' {
            $a=Point3 $entry.start_mm;$b=Point3 $entry.end_mm;$at=DimensionLocation $a $b ([double]$entry.offset_mm)
            $entity=$space.AddDimAligned($a,$b,$at);$owned.Add($entity)
            # A user dimension style may carry a scale/override. New owned dimensions
            # always represent unscaled native millimeter measurements.
            $entity.LinearScaleFactor=1.0;$entity.TextOverride='';$entity.TextPosition=$at
            if ($null -ne $entry.precision) { $entity.PrimaryUnitsPrecision=[int]$entry.precision }
        }
        'hatch' {
            $boundaries=New-Object System.Collections.Generic.List[object]
            foreach ($loop in $entry.loops_mm) {
                $coords=New-Object System.Collections.Generic.List[double]
                foreach ($point in $loop) { $coords.Add([double]$point[0]);$coords.Add([double]$point[1]) }
                $boundary=$space.AddLightWeightPolyline([double[]]$coords.ToArray());$owned.Add($boundary);$boundary.Normal=[double[]]@(0,0,1);$boundary.Elevation=0.0;$boundary.Closed=$true
                $boundaries.Add($boundary);$auxiliary.Add([string]$boundary.Handle)
            }
            # Autodesk requires AppendOuterLoop as the very first operation on a
            # newly created hatch. Associativity preserves inspectable boundaries.
            $entity=$space.AddHatch(1,[string]$entry.pattern,$true)
            $entity.AppendOuterLoop([object[]]@($boundaries[0]));$owned.Add($entity)
            for ($i=1;$i -lt $boundaries.Count;$i++) { $entity.AppendInnerLoop([object[]]@($boundaries[$i])) }
            $entity.HatchStyle=0
            $scale=1.0;if ($null -ne $entry.scale) { $scale=[double]$entry.scale };$entity.PatternScale=$scale
            $angle=0.0;if ($null -ne $entry.angle_deg) { $angle=[double]$entry.angle_deg };$entity.PatternAngle=$angle*[Math]::PI/180
            $entity.Evaluate()
        }
        default { Reject 'UNSUPPORTED_ENTITY' ([string]$entry.type) }
    }
    if (!$owned.Contains($entity)) { $owned.Add($entity) }
    $layerName=[string]$entry.layer;if (!$layerName) { $layerName='AJ-DRAWING' }
    if ($layerName -notmatch '^[A-Za-z0-9_-]{1,80}$') { Reject 'INVALID_LAYER' 'Use a bounded plain layer name' }
    try { $layer=$document.Layers.Item($layerName) } catch { $layer=$document.Layers.Add($layerName) }
    $entity.Layer=$layerName
    if ($entry.type -eq 'hatch') { foreach ($boundary in $boundaries) { $boundary.Layer=$layerName } }
    return $entity
}
function ProfileKeys($value,$allowed,[string]$label) {
    if ($null -eq $value) { Reject 'INVALID_DRAFTING_PROFILE' ($label+' must be an object') }
    $names=@($value.PSObject.Properties.Name)
    if ($value -is [Collections.IDictionary]) { $names=@($value.Keys) }
    foreach ($name in $names) { if ($allowed -notcontains $name) { Reject 'UNSUPPORTED_DRAFTING_RULE' ($label+'.'+$name) } }
}
function ProfileNumber($value,[string]$label,[double]$minimum,[double]$maximum) {
    if ($null -eq $value -or $value -is [bool] -or $value -is [string]) { Reject 'INVALID_DRAFTING_PROFILE' ($label+' must be numeric') }
    $number=[double]$value
    if ([double]::IsNaN($number) -or [double]::IsInfinity($number) -or $number -lt $minimum -or $number -gt $maximum) { Reject 'INVALID_DRAFTING_PROFILE' ($label+' outside supported range') }
}
function FontMatches([string]$actual,[string]$expected) {
    if ([IO.Path]::IsPathRooted($actual)) { return ([IO.Path]::GetFullPath($actual) -ieq [IO.Path]::GetFullPath($expected)) }
    return ($actual -ieq [IO.Path]::GetFileName($expected))
}
function PreflightDraftingProfile($document,$profile) {
    if ($null -eq $profile) { return $null }
    ProfileKeys $profile @('schema_version','layers','text_style','dimension_style') 'drafting_profile'
    if ($profile.schema_version -ne 'archjia-drafting/1') { Reject 'INVALID_DRAFTING_PROFILE' 'Expected archjia-drafting/1' }
    $seen=@{}
    foreach ($layer in $profile.layers) {
        ProfileKeys $layer @('name','color','lineweight','linetype') 'layer'
        if ([string]$layer.name -notmatch '^[A-Za-z0-9_-]{1,80}$' -or $seen.ContainsKey([string]$layer.name)) { Reject 'INVALID_DRAFTING_PROFILE' 'Layer names must be plain and unique' }
        $seen[[string]$layer.name]=$true
        ProfileNumber $layer.color 'layer.color' 1 255
        if ([double]$layer.color -ne [int]$layer.color) { Reject 'INVALID_DRAFTING_PROFILE' 'ACI color must be an integer' }
        ProfileNumber $layer.lineweight 'layer.lineweight' 0 211
        if (@(0,5,9,13,15,18,20,25,30,35,40,50,53,60,70,80,90,100,106,120,140,158,200,211) -notcontains $layer.lineweight) { Reject 'UNSUPPORTED_DRAFTING_RULE' 'Lineweight must be a supported AutoCAD hundredth-millimeter enum' }
        if ([string]$layer.linetype -notmatch '^[A-Za-z0-9_-]{1,80}$') { Reject 'INVALID_DRAFTING_PROFILE' 'A plain named linetype is required' }
        try { $null=$document.Linetypes.Item([string]$layer.linetype) }
        catch { Reject 'LINETYPE_REQUIRED' ('Load the reviewed linetype before drawing: '+[string]$layer.linetype) }
    }
    $font=$null
    if ($profile.text_style) {
        $text=$profile.text_style
        ProfileKeys $text @('name','font_candidates','height_mm','width_factor') 'text_style'
        if ([string]$text.name -notmatch '^AJ-[A-Za-z0-9_-]{1,70}$') { Reject 'INVALID_DRAFTING_PROFILE' 'A separate AJ- text style name is required' }
        ProfileNumber $text.width_factor 'text_style.width_factor' 0.01 100
        ProfileNumber $text.height_mm 'text_style.height_mm' 0.001 1000000
        if (@($text.font_candidates).Count -lt 1 -or @($text.font_candidates).Count -gt 32) { Reject 'INVALID_DRAFTING_PROFILE' 'Provide 1..32 reviewed font candidates' }
        $directories=@([IO.Path]::Combine($env:WINDIR,'Fonts'))
        try { $directories+=@(([string]$document.Application.Preferences.Files.SupportPath).Split(';')) } catch {}
        try { $directories+=[IO.Path]::Combine([string]$document.Application.Path,'Fonts') } catch {}
        foreach ($candidate in $text.font_candidates) {
            if ($candidate -isnot [string] -or $candidate.Length -gt 1000 -or [IO.Path]::GetExtension($candidate) -notin @('.ttf','.ttc','.shx')) { Reject 'UNSUPPORTED_DRAFTING_RULE' 'Font candidates must be local TTF/TTC/SHX files' }
            $paths=@()
            if ([IO.Path]::IsPathRooted($candidate)) { $paths+=([IO.Path]::GetFullPath($candidate)) }
            else {
                if ([IO.Path]::GetFileName($candidate) -ne $candidate) { Reject 'INVALID_DRAFTING_PROFILE' 'Relative font candidates must be filenames' }
                foreach ($directory in $directories) { if ($directory) { $paths+=[IO.Path]::Combine($directory,$candidate) } }
            }
            foreach ($path in $paths) { if ([IO.File]::Exists($path)) { $font=[IO.Path]::GetFullPath($path);break } }
            if ($font) { break }
        }
        if (!$font) { Reject 'FONT_REQUIRED' 'None of the reviewed font candidates exists in Windows/CAD support paths' }
        try { $existing=$document.TextStyles.Item([string]$text.name) } catch { $existing=$null }
        if ($null -ne $existing -and (!(FontMatches ([string]$existing.FontFile) $font) -or !(Near $existing.Width $text.width_factor) -or !(Near $existing.Height 0) -or !(Near $existing.ObliqueAngle 0) -or [int]$existing.TextGenerationFlag -ne 0 -or [string]$existing.BigFontFile -ne '')) {
            Reject 'TEXT_STYLE_COLLISION' 'Existing AJ style differs; it was not modified'
        }
    }
    if ($profile.dimension_style) {
        $dimension=$profile.dimension_style
        ProfileKeys $dimension @('text_height_mm','arrow_size_mm','gap_mm','scale_factor','precision','suppress_trailing_zeros','extension_offset_mm','extension_beyond_mm') 'dimension_style'
        foreach ($field in @('text_height_mm','arrow_size_mm')) { ProfileNumber $dimension.$field ('dimension_style.'+$field) 0.001 1000000 }
        foreach ($field in @('gap_mm','extension_offset_mm','extension_beyond_mm')) { ProfileNumber $dimension.$field ('dimension_style.'+$field) 0 1000000 }
        if (!(Near $dimension.scale_factor 1)) { Reject 'UNSUPPORTED_DRAFTING_RULE' 'Pre-scaled model-space dimension values require scale_factor=1' }
        ProfileNumber $dimension.precision 'dimension_style.precision' 0 8
        if ([double]$dimension.precision -ne [int]$dimension.precision -or $dimension.suppress_trailing_zeros -isnot [bool]) { Reject 'INVALID_DRAFTING_PROFILE' 'Dimension precision must be integer and zero suppression Boolean' }
        if (!$profile.text_style) { Reject 'INVALID_DRAFTING_PROFILE' 'Dimension styling requires a separate AJ text style' }
    }
    return @{font_file=$font;profile=$profile}
}
function EnsureDraftingTextStyle($document,$prepared) {
    if (!$prepared -or !$prepared.profile.text_style) { return }
    $text=$prepared.profile.text_style
    try { $style=$document.TextStyles.Item([string]$text.name) } catch { $style=$null }
    if ($null -ne $style) { return }
    $style=$document.TextStyles.Add([string]$text.name)
    $style.FontFile=[string]$prepared.font_file;$style.Height=0.0;$style.Width=[double]$text.width_factor
    $style.ObliqueAngle=0.0;$style.TextGenerationFlag=0;$style.BigFontFile=''
}
function ApplyDraftingProfile($document,$entry,$object,$prepared) {
    if (!$prepared) { return }
    $profile=$prepared.profile
    foreach ($layer in $profile.layers) {
        if ($object.Layer -ieq [string]$layer.name) {
            # Explicit entity properties avoid modifying an existing user's layer.
            $object.Color=[int]$layer.color;$object.Lineweight=[int]$layer.lineweight;$object.Linetype=[string]$layer.linetype
            if ($entry.type -eq 'dimension') {
                $object.DimensionLineWeight=[int]$layer.lineweight;$object.ExtensionLineWeight=[int]$layer.lineweight
                $object.TextColor=[int]$layer.color;$object.DimensionLineColor=[int]$layer.color;$object.ExtensionLineColor=[int]$layer.color
            }
            break
        }
    }
    if ($entry.type -eq 'text' -and $profile.text_style) {
        $object.StyleName=[string]$profile.text_style.name
        if ($object.ObjectName -ne 'AcDbMText') { $object.ScaleFactor=[double]$profile.text_style.width_factor }
        # Explicit geometry height wins over a profile's default paper height.
        $object.Height=[double]$entry.height_mm
    }
    if ($entry.type -eq 'dimension' -and $profile.dimension_style) {
        $dimension=$profile.dimension_style
        $object.TextStyle=[string]$profile.text_style.name;$object.TextHeight=[double]$dimension.text_height_mm
        $object.ArrowheadSize=[double]$dimension.arrow_size_mm;$object.TextGap=[double]$dimension.gap_mm
        $object.ScaleFactor=[double]$dimension.scale_factor;$object.PrimaryUnitsPrecision=[int]$dimension.precision
        if ($null -ne $entry.precision) { $object.PrimaryUnitsPrecision=[int]$entry.precision }
        $object.SuppressTrailingZeros=[bool]$dimension.suppress_trailing_zeros
        $object.ExtensionLineOffset=[double]$dimension.extension_offset_mm;$object.ExtensionLineExtend=[double]$dimension.extension_beyond_mm
        $object.LinearScaleFactor=1.0;$object.TextOverride=''
        $object.TextPosition=DimensionLocation (Point3 $entry.start_mm) (Point3 $entry.end_mm) ([double]$entry.offset_mm)
    }
    $object.Update()
}
function DraftingMismatches($document,$entry,$object,$profile,[string]$fontFile) {
    $issues=New-Object Collections.Generic.List[string];$actual=@{}
    foreach ($layer in $profile.layers) {
        if ($object.Layer -ieq [string]$layer.name) {
            $actual.color=[int]$object.Color;$actual.lineweight=[int]$object.Lineweight;$actual.linetype=[string]$object.Linetype
            if ($actual.color -ne [int]$layer.color) { $issues.Add('color') }
            if ($actual.lineweight -ne [int]$layer.lineweight) { $issues.Add('lineweight') }
            if ($actual.linetype -ine [string]$layer.linetype) { $issues.Add('linetype') }
            if ($entry.type -eq 'dimension') {
                $actual.dimension_lineweight=[int]$object.DimensionLineWeight;$actual.extension_lineweight=[int]$object.ExtensionLineWeight
                if ($actual.dimension_lineweight -ne [int]$layer.lineweight -or $actual.extension_lineweight -ne [int]$layer.lineweight) { $issues.Add('dimension_lineweights') }
                if ([int]$object.TextColor -ne [int]$layer.color -or [int]$object.DimensionLineColor -ne [int]$layer.color -or [int]$object.ExtensionLineColor -ne [int]$layer.color) { $issues.Add('dimension_colors') }
            }
        }
    }
    if ($entry.type -in @('text','dimension') -and $profile.text_style) {
        $styleName=[string]$object.StyleName;if ($entry.type -eq 'dimension') { $styleName=[string]$object.TextStyle }
        $actual.text_style=$styleName
        if ($styleName -ine [string]$profile.text_style.name) { $issues.Add('text_style') }
        $style=$document.TextStyles.Item($styleName)
        $actual.font_file=[string]$style.FontFile;$actual.style_width=[double]$style.Width;$actual.style_height=[double]$style.Height
        if (!(FontMatches $actual.font_file $fontFile)) { $issues.Add('font_file') }
        if (!(Near $style.Width $profile.text_style.width_factor)) { $issues.Add('style_width') }
        if (!(Near $style.Height 0) -or !(Near $style.ObliqueAngle 0) -or [int]$style.TextGenerationFlag -ne 0 -or [string]$style.BigFontFile -ne '') { $issues.Add('style_orientation_or_height') }
        if ($entry.type -eq 'text') {
            if ($object.ObjectName -eq 'AcDbMText') { $actual.text_width=[double]$style.Width;$actual.width_factor_scope='text-style' }
            else { $actual.text_width=[double]$object.ScaleFactor }
            if (!(Near $actual.text_width $profile.text_style.width_factor)) { $issues.Add('text_width') }
        }
    }
    if ($entry.type -eq 'dimension' -and $profile.dimension_style) {
        $dimension=$profile.dimension_style
        $properties=@{TextHeight='text_height_mm';ArrowheadSize='arrow_size_mm';TextGap='gap_mm';ScaleFactor='scale_factor';ExtensionLineOffset='extension_offset_mm';ExtensionLineExtend='extension_beyond_mm'}
        foreach ($property in $properties.Keys) {
            $field=$properties[$property];$actual[$field]=[double]$object.$property
            if (!(Near $object.$property $dimension.$field)) { $issues.Add($field) }
        }
        $actual.precision=[int]$object.PrimaryUnitsPrecision;$actual.suppress_trailing_zeros=[bool]$object.SuppressTrailingZeros
        $precision=[int]$dimension.precision;if ($null -ne $entry.precision) { $precision=[int]$entry.precision }
        if ($actual.precision -ne $precision) { $issues.Add('precision') }
        if ($actual.suppress_trailing_zeros -ne [bool]$dimension.suppress_trailing_zeros) { $issues.Add('suppress_trailing_zeros') }
    }
    return @{actual=$actual;issues=$issues.ToArray()}
}
function SyncDimensions($document,$plan,$report) {
    if ($plan.schema_version -ne 'archjia-plan/1' -or $plan.units -ne 'mm') { Reject 'PLAN_REQUIRED' 'Dimension sync requires the millimeter plan' }
    $map=ReceiptMap $report;$pending=New-Object System.Collections.Generic.List[object]
    foreach ($entry in $plan.entities) {
        if ($entry.type -ne 'dimension') { continue }
        $item=$map[[string]$entry.id]
        if (!$item) { Reject 'INVALID_NATIVE_RECEIPT' ('Missing dimension source '+[string]$entry.id) }
        $object=$document.HandleToObject([string]$item.handle)
        if ($object.ObjectName -ne 'AcDbAlignedDimension') { Reject 'DIMENSION_TYPE_CHANGED' 'Receipt handle is not an aligned dimension' }
        # Preflight the entire set before the first mutation. Never replace a user
        # object with a different entity or change unrelated geometry.
        $at=DimensionLocation (Point3 $entry.start_mm) (Point3 $entry.end_mm) ([double]$entry.offset_mm)
        $pending.Add(@{entity=$object;entry=$entry;at=$at;before=@{a=@($object.ExtLine1Point);b=@($object.ExtLine2Point);position=@($object.TextPosition);override=[string]$object.TextOverride;factor=[double]$object.LinearScaleFactor;precision=[int]$object.PrimaryUnitsPrecision}})
    }
    $started=$false;$results=@()
    try {
        if ($pending.Count) { $document.StartUndoMark();$started=$true }
        foreach ($item in $pending) {
            $object=$item.entity;$entry=$item.entry
            $object.ExtLine1Point=Point3 $entry.start_mm;$object.ExtLine2Point=Point3 $entry.end_mm
            $object.TextPosition=[double[]]$item.at;$object.LinearScaleFactor=1.0;$object.TextOverride='';$object.Update()
            if ($null -ne $entry.precision) { $object.PrimaryUnitsPrecision=[int]$entry.precision;$object.Update() }
            $geometry=EntityGeometry $object;$issues=GeometryMismatches $entry $geometry
            if (@($issues).Count) { Reject 'DIMENSION_READBACK_FAILED' (([string]$entry.id)+': '+(@($issues) -join ',')) }
            $results+=@{source_id=[string]$entry.id;handle=[string]$object.Handle;start_mm=$geometry.start_mm;end_mm=$geometry.end_mm;measurement_mm=$geometry.measurement_mm;text_override=$geometry.text_override;geometry_verified=$true}
        }
        if ($started) { $document.EndUndoMark();$started=$false }
        return @{completed=$true;geometry_verified=$true;updated_count=$pending.Count;dimensions=@($results);saved_dwg=$false;verification_scope='native-dimension-endpoints-and-measurements'}
    } catch {
        # Restore only the values captured from the owned dimensions. This is a
        # local rollback, never an asynchronous command or blind action replay.
        $restoreFailures=@()
        foreach ($item in $pending) {
            try {
                $object=$item.entity;$object.ExtLine1Point=[double[]]$item.before.a;$object.ExtLine2Point=[double[]]$item.before.b
                $object.TextPosition=[double[]]$item.before.position;$object.LinearScaleFactor=$item.before.factor;$object.TextOverride=$item.before.override;$object.PrimaryUnitsPrecision=$item.before.precision;$object.Update()
            } catch { $restoreFailures+=[string]$item.entity.Handle }
        }
        if ($started) { try { $document.EndUndoMark() } catch {} }
        if ($restoreFailures.Count) { Reject 'DIMENSION_OUTCOME_REQUIRES_REVIEW' ('Native rollback could not restore handles '+($restoreFailures -join ',')) }
        throw
    }
}
try {
    . (Join-Path $PSScriptRoot 'vendors.ps1')
    Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class ArchJIAWindow { [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }' | Out-Null
    $catalog=Get-CadVendorCatalog
    $selection=$request.selection
    if ($null -eq $selection) { $selection=@{vendor='auto'} }
    $candidates=Get-CadProgIdCandidates $catalog $selection (Get-CadRegisteredProgIds)
    $found=Get-CadExistingSessions $candidates {param($progid) [Runtime.InteropServices.Marshal]::GetActiveObject($progid)} {
        param($window)
        [uint32]$number=0;[void][ArchJIAWindow]::GetWindowThreadProcessId([IntPtr]$window,[ref]$number)
        $nativeProcess=Get-Process -Id $number -ErrorAction Stop
        @{process_id=[int]$number;executable=$nativeProcess.ProcessName+'.exe'}
    }
    if ($found.sessions.Count -eq 0) {
        Reject 'HOST_UNAVAILABLE' ('No accessible existing CAD session; no application created. Attachment diagnostics: '+(@($found.failures | Select-Object -First 18) -join ', '))
    }
    $cadSession=Select-CadSession $found.sessions $selection $request.expected
    $app=$cadSession.application;$activeProgId=$cadSession.progid
    try { $doc = $app.ActiveDocument } catch { Reject 'DOCUMENT_REQUIRED' 'Open the intended CAD document first' }
    if ($null -eq $doc) { Reject 'DOCUMENT_REQUIRED' 'Open the intended CAD document first' }
    try { $cadVersion=[string]$app.Version } catch { $cadVersion='unavailable' }
    $identity = Identity $doc
    $method = [string]$request.method
    $argsData = $request.params
    $reads = @('bridge_status','get_document_info','export_context','verify_plan')
    if ($reads -notcontains $method) {
        if (($argsData.confirmed -isnot [bool]) -or !$argsData.confirmed) { Reject 'CONFIRMATION_REQUIRED' 'confirmed:true is required' }
        if ($null -eq $request.expected -or $request.expected.process_id -ne $identity.process_id -or $request.expected.document_key -ne $identity.document_key) { Reject 'DOCUMENT_CHANGED' 'CAD process/document binding changed' }
    }
    Assert-CadOperation $app $doc $method $argsData
    switch ($method) {
        'bridge_status' { $data=@{application='cad';transport='existing-session-com';process_id=$identity.process_id;document_key=$identity.document_key;protocol='archjia.bridge/1';vendor=$cadSession.vendor;progid=$activeProgId;host_version=$cadVersion;capabilities=$identity.capabilities} }
        'get_document_info' { $data=$identity }
        'load_bridge' { $data=@{completed=$true;mode='direct-com';plugin_required=$false;document=$identity} }
        'run_command' {
            $doc.SendCommand(([string]$argsData.command)+"`n")
            $data=@{submitted=$true;completed=$false;status='EXECUTION_PENDING';document=$identity;message='CAD SendCommand is asynchronous. Inspect command state and native results; never replay automatically.'}
        }
        'open_drawing' {
            $path=[IO.Path]::GetFullPath([string]$argsData.drawing_path)
            if (![IO.File]::Exists($path)) { Reject 'FILE_MISSING' 'Drawing does not exist' }
            $opened=$app.Documents.Open($path)
            $data=Identity $opened
            $data.completed=$true
        }
        'export_context' {
            $items=@()
            foreach ($entity in $doc.ModelSpace) {
                if ($items.Count -ge 100000) { Reject 'SCENE_TOO_LARGE' 'CAD context exceeds 100000 entities' }
                try { $items+=EntityGeometry $entity }
                catch { $items+=@{handle=[string]$entity.Handle;native_type=[string]$entity.ObjectName;layer=[string]$entity.Layer;supported=$false;readback_error=$_.Exception.Message} }
            }
            $unsupported=@($items | Where-Object {!$_.supported})
            $data=@{document=$identity;entities=$items;readback=$true;readback_scope='native-2d-geometry-and-measurements';geometry_readback=$true;unsupported_entity_count=$unsupported.Count}
        }
        'draw_plan' {
            $operationContext='draw_plan.preflight'
            $plan=$argsData.plan
            if ($plan.schema_version -ne 'archjia-plan/1' -or $plan.units -ne 'mm') { Reject 'PLAN_SCHEMA_INVALID' 'Expected archjia-plan/1 in millimeters' }
            foreach ($entry in $plan.entities) {
                if (@('line','polyline','text','dimension','circle','arc','hatch') -notcontains $entry.type) { Reject 'UNSUPPORTED_ENTITY' ([string]$entry.type) }
            }
            # All known rules, fonts and linetypes are checked before geometry.
            $prepared=PreflightDraftingProfile $doc $argsData.drafting_profile
            if ($argsData.use_active_document -ne $true) {
                $doc=New-CadDrawingTarget $app $argsData
                # Only this newly created, fully preflighted ArchJIA-owned
                # document is initialized. Do not reuse capabilities from the
                # previous active document as evidence for the new target.
                $prepared=PreflightDraftingProfile $doc $argsData.drafting_profile
                $doc.SetVariable('INSUNITS',4)
            }
            if ([int]$doc.GetVariable('INSUNITS') -ne 4) { Reject 'UNITS_MISMATCH' 'CAD drawing must use millimeters (INSUNITS=4); no existing drawing units were changed' }
            if ($argsData.save_as) { AssertOutput ([string]$argsData.save_as) '.dwg' }
            $operationContext='draw_plan.start_undo'
            $doc.StartUndoMark();$undoStarted=$true
            $operationContext='draw_plan.text_style'
            EnsureDraftingTextStyle $doc $prepared
            $mapping=@();$auxiliary=New-Object System.Collections.Generic.List[string]
            foreach ($entry in $plan.entities) {
                $operationContext='draw_plan.create source_id='+[string]$entry.id+' type='+[string]$entry.type
                $beforeAuxiliary=$auxiliary.Count
                $entity=AddPlanEntity $doc $entry $created $auxiliary
                $operationContext='draw_plan.style source_id='+[string]$entry.id+' type='+[string]$entry.type
                ApplyDraftingProfile $doc $entry $entity $prepared
                for ($i=$beforeAuxiliary;$i -lt $auxiliary.Count;$i++) {
                    ApplyDraftingProfile $doc $entry ($doc.HandleToObject([string]$auxiliary[$i])) $prepared
                }
                $mapping+=@{source_id=[string]$entry.id;handle=[string]$entity.Handle;type=[string]$entity.ObjectName}
            }
            $styleReceipt=@{entities=$mapping;drafting_profile=$argsData.drafting_profile;resolved_font_file=$prepared.font_file}
            $operationContext='draw_plan.verify_geometry'
            $check=VerifyGeometry $doc $plan $styleReceipt
            if (!$check.geometry_verified) { Reject 'DRAW_GEOMETRY_UNVERIFIED' (($check.mismatches | ConvertTo-Json -Depth 8 -Compress)) }
            $operationContext='draw_plan.end_undo'
            $doc.EndUndoMark();$undoStarted=$false
            if ($argsData.save_as) { $doc.SaveAs([string]$argsData.save_as) }
            $data=Identity $doc
            $data.completed=$true;$data.plan_sha256=[string]$argsData.plan_sha256
            $data.created_ids=@($mapping | ForEach-Object {$_.handle});$data.entities=$mapping
            $data.auxiliary_ids=@($auxiliary.ToArray());$data.geometry_verified=$true;$data.dimensions=$check.dimensions
            $data.text_layouts=@($check.entities | Where-Object {$_.type -eq 'text' -and $_.multiline} | ForEach-Object {@{source_id=$_.source_id;handle=$_.handle;resolved_width_mm=$_.resolved_width_mm;height_mm=$_.height_mm;rotation_deg=$_.rotation_deg}})
            if ($prepared) { $data.drafting_profile=$argsData.drafting_profile;$data.resolved_font_file=[string]$prepared.font_file;$data.drafting_verified=$true;$data.font_glyph_rendering_verified=$false }
            $data.receipt_hash=HashText (($data | ConvertTo-Json -Depth 50 -Compress))
        }
        'verify_plan' {
            if ($argsData.report.document_key -ne $identity.document_key -or $argsData.report.process_id -ne $identity.process_id) { Reject 'DOCUMENT_CHANGED' 'Verification requires the receipt document' }
            if ($identity.units -ne 4) { Reject 'UNITS_MISMATCH' 'Receipt geometry must still be in a millimeter drawing' }
            if ($argsData.report.plan_sha256 -ne $argsData.plan_sha256) { Reject 'PLAN_CHANGED' 'Plan hash differs from the native drawing receipt' }
            $data=VerifyGeometry $doc $argsData.plan $argsData.report
            $data.process_id=$identity.process_id;$data.document_key=$identity.document_key;$data.plan_sha256=[string]$argsData.plan_sha256
        }
        'sync_dimensions' {
            if ($argsData.report.document_key -ne $identity.document_key -or $argsData.report.process_id -ne $identity.process_id) { Reject 'DOCUMENT_CHANGED' 'Dimension sync requires the receipt document' }
            if ($identity.units -ne 4) { Reject 'UNITS_MISMATCH' 'Dimension sync requires millimeter drawing units' }
            $data=SyncDimensions $doc $argsData.plan $argsData.report
            $data.document=Identity $doc
        }
        'export_pdf' {
            if ($argsData.report.document_key -ne $identity.document_key) { Reject 'DOCUMENT_CHANGED' 'PDF proof must use the receipt document' }
            $output=[string]$argsData.output_path;AssertOutput $output '.pdf'
            if ([string]$doc.ActiveLayout.ConfigName -notmatch '(?i)pdf') { Reject 'PLOT_CONFIGURATION_REQUIRED' 'Configure the intended PDF layout in CAD before export; no plot settings changed' }
            $completed=$doc.Plot.PlotToFile($output)
            if (!$completed -or ![IO.File]::Exists($output)) { Reject 'PLOT_FAILED' 'CAD did not produce a PDF' }
            $data=@{completed=$true;output_path=$output;bytes=(Get-Item -LiteralPath $output).Length;document=$identity}
        }
        default { Reject 'UNSUPPORTED_METHOD' $method }
    }
    @{ok=$true;result=$data} | ConvertTo-Json -Depth 80 -Compress | ForEach-Object {[Console]::Out.WriteLine($_)}
} catch {
    $failureContext=$operationContext
    $failureLine=$_.InvocationInfo.ScriptLineNumber
    $failureHResult=$_.Exception.HResult
    $failureMessage=$_.Exception.Message
    $deleteAttempts=0;$deleteFailures=0
    if ($undoStarted -and $null -ne $doc) {
        foreach ($entity in $created) { $deleteAttempts++;try { $entity.Delete() } catch { $deleteFailures++ } }
        try { $doc.EndUndoMark() } catch {}
    }
    $parts=$failureMessage.Split('|',2)
    $code='CAD_ERROR';$message=$failureMessage
    if ($parts.Length -eq 2) {$code=$parts[0];$message=$parts[1]}
    $message+=' [context='+$failureContext+'; worker_line='+[string]$failureLine+'; created_before_failure='+[string]$created.Count+'; owned_delete_attempts='+[string]$deleteAttempts+'; owned_delete_failures='+[string]$deleteFailures+']'
    @{ok=$false;error=@{code=$code;message=$message;context=$failureContext;worker_line=$failureLine;hresult=$failureHResult;automatic_replay=$false;created_entities=$created.Count;owned_delete_attempts=$deleteAttempts;owned_delete_failures=$deleteFailures}} | ConvertTo-Json -Depth 10 -Compress | ForEach-Object {[Console]::Out.WriteLine($_)}
}
