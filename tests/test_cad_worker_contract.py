"""Execute the production PowerShell geometry code against an in-memory COM double.

This checks transformations/readback and rollback without opening AutoCAD. It does
not establish live COM compatibility; that requires a licensed running host.
"""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which('powershell.exe')
PRELUDE = r'''
$ErrorActionPreference='Stop'
[Console]::InputEncoding=New-Object Text.UTF8Encoding($false)
[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false)
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('F:\ArchJIA\bridges\cad\worker.ps1',[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst]},$true) | ForEach-Object { Invoke-Expression $_.Extent.Text }
$inputData=[Console]::In.ReadToEnd() | ConvertFrom-Json
$script:all=New-Object Collections.Generic.List[object]
function NewEntity($type,$fields) {
    $value=[pscustomobject]@{ObjectName=$type;Handle=([string]($script:all.Count+100));Layer='0';Normal=[double[]]@(0,0,1);Elevation=0.0;Color=7;Lineweight=-1;Linetype='ByLayer';StyleName='STANDARD';ScaleFactor=1.0}
    foreach ($key in $fields.Keys) { $value | Add-Member NoteProperty $key $fields[$key] -Force }
    $value | Add-Member ScriptMethod GetBulge {param($index) return 0.0}
    $value | Add-Member ScriptMethod Update {}
    $value | Add-Member ScriptMethod Delete { $this | Add-Member NoteProperty Deleted $true -Force }
    if ($type -eq 'AcDbAlignedDimension') {
        $value | Add-Member ScriptProperty Measurement {
            if ($this.BadMeasurement) { return 1.0 }
            $dx=$this.ExtLine2Point[0]-$this.ExtLine1Point[0];$dy=$this.ExtLine2Point[1]-$this.ExtLine1Point[1]
            return [Math]::Sqrt($dx*$dx+$dy*$dy)
        }
    }
    $script:all.Add($value)
    return $value
}
$space=[pscustomobject]@{}
function AssertPointVariant($value) {
    if ($value -isnot [double[]] -or $value.Length -ne 3) {throw 'Native point VARIANT requires a three-element Double[]/SAFEARRAY(R8), not Object[]'}
}
$space | Add-Member ScriptMethod AddLine {param($a,$b) AssertPointVariant $a;AssertPointVariant $b;return (NewEntity 'AcDbLine' @{StartPoint=$a;EndPoint=$b})}
$space | Add-Member ScriptMethod AddLightWeightPolyline {param($c) return (NewEntity 'AcDbPolyline' @{Coordinates=$c;Closed=$false})}
$space | Add-Member ScriptMethod AddText {param($text,$p,$height) AssertPointVariant $p;return (NewEntity 'AcDbText' @{TextString=$text;InsertionPoint=$p;Height=$height;Rotation=0.0})}
$space | Add-Member ScriptMethod AddMText {
    param($p,$width,$text)
    AssertPointVariant $p
    $value=NewEntity 'AcDbMText' @{InsertionPoint=$p;Width=$width;TextString=$text;Height=1.0;Rotation=0.0;AttachmentPoint=1}
    $value.PSObject.Properties.Remove('ScaleFactor')
    return $value
}
$space | Add-Member ScriptMethod AddCircle {param($p,$r) AssertPointVariant $p;return (NewEntity 'AcDbCircle' @{Center=$p;Radius=$r})}
$space | Add-Member ScriptMethod AddArc {param($p,$r,$a,$b) AssertPointVariant $p;return (NewEntity 'AcDbArc' @{Center=$p;Radius=$r;StartAngle=$a;EndAngle=$b})}
$space | Add-Member ScriptMethod AddDimAligned {param($a,$b,$at) AssertPointVariant $a;AssertPointVariant $b;AssertPointVariant $at;return (NewEntity 'AcDbAlignedDimension' @{ExtLine1Point=$a;ExtLine2Point=$b;TextPosition=$at;TextOverride='forged';LinearScaleFactor=10.0;BadMeasurement=$false;TextStyle='STANDARD';TextHeight=1.0;ArrowheadSize=1.0;TextGap=0.5;PrimaryUnitsPrecision=2;SuppressTrailingZeros=$false;ExtensionLineOffset=1.0;ExtensionLineExtend=2.0;DimensionLineWeight=-1;ExtensionLineWeight=-1;TextColor=0;DimensionLineColor=0;ExtensionLineColor=0})}
$space | Add-Member ScriptMethod AddHatch {
    param($kind,$pattern,$associative)
    $h=NewEntity 'AcDbHatch' @{PatternName=$pattern;PatternScale=1.0;PatternAngle=0.0;HatchStyle=0;Area=0.0;NumberOfLoops=0;Loops=(New-Object Collections.Generic.List[object]);Calls=(New-Object Collections.Generic.List[string]);AssociativeHatch=$associative}
    $h | Add-Member ScriptMethod AppendOuterLoop {param($loop) $this.Calls.Add('outer');$this.Loops.Add($loop[0]);$this.NumberOfLoops=$this.Loops.Count}
    $h | Add-Member ScriptMethod AppendInnerLoop {param($loop) if ($this.NumberOfLoops -eq 0) {throw 'outer required'};$this.Calls.Add('inner');$this.Loops.Add($loop[0]);$this.NumberOfLoops=$this.Loops.Count}
    $h | Add-Member ScriptMethod Evaluate {
        $this.Calls.Add('evaluate');$area=RingArea (PolylinePoints $this.Loops[0])
        for ($i=1;$i -lt $this.Loops.Count;$i++) { $area-=(RingArea (PolylinePoints $this.Loops[$i])) }
        $this.Area=$area
    }
    $h | Add-Member ScriptMethod GetLoopAt {param($index,[ref]$output) $output.Value=[object[]]@($this.Loops[$index])}
    return $h
}
$layers=[pscustomobject]@{}
$layers | Add-Member ScriptMethod Item {param($name) return [pscustomobject]@{Name=$name}}
$script:styleStore=@{}
$styles=[pscustomobject]@{}
$styles | Add-Member ScriptMethod Item {param($name) if (!$script:styleStore.ContainsKey($name)) {throw 'style missing'};return $script:styleStore[$name]}
$styles | Add-Member ScriptMethod Add {param($name) $style=[pscustomobject]@{Name=$name;FontFile='';Width=1.0;Height=0.0;ObliqueAngle=0.0;TextGenerationFlag=0;BigFontFile=''};$script:styleStore[$name]=$style;return $style}
$linetypes=[pscustomobject]@{Names=@('Continuous','CENTER')}
$linetypes | Add-Member ScriptMethod Item {param($name) if ($this.Names -notcontains $name) {throw 'linetype missing'};return [pscustomobject]@{Name=$name}}
$document=[pscustomobject]@{ModelSpace=$space;Layers=$layers;Starts=0;Ends=0;TextStyles=$styles;Linetypes=$linetypes}
$document | Add-Member ScriptMethod HandleToObject {param($handle) $result=@($script:all | Where-Object {$_.Handle -eq $handle -and !$_.Deleted});if ($result.Count -ne 1) {throw 'missing'};return $result[0]}
$document | Add-Member ScriptMethod StartUndoMark {$this.Starts++}
$document | Add-Member ScriptMethod EndUndoMark {$this.Ends++}
$owned=New-Object Collections.Generic.List[object]
$auxiliary=New-Object Collections.Generic.List[string]
$prepared=PreflightDraftingProfile $document $inputData.drafting_profile
EnsureDraftingTextStyle $document $prepared
$mapping=@()
foreach ($entry in $inputData.plan.entities) {
    $previousAux=$auxiliary.Count
    $entity=AddPlanEntity $document $entry $owned $auxiliary
    ApplyDraftingProfile $document $entry $entity $prepared
    for ($i=$previousAux;$i -lt $auxiliary.Count;$i++) {ApplyDraftingProfile $document $entry ($document.HandleToObject($auxiliary[$i])) $prepared}
    $mapping+=@{source_id=[string]$entry.id;handle=[string]$entity.Handle;type=[string]$entity.ObjectName}
}
$report=@{entities=$mapping;drafting_profile=$inputData.drafting_profile;resolved_font_file=$prepared.font_file}
'''


