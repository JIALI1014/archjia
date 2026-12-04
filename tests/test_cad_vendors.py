"""Multi-vendor discovery and real PowerShell selection/capability contracts.

COM attachment is injected in the module harness; no installed host is launched
or edited. These tests certify the adapter contract, not vendor/version behavior.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import cad_vendors as v
import connect_hosts as c
from core import cad
from core.native import NativeError
PS=Path('C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe')

class CadVendorTests(unittest.TestCase):
    def test_exact_vendor_classification_and_version_allowlist(self):
        for exe,progid,vendor in [('acad.exe','AutoCAD.Application.25.1','autocad'),
                ('bricscad.exe','BricscadApp.AcadApplication.26','bricscad'),
                ('ZWCAD.exe','ZWCAD.Application.2026','zwcad'),
                ('gcad.exe','GstarCAD.Application.27','gstarcad')]:
            self.assertEqual(v.vendor_for_executable('C:/CAD/'+exe),vendor)
            self.assertEqual(v.vendor_for_progid(progid),vendor)
            self.assertEqual(v.vendor_for_display_name(vendor+' 2026 (English)'),vendor)
        for value in ['Other.AutoCAD.Application','AutoCAD.Application.Evil','ZWCAD.Application.1;bad','GstarCAD.ApplicationX']:
            self.assertIsNone(v.vendor_for_progid(value))
        self.assertIsNone(v.vendor_for_executable('not-acad.exe'))
        self.assertIsNone(v.vendor_for_display_name('Unrelated CAD Library'))

    def test_selection_is_explicit_and_rejects_mismatched_vendor(self):
        self.assertEqual(v.selection({}),{'vendor':'auto'})
        self.assertEqual(v.selection({'cad_vendor':'bricscad','cad_process_id':123,'cad_progid':'BricscadApp.AcadApplication.26'}),
                         {'vendor':'bricscad','process_id':123,'progid':'BricscadApp.AcadApplication.26'})
        for config in [{'cad_vendor':'unknown'},{'cad_process_id':True},{'cad_process_id':0},
                       {'cad_vendor':'zwcad','cad_progid':'AutoCAD.Application'}, {'cad_progid':'Other.App'}]:
            with self.assertRaises(ValueError):v.selection(config)

    def test_four_vendor_executables_and_running_sessions_are_discovered_without_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);registry=[];processes=[]
            for i,vendor in enumerate(v.catalog()):
                base=root/vendor['name'];base.mkdir();exe=base/vendor['executables'][0];exe.write_bytes(b'not executed')
                registry.append({'host':'cad','path':str(base),'name':vendor['name'],'vendor':vendor['id']})
                processes.append({'host':'cad','path':str(exe),'vendor':vendor['id'],'process_id':400+i})
            with mock.patch.object(c,'registry_locations',return_value=registry),mock.patch.object(c.subprocess,'run') as run:
                observed=c.discover(root,process_inventory=processes,hosts=['cad'])
            run.assert_not_called();result=observed['hosts']['cad']
            self.assertEqual({r['vendor'] for r in result['executables']},{r['id'] for r in v.catalog()})
            self.assertEqual(len(result['running_sessions']),4)
            self.assertFalse(result['live_connection_verified'])
            self.assertTrue(observed['no_application_started'])

    def test_third_party_folder_cannot_become_autocad_file_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);base=root/'ZWCAD';base.mkdir()
            (base/'zwcad.exe').write_bytes(b'fixture');(base/'accoreconsole.exe').write_bytes(b'wrong vendor')
            with mock.patch.object(c,'registry_locations',return_value=[{'host':'cad','name':'ZWCAD','vendor':'zwcad','path':str(base)}]):
                observed=c.discover(root,process_inventory=[],hosts=['cad'])['hosts']['cad']
            self.assertEqual(observed['file_engines'],[])
            self.assertTrue(observed['interactive_installed'])

    def test_display_icon_quotes_and_comma_paths(self):
        for value,expected in [('\"C:/CAD with spaces/cad.exe\",0','C:/CAD with spaces/cad.exe'),
                ('\"C:/CAD, local/cad.exe\",-1','C:/CAD, local/cad.exe'),('C:/CAD, local/cad.exe,2','C:/CAD, local/cad.exe')]:
            self.assertEqual(c.registry_path(value),expected)

    def test_python_worker_receives_selection_without_changing_config(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'config').mkdir();path=root/'config/archjia.json'
            (root/'core').mkdir();(root/'core/cad-vendors.json').write_bytes((ROOT/'core/cad-vendors.json').read_bytes())
            path.write_text(json.dumps({'cad_vendor':'zwcad','cad_process_id':42}))
            original=path.read_bytes()
            reply=mock.Mock(returncode=0,stdout=b'{"ok":true,"result":{}}',stderr=b'')
            with mock.patch.object(cad.subprocess,'run',return_value=reply) as run:
                cad.call(root,'get_document_info',{})
            request=json.loads(run.call_args.kwargs['input'])
            self.assertEqual(request['selection'],{'vendor':'zwcad','process_id':42})
            self.assertEqual(path.read_bytes(),original)
            path.write_text('{"cad_vendor":"zwcad","cad_progid":"AutoCAD.Application"}')
            with mock.patch.object(cad.subprocess,'run') as run:
                with self.assertRaisesRegex(NativeError,'CAD_SELECTION_INVALID'):cad.call(root,'get_document_info',{})
            run.assert_not_called()

    def test_read_timeout_does_not_claim_an_uncertain_write(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(cad.subprocess,'run',side_effect=subprocess.TimeoutExpired('worker',3)):
                with self.assertRaisesRegex(NativeError,'HOST_UNAVAILABLE'):
                    cad.call(folder,'get_document_info',{'timeout_seconds':3})
                with self.assertRaisesRegex(NativeError,'EXECUTION_UNCERTAIN'):
                    cad.call(folder,'draw_plan',{'timeout_seconds':3,'confirmed':True})

    def test_selection_uses_the_calling_projects_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'core').mkdir()
            data=json.loads((ROOT/'core/cad-vendors.json').read_text(encoding='utf-8'))
            data['vendors']=[v for v in data['vendors'] if v['id']=='zwcad']
            (root/'core/cad-vendors.json').write_text(json.dumps(data),encoding='utf-8')
            self.assertEqual(v.selection({'cad_vendor':'zwcad'},root)['vendor'],'zwcad')
            with self.assertRaises(ValueError):v.selection({'cad_vendor':'autocad'},root)

    @unittest.skipUnless(PS.is_file(),'Windows PowerShell required')
    def test_empty_enumerable_modelspace_probes_collection_api_without_enumerating_or_writing(self):
        # A native ModelSpace is an enumerable collection. Its API still exists
        # in an empty drawing; child APIs must not be mistaken for its API.
        code=r'''
$ErrorActionPreference='Stop'
function Reject($code,$message) {throw ($code+'|'+$message)}
. (Join-Path $env:ARCHJIA_TEST_ROOT 'bridges/cad/vendors.ps1')
Add-Type -TypeDefinition @'
using System.Collections;
public class EmptyCadSpace : ArrayList {
    public static int Calls = 0;
    public void AddLine() { Calls++; }
}
public class ChildCadEntity {
    public static int Calls = 0;
    public void AddCircle() { Calls++; }
}
public class EnumerableSpaceDocument {
    public object ModelSpace { get; set; }
    public bool ReadOnly { get; set; }
    public void StartUndoMark() { EmptyCadSpace.Calls++; }
    public void EndUndoMark() { EmptyCadSpace.Calls++; }
    public int GetVariable(string name) { return 4; }
}
'@
$space=[EmptyCadSpace]::new()
$oldProbe=@($space | Get-Member -Name 'AddLine' -MemberType Method -ErrorAction SilentlyContinue)
if ($oldProbe.Count -ne 0) {throw 'Fixture did not reproduce empty collection enumeration'}
if (!(Test-CadMethod $space 'AddLine')) {throw 'Empty drawing lost its collection AddLine API'}
if (Test-CadMethod $space 'AddCircle') {throw 'Unsupported collection API was invented'}
if (Test-CadMethod $null 'AddLine') {throw 'Null object was accepted'}
$document=[EnumerableSpaceDocument]::new();$document.ModelSpace=$space
$readiness=Get-CadMutationReadiness @{} $document
if (!$readiness.mutation_ready) {throw 'Empty writable drawing was not recognized'}
$document.ReadOnly=$true
$blocked=Get-CadMutationReadiness @{} $document
if ($blocked.mutation_ready -or !($blocked.blockers -contains 'DOCUMENT_READ_ONLY')) {throw 'Read-only guard was weakened'}
[void]$space.Add([ChildCadEntity]::new())
if (!(Test-CadMethod $space 'AddLine')) {throw 'Nonempty collection API was lost'}
if (Test-CadMethod $space 'AddCircle') {throw 'Child entity API escaped into collection capabilities'}
if ([EmptyCadSpace]::Calls -ne 0 -or [ChildCadEntity]::Calls -ne 0) {throw 'Capability inspection invoked a write'}
@{ok=$true;empty_collection_api_verified=$true;child_methods_not_promoted=$true;read_only_guard_preserved=$true;writes=([EmptyCadSpace]::Calls+[ChildCadEntity]::Calls)} | ConvertTo-Json -Compress
'''
        completed=subprocess.run([str(PS),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command',code],
            env={**os.environ,'ARCHJIA_TEST_ROOT':str(ROOT)},capture_output=True,timeout=35)
        self.assertEqual(completed.returncode,0,cad._decode_diagnostic(completed.stderr))
        result=json.loads(completed.stdout)
        self.assertTrue(result['empty_collection_api_verified'])
        self.assertTrue(result['child_methods_not_promoted'])
        self.assertTrue(result['read_only_guard_preserved'])
        self.assertEqual(result['writes'],0)

    @unittest.skipUnless(PS.is_file(),'Windows PowerShell required')
    def test_actual_powershell_registry_candidates_sessions_and_api_preflight(self):
        # Invoke the actual production functions, injecting only application and
        # process lookup. A missing API must be rejected before mutation.
        code=r'''
$ErrorActionPreference='Stop'
function Reject($code,$message) {throw ($code+'|'+$message)}
. (Join-Path $env:ARCHJIA_TEST_ROOT 'bridges/cad/vendors.ps1')
$catalog=Get-CadVendorCatalog
$candidates=Get-CadProgIdCandidates $catalog @{vendor='auto'} @('BricscadApp.AcadApplication.26','ZWCAD.Application.2026','Unrelated.App','AutoCAD.Application.Bad')
if (!($candidates.progid -contains 'BricscadApp.AcadApplication.26')) {throw 'Registered BricsCAD version omitted'}
if ($candidates.progid -contains 'Unrelated.App' -or $candidates.progid -contains 'AutoCAD.Application.Bad') {throw 'COM allowlist escaped'}
$only=Get-CadProgIdCandidates $catalog @{vendor='zwcad'} @('ZWCAD.Application.2026','AutoCAD.Application.25')
if (@($only | Where-Object {$_.vendor.id -ne 'zwcad'}).Count) {throw 'Wrong vendor included'}
$found=Get-CadExistingSessions $candidates {param($progid)
    if ($progid -like 'AutoCAD.Application*') {return [pscustomobject]@{HWND=101}}
    if ($progid -like 'BricscadApp.AcadApplication*') {return [pscustomobject]@{HWND=102}}
    throw 'not running'
} {param($window) @{process_id=[int]$window;executable=$(if ($window -eq 101) {'acad.exe'} else {'bricscad.exe'})}}
if ($found.sessions.Count -ne 2) {throw 'Version aliases were not deduplicated'}
$ambiguous=$false;try {Select-CadSession $found.sessions @{} $null | Out-Null} catch {$ambiguous=$_.Exception.Message.StartsWith('CAD_SESSION_AMBIGUOUS|')}
if (!$ambiguous) {throw 'Multiple sessions silently selected'}
$selected=Select-CadSession $found.sessions @{process_id=102} $null
if ($selected.vendor -ne 'bricscad') {throw 'Wrong selected native vendor'}
$bound=Select-CadSession $found.sessions @{} @{process_id=101}
if ($bound.vendor -ne 'autocad') {throw 'Bound PID ignored'}
$mismatch=$false;try {Select-CadSession $found.sessions @{process_id=102} @{process_id=101} | Out-Null} catch {$mismatch=$_.Exception.Message.StartsWith('DOCUMENT_CHANGED|')}
if (!$mismatch) {throw 'Conflicting binding accepted'}
$spoof=Get-CadExistingSessions $only {param($progid) [pscustomobject]@{HWND=900}} {param($window) @{process_id=900;executable='acad.exe'}}
if ($spoof.sessions.Count) {throw 'Wrong vendor process accepted'}
class CadMethodSpy {
    static [int]$calls=0
    [void]StartUndoMark() {[CadMethodSpy]::calls++}
    [void]EndUndoMark() {[CadMethodSpy]::calls++}
    [int]GetVariable([string]$name) {return 4}
    [object]HandleToObject([string]$handle) {return $null}
    [void]AddLine() {[CadMethodSpy]::calls++}
}
$document=[CadMethodSpy]::new();$document | Add-Member NoteProperty ModelSpace ([CadMethodSpy]::new())
$unsupported=$false
try {Assert-CadOperation @{} $document 'draw_plan' @{use_active_document=$true;plan=@{entities=@(@{type='line'},@{type='circle'})}}} catch {$unsupported=$_.Exception.Message.StartsWith('CAD_CAPABILITY_UNSUPPORTED|')}
if (!$unsupported -or [CadMethodSpy]::calls -ne 0) {throw 'Missing member did not fail before mutation'}
$caps=Get-CadCapabilities ([pscustomobject]@{Documents=$null}) $document
if ($caps.native_behavior_verified -or !$caps.entity_methods.AddLine -or $caps.entity_methods.AddCircle) {throw 'Invalid API capability claims'}
$readiness=Get-CadMutationReadiness @{} $document
if ($readiness.mutation_ready -or !($readiness.blockers -contains 'READ_ONLY_STATE_UNKNOWN')) {throw 'Unknown read-only state was treated as editable'}
$document | Add-Member NoteProperty ReadOnly $true
$readiness=Get-CadMutationReadiness @{} $document
if ($readiness.mutation_ready -or !($readiness.blockers -contains 'DOCUMENT_READ_ONLY')) {throw 'Read-only document was treated as editable'}
$document.ReadOnly=$false
$readiness=Get-CadMutationReadiness @{} $document
if (!$readiness.mutation_ready -or $readiness.blockers.Count) {throw 'Known writable basic line document was not recognized'}
$document.ReadOnly=$true
$blocked=$false;try {Assert-CadOperation @{} $document 'draw_plan' @{use_active_document=$true;plan=@{entities=@(@{type='line'})}}} catch {$blocked=$_.Exception.Message.StartsWith('CAD_DOCUMENT_NOT_WRITABLE|')}
if (!$blocked -or [CadMethodSpy]::calls -ne 0) {throw 'Read-only native write was not rejected before mutation'}
@{ok=$true;candidates=$candidates.Count;deduplicated_sessions=$found.sessions.Count;ambiguous_rejected=$ambiguous;wrong_process_rejected=($spoof.sessions.Count -eq 0);unsupported_rejected_before_mutation=$unsupported} | ConvertTo-Json -Compress
'''
        completed=subprocess.run([str(PS),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command',code],
            env={**os.environ,'ARCHJIA_TEST_ROOT':str(ROOT)},capture_output=True,timeout=35)
        self.assertEqual(completed.returncode,0,cad._decode_diagnostic(completed.stderr))
        result=json.loads(completed.stdout)
        self.assertTrue(result['ok']);self.assertEqual(result['deduplicated_sessions'],2)

    @unittest.skipUnless(PS.is_file(),'Windows PowerShell required')
    def test_drawing_dependencies_and_new_target_are_checked_before_writes(self):
        # Exercise the production dependency checks and document factory with
        # memory-only objects. The factory is the sole permitted mutation here;
        # no unit/style/entity write may occur for an unsupported NEW target.
        code=r'''
$ErrorActionPreference='Stop'
function Reject($code,$message) {throw ($code+'|'+$message)}
. (Join-Path $env:ARCHJIA_TEST_ROOT 'bridges/cad/vendors.ps1')
class Writes {static [int]$count=0;static [int]$factories=0}
class FullSpace {
    [void]AddLine() {[Writes]::count++}
    [void]AddCircle() {[Writes]::count++}
    [void]AddHatch() {[Writes]::count++}
    [void]AddLightWeightPolyline() {[Writes]::count++}
}
class NoBoundarySpace {
    [void]AddLine() {[Writes]::count++}
    [void]AddHatch() {[Writes]::count++}
}
class Collection {
    [bool]$exists=$true
    [object]Item([string]$name) {if ($this.exists) {return [pscustomobject]@{Name=$name}};return $null}
    [object]Add([string]$name) {[Writes]::count++;return [pscustomobject]@{Name=$name}}
}
class NoCollectionAdd {
    [object]Item([string]$name) {return $null}
}
class Document {
    [bool]$ReadOnly=$false
    [object]$ModelSpace
    [object]$Layers=[Collection]::new()
    [object]$TextStyles=[Collection]::new()
    [void]StartUndoMark() {[Writes]::count++}
    [void]EndUndoMark() {[Writes]::count++}
    [int]GetVariable([string]$name) {return 4}
    [void]SetVariable([string]$name,[int]$value) {[Writes]::count++}
    [object]HandleToObject([string]$handle) {return $null}
    [void]SaveAs([string]$path) {[Writes]::count++}
}
class NoHandleDocument {
    [bool]$ReadOnly=$false
    [object]$ModelSpace=[FullSpace]::new()
    [object]$Layers=[Collection]::new()
    [void]StartUndoMark() {[Writes]::count++}
    [void]EndUndoMark() {[Writes]::count++}
    [int]GetVariable([string]$name) {return 4}
}
class Documents {
    [object]$target
    [object]Add() {[Writes]::factories++;return $this.target}
}
function ExpectCode([scriptblock]$action,[string]$code,[string]$member) {
    $caught=$null;try {& $action | Out-Null} catch {$caught=$_.Exception.Message}
    if (!$caught -or !$caught.StartsWith($code+'|') -or ($member -and !$caught.Contains($member))) {throw ('Expected '+$code+' '+$member+'; got '+$caught)}
    if ([Writes]::count -ne 0) {throw 'Unsupported dependency was detected after a mutation'}
}
$app=[pscustomobject]@{Documents=[Documents]::new()}
$line=@{use_active_document=$true;plan=@{entities=@(@{type='line'})}}
$hatch=@{use_active_document=$true;plan=@{entities=@(@{type='hatch'})}}
$noHandle=[NoHandleDocument]::new()
if (!(Get-CadMutationReadiness $app $noHandle).mutation_ready) {throw 'Basic readiness must remain distinct from whole operation support'}
ExpectCode {Assert-CadOperation $app $noHandle 'draw_plan' $line} 'CAD_CAPABILITY_UNSUPPORTED' 'HandleToObject'
$noBoundary=[Document]::new();$noBoundary.ModelSpace=[NoBoundarySpace]::new()
ExpectCode {Assert-CadOperation $app $noBoundary 'draw_plan' $hatch} 'CAD_CAPABILITY_UNSUPPORTED' 'AddLightWeightPolyline'
$noLayerAdd=[Document]::new();$noLayerAdd.ModelSpace=[FullSpace]::new();$noLayerAdd.Layers=[NoCollectionAdd]::new()
ExpectCode {Assert-CadOperation $app $noLayerAdd 'draw_plan' $line} 'CAD_CAPABILITY_UNSUPPORTED' 'Layers.Add'
$noStyleAdd=[Document]::new();$noStyleAdd.ModelSpace=[FullSpace]::new();$noStyleAdd.TextStyles=[NoCollectionAdd]::new()
$styled=@{use_active_document=$true;plan=@{entities=@(@{type='line'})};drafting_profile=@{text_style=@{name='AJ-Test'}}}
ExpectCode {Assert-CadOperation $app $noStyleAdd 'draw_plan' $styled} 'CAD_CAPABILITY_UNSUPPORTED' 'TextStyles.Add'

$old=[Document]::new();$old.ModelSpace=[FullSpace]::new()
$new=[Document]::new();$new.ModelSpace=[NoBoundarySpace]::new()
$app.Documents.target=$new
$newCircle=@{use_active_document=$false;save_as='unused-test.dwg';plan=@{entities=@(@{type='circle'})}}
Assert-CadOperation $app $old 'draw_plan' $newCircle
ExpectCode {New-CadDrawingTarget $app $newCircle} 'CAD_CAPABILITY_UNSUPPORTED' 'AddCircle'
if ([Writes]::factories -ne 1) {throw 'New target factory was not exercised exactly once'}
$new.ModelSpace=[FullSpace]::new();$new.ReadOnly=$true
ExpectCode {New-CadDrawingTarget $app $newCircle} 'CAD_DOCUMENT_NOT_WRITABLE' 'DOCUMENT_READ_ONLY'
$new.ReadOnly=$false
$new.Layers=[Collection]::new();$new.TextStyles=[Collection]::new()
$accepted=New-CadDrawingTarget $app $newCircle
if (![object]::ReferenceEquals($accepted,$new) -or [Writes]::count -ne 0) {throw 'Supported target was mutated during preflight'}

$oldCaps=Get-CadCapabilities $app $old
$new.ModelSpace=[NoBoundarySpace]::new();$new.ReadOnly=$true
$newCaps=Get-CadCapabilities $app $new
if (!$oldCaps.entity_methods.AddCircle -or $newCaps.entity_methods.AddCircle -or !$newCaps.read_only -or $newCaps.native_behavior_verified) {throw 'Capabilities were reused from the old document or implied native acceptance'}
@{ok=$true;zero_geometry_unit_style_writes=([Writes]::count -eq 0);factory_calls=[Writes]::factories;
    missing_handle_rejected=$true;missing_hatch_boundary_api_rejected=$true;new_target_rechecked=$true;
    per_document_capabilities=$true} | ConvertTo-Json -Compress
'''
        completed=subprocess.run([str(PS),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command',code],
            env={**os.environ,'ARCHJIA_TEST_ROOT':str(ROOT)},capture_output=True,timeout=35)
        self.assertEqual(completed.returncode,0,cad._decode_diagnostic(completed.stderr))
        result=json.loads(completed.stdout)
        self.assertTrue(result['zero_geometry_unit_style_writes'])
        self.assertTrue(result['per_document_capabilities'])
        self.assertEqual(result['factory_calls'],3)

if __name__=='__main__':unittest.main()