def plan(*entities):
    return {'schema_version': 'archjia-plan/1', 'units': 'mm', 'entities': list(entities)}


@unittest.skipUnless(SHELL, 'PowerShell 5 is required for the Windows COM contract')
class CadWorkerContractTests(unittest.TestCase):
    def run_ps(self, model, action, profile=None):
        prelude=PRELUDE.replace(r'F:\ArchJIA\bridges\cad\worker.ps1',str(ROOT/'bridges/cad/worker.ps1').replace("'","''"))
        script = prelude + '\n' + action + '\n$result | ConvertTo-Json -Depth 60 -Compress | ForEach-Object {[Console]::Out.WriteLine($_)}'
        # This is only an encoded command, not dynamic shell interpolation.
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        proc = subprocess.run([SHELL, '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                              input=json.dumps({'plan': model,'drafting_profile':profile}), capture_output=True, text=True,
                              encoding='utf-8', timeout=30)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_native_roundtrip_all_seven_primitives(self):
        model = plan(
            {'id':'l','type':'line','start_mm':[0,0],'end_mm':[30,40]},
            {'id':'p','type':'polyline','points_mm':[[0,0],[20,0],[20,10]],'closed':False},
            {'id':'t','type':'text','position_mm':[6,7],'height_mm':3,'text':'房间 A'},
            {'id':'c','type':'circle','center_mm':[7,8],'radius_mm':4},
            {'id':'a','type':'arc','center_mm':[9,10],'radius_mm':8,'start_angle_deg':270,'end_angle_deg':360},
            {'id':'d','type':'dimension','start_mm':[0,0],'end_mm':[30,40],'offset_mm':10},
            {'id':'h','type':'hatch','loops_mm':[[[0,0],[100,0],[100,100],[0,100]],[[25,25],[75,25],[75,75],[25,75]]],'pattern':'ANSI31','scale':2,'angle_deg':45})
        result=self.run_ps(model, "$result=VerifyGeometry $document $inputData.plan $report;$result.auxiliary_count=$auxiliary.Count;$result.hatch_calls=@(($script:all | Where-Object {$_.ObjectName -eq 'AcDbHatch'}).Calls)")
        self.assertTrue(result['geometry_verified'],result)
        self.assertEqual(7,len(result['entities']))
        self.assertEqual(2,result['auxiliary_count'])
        self.assertEqual(['outer','inner','evaluate'],result['hatch_calls'])
        self.assertEqual(50,result['dimensions'][0]['measurement_mm'])
        self.assertEqual('',result['dimensions'][0]['text_override'])

    def test_point_and_dimension_arguments_keep_double_safearray_variant(self):
        model=plan({'id':'text','type':'text','position_mm':[12,34],'height_mm':3,'text':'Native point variant'},
                   {'id':'dim','type':'dimension','start_mm':[0,0],'end_mm':[30,40],'offset_mm':10})
        result=self.run_ps(model,r'''
$point=Point3 @(12,34)
$location=DimensionLocation (Point3 @(0,0)) (Point3 @(30,40)) 10
$rejected=$false
try { AssertPointVariant ([object[]]@(12.0,34.0,0.0)) } catch { $rejected=$true }
$result=@{point_type=$point.GetType().FullName;dimension_location_type=$location.GetType().FullName;
    point_values=@($point);dimension_location_values=@($location);variant_array_rejected=$rejected;
    text_insertion_type=$script:all[0].InsertionPoint.GetType().FullName;
    dimension_endpoint_type=$script:all[1].ExtLine2Point.GetType().FullName}
''')
        self.assertEqual('System.Double[]',result['point_type'])
        self.assertEqual('System.Double[]',result['dimension_location_type'])
        self.assertEqual('System.Double[]',result['text_insertion_type'])
        self.assertEqual('System.Double[]',result['dimension_endpoint_type'])
        self.assertEqual([12,34,0],result['point_values'])
        self.assertEqual([7,26,0],result['dimension_location_values'])
        self.assertTrue(result['variant_array_rejected'])

    def test_existing_handle_with_modified_geometry_fails(self):
        result=self.run_ps(plan({'id':'circle','type':'circle','center_mm':[10,20],'radius_mm':8}),
            "$script:all[0].Radius=9;$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['verified'])
        self.assertEqual([],result['missing_ids'])
        self.assertIn('radius_mm',result['mismatches'][0]['fields'])

    def test_rotated_text_keeps_degree_semantics_and_detects_change(self):
        model=plan({'id':'t','type':'text','position_mm':[10,20],'height_mm':200,'text':'Axis A','rotation_deg':90})
        result=self.run_ps(model,"$result=VerifyGeometry $document $inputData.plan $report")
        self.assertTrue(result['geometry_verified']);self.assertEqual(90,result['entities'][0]['rotation_deg'])
        result=self.run_ps(model,"$script:all[0].Rotation=0;$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['geometry_verified']);self.assertIn('rotation_deg',result['mismatches'][0]['fields'])

    def test_mtext_preserves_literal_content_width_height_rotation_and_style(self):
        text='Office {A}\\P literal\nArea 12 m²'
        model=plan({'id':'room','type':'text','position_mm':[10,20],'height_mm':200,'text':text,'width_mm':3500,'rotation_deg':30,'layer':'AJ-ANNO'})
        with tempfile.TemporaryDirectory() as temporary:
            font=Path(temporary)/'test.ttf';font.write_bytes(b'COM double font file')
            result=self.run_ps(model,"$result=VerifyGeometry $document $inputData.plan $report",self.drafting_profile(font))
        self.assertTrue(result['geometry_verified'],result)
        entity=result['entities'][0]
        self.assertEqual('AcDbMText',entity['native_type']);self.assertEqual(text,entity['text'])
        self.assertEqual(3500,entity['width_mm']);self.assertEqual(200,entity['height_mm']);self.assertAlmostEqual(30,entity['rotation_deg'])
        self.assertEqual('text-style',entity['drafting']['width_factor_scope'])

    def test_multiline_default_width_and_changed_width_readback(self):
        model=plan({'id':'room','type':'text','position_mm':[0,0],'height_mm':200,'text':'Room\nArea 12 m²'})
        result=self.run_ps(model,"$result=VerifyGeometry $document $inputData.plan $report")
        self.assertTrue(result['geometry_verified']);self.assertEqual(2400,result['entities'][0]['resolved_width_mm'])
        result=self.run_ps(model,"$script:all[0].Width=123;$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['geometry_verified']);self.assertIn('width_mm',result['mismatches'][0]['fields'])

    def test_dimension_entity_precision_overrides_profile_default(self):
        model=plan({'id':'dim','type':'dimension','layer':'AJ-ANNO','start_mm':[0,0],'end_mm':[3000,4000],'offset_mm':300,'precision':2})
        with tempfile.TemporaryDirectory() as temporary:
            font=Path(temporary)/'test.ttf';font.write_bytes(b'COM double font file')
            result=self.run_ps(model,"$result=VerifyGeometry $document $inputData.plan $report",self.drafting_profile(font))
            self.assertTrue(result['geometry_verified'],result);self.assertEqual(2,result['entities'][0]['precision'])
            result=self.run_ps(model,"$script:all[0].PrimaryUnitsPrecision=4;$result=VerifyGeometry $document $inputData.plan $report",self.drafting_profile(font))
            self.assertFalse(result['geometry_verified']);self.assertIn('precision',result['mismatches'][0]['fields'])

    def test_missing_handle_and_wrong_type_are_not_verified(self):
        model=plan({'id':'x','type':'line','start_mm':[0,0],'end_mm':[5,0]})
        result=self.run_ps(model,"$script:all[0].ObjectName='AcDbCircle';$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['geometry_verified']);self.assertIn('geometry_readback',result['mismatches'][0]['fields'])
        result=self.run_ps(model,"$script:all[0].Delete();$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['verified']);self.assertEqual(['100'],result['missing_ids'])

    def test_native_dimension_sync_updates_endpoints_and_measurement(self):
        model=plan({'id':'d','type':'dimension','start_mm':[0,0],'end_mm':[30,40],'offset_mm':10})
        result=self.run_ps(model,"$script:all[0].ExtLine2Point=[double[]]@(99,0,0);$script:all[0].TextOverride='fake 50';$result=SyncDimensions $document $inputData.plan $report;$result.starts=$document.Starts;$result.ends=$document.Ends")
        self.assertTrue(result['completed']);self.assertEqual(50,result['dimensions'][0]['measurement_mm'])
        self.assertEqual('',result['dimensions'][0]['text_override']);self.assertEqual([30,40],result['dimensions'][0]['end_mm'])
        self.assertEqual(1,result['starts']);self.assertEqual(1,result['ends'])

    def test_sync_failed_readback_restores_previous_native_values(self):
        model=plan({'id':'d','type':'dimension','start_mm':[0,0],'end_mm':[30,40],'offset_mm':10})
        result=self.run_ps(model,"$script:all[0].ExtLine2Point=[double[]]@(99,0,0);$script:all[0].TextOverride='previous';$script:all[0].BadMeasurement=$true;try {SyncDimensions $document $inputData.plan $report;throw 'unexpected success'} catch {$failure=$_.Exception.Message};$result=@{failure=$failure;end=@($script:all[0].ExtLine2Point);override=$script:all[0].TextOverride;starts=$document.Starts;ends=$document.Ends}")
        self.assertIn('DIMENSION_READBACK_FAILED',result['failure'])
        self.assertEqual([99,0,0],result['end']);self.assertEqual('previous',result['override'])
        self.assertEqual(result['starts'],result['ends'])

    def test_hatch_void_loop_and_dimension_override_are_verified(self):
        model=plan({'id':'h','type':'hatch','loops_mm':[[[0,0],[100,0],[100,100],[0,100]],[[25,25],[75,25],[75,75],[25,75]]],'pattern':'SOLID'},
                   {'id':'d','type':'dimension','start_mm':[0,0],'end_mm':[3,4],'offset_mm':10})
        result=self.run_ps(model,"$script:all[1].Coordinates[0]=26;($script:all | Where-Object {$_.ObjectName -eq 'AcDbAlignedDimension'}).TextOverride='5';$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['verified']);self.assertEqual(2,len(result['mismatches']))
        self.assertIn('loops_mm',result['mismatches'][0]['fields'])
        self.assertIn('text_override',result['mismatches'][1]['fields'])

    def test_duplicate_receipt_mapping_rejected(self):
        model=plan({'id':'x','type':'line','start_mm':[0,0],'end_mm':[5,0]})
        result=self.run_ps(model,"$report.entities+=@{source_id='x';handle='101';type='AcDbLine'};try {VerifyGeometry $document $inputData.plan $report;throw 'unexpected success'} catch {$result=@{error=$_.Exception.Message}}")
        self.assertIn('INVALID_NATIVE_RECEIPT',result['error'])

    def test_native_closed_ring_orientation_is_equivalent_but_z_change_is_not(self):
        model=plan({'id':'p','type':'polyline','points_mm':[[0,0],[100,0],[100,50],[0,50]],'closed':True})
        result=self.run_ps(model,"$script:all[0].Coordinates=[double[]]@(100,50,100,0,0,0,0,50);$result=VerifyGeometry $document $inputData.plan $report")
        self.assertTrue(result['geometry_verified'])
        result=self.run_ps(model,"$script:all[0].Elevation=25;$result=VerifyGeometry $document $inputData.plan $report")
        self.assertFalse(result['geometry_verified']);self.assertIn('not_world_xy',result['mismatches'][0]['fields'])

    def test_sync_preflights_all_mapping_before_mutation(self):
        model=plan({'id':'d1','type':'dimension','start_mm':[0,0],'end_mm':[3,4],'offset_mm':10},
                   {'id':'d2','type':'dimension','start_mm':[0,0],'end_mm':[6,8],'offset_mm':20})
        result=self.run_ps(model,"$script:all[0].ExtLine2Point=[double[]]@(99,0,0);$report.entities=@($report.entities[0]);try {SyncDimensions $document $inputData.plan $report;throw 'unexpected success'} catch {$result=@{error=$_.Exception.Message;starts=$document.Starts;first_end=@($script:all[0].ExtLine2Point)}}")
        self.assertIn('INVALID_NATIVE_RECEIPT',result['error']);self.assertEqual(0,result['starts']);self.assertEqual([99,0,0],result['first_end'])

    def drafting_profile(self,font):
        return {'schema_version':'archjia-drafting/1','layers':[{'name':'AJ-ANNO','color':2,'lineweight':18,'linetype':'Continuous'}],
                'text_style':{'name':'AJ-TEST-123','font_candidates':[str(font)],'height_mm':175,'width_factor':0.8},
                'dimension_style':{'text_height_mm':175,'arrow_size_mm':125,'gap_mm':40,'scale_factor':1,'precision':4,'suppress_trailing_zeros':True,'extension_offset_mm':50,'extension_beyond_mm':100}}

    def test_drafting_style_applies_and_reads_back_without_overriding_text_geometry(self):
        model=plan({'id':'t','type':'text','layer':'AJ-ANNO','position_mm':[10,20],'height_mm':200,'text':'Office'},
                   {'id':'d','type':'dimension','layer':'AJ-ANNO','start_mm':[0,0],'end_mm':[3000,4000],'offset_mm':300})
        with tempfile.TemporaryDirectory() as temporary:
            font=Path(temporary)/'test.ttf';font.write_bytes(b'COM double font file')
            result=self.run_ps(model,"$result=VerifyGeometry $document $inputData.plan $report;$result.style_count=$script:styleStore.Count",self.drafting_profile(font))
        self.assertTrue(result['geometry_verified'],result);self.assertEqual(1,result['style_count'])
        self.assertEqual(200,result['entities'][0]['height_mm'])
        self.assertEqual(0.8,result['entities'][0]['drafting']['text_width'])
        self.assertEqual(175,result['entities'][1]['drafting']['text_height_mm'])
        self.assertEqual(125,result['entities'][1]['drafting']['arrow_size_mm'])
        self.assertEqual(18,result['entities'][1]['drafting']['dimension_lineweight'])
        self.assertEqual(5000,result['dimensions'][0]['measurement_mm'])

    def test_drafting_style_change_cannot_pass_geometry_verification(self):
        model=plan({'id':'d','type':'dimension','layer':'AJ-ANNO','start_mm':[0,0],'end_mm':[3000,4000],'offset_mm':300})
        with tempfile.TemporaryDirectory() as temporary:
            font=Path(temporary)/'test.ttf';font.write_bytes(b'COM double font file')
            result=self.run_ps(model,"$script:all[0].TextHeight=3;$script:all[0].Lineweight=35;$result=VerifyGeometry $document $inputData.plan $report",self.drafting_profile(font))
        self.assertFalse(result['geometry_verified'])
        self.assertIn('text_height_mm',result['mismatches'][0]['fields']);self.assertIn('lineweight',result['mismatches'][0]['fields'])

    def test_profile_preflight_rejects_required_unknown_rule_or_missing_resources(self):
        # Catch inside the harness before Ensure/Create, retaining the counts.
        preflight_action="$result=@{error=$failure;entity_count=$script:all.Count;style_count=$script:styleStore.Count}"
        original_prelude=PRELUDE
        # The production preflight is called before the harness's entity loop.
        prefix=original_prelude.split('$prepared=PreflightDraftingProfile')[0]
        cases=[('dimension_style',{'unknown_required_rule':True},'UNSUPPORTED_DRAFTING_RULE'),
               ('font',None,'FONT_REQUIRED'),('linetype',None,'LINETYPE_REQUIRED')]
        with tempfile.TemporaryDirectory() as temporary:
            font=Path(temporary)/'test.ttf';font.write_bytes(b'COM double font file')
            for kind,mutation,expected in cases:
                profile=self.drafting_profile(font)
                if kind=='dimension_style':profile[kind].update(mutation)
                elif kind=='font':profile['text_style']['font_candidates']=[str(font.with_name('missing.ttf'))]
                else:profile['layers'][0]['linetype']='NOT_LOADED'
                script=prefix+"\ntry {$null=PreflightDraftingProfile $document $inputData.drafting_profile} catch {$failure=$_.Exception.Message}\n"+preflight_action+"\n$result | ConvertTo-Json -Depth 8 -Compress"
                encoded=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
                proc=subprocess.run([SHELL,'-NoProfile','-NonInteractive','-EncodedCommand',encoded],input=json.dumps({'plan':plan(),'drafting_profile':profile}),capture_output=True,text=True,encoding='utf-8',timeout=30)
                self.assertEqual(0,proc.returncode,proc.stderr);result=json.loads(proc.stdout)
                self.assertIn(expected,result['error']);self.assertEqual(0,result['entity_count']);self.assertEqual(0,result['style_count'])


if __name__ == '__main__':
    unittest.main()
