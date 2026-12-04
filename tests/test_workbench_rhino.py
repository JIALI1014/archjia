"""Exercise the actual Rhino workbench logic against isolated native SDK doubles.

No installed Rhino document is opened or changed by these tests.
"""
import copy
import importlib.util
import json
import math
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'bridges'))
SPEC = importlib.util.spec_from_file_location('rhino_local_edit_test', ROOT/'bridges/rhino/workbench.py')
w = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(w)


def crc(value):
    return zlib.crc32(json.dumps(value, sort_keys=True).encode()) & 0xffffffff


class Point:
    def __init__(self, x, y, z): self.X,self.Y,self.Z=x,y,z


class Box:
    def __init__(self, low, high): self.Min,self.Max=Point(*low),Point(*high)


class Matrix:
    def __init__(self, m): self.m=m
    def __mul__(self, other):
        return Matrix([[sum(self.m[i][k]*other.m[k][j] for k in range(4)) for j in range(4)] for i in range(4)])
    @staticmethod
    def Translation(x,y,z):
        return Matrix([[1,0,0,x],[0,1,0,y],[0,0,1,z],[0,0,0,1]])
    @staticmethod
    def Scale(plane,x,y,z):
        c=plane.center
        return Matrix.Translation(c.X,c.Y,c.Z)*Matrix([[x,0,0,0],[0,y,0,0],[0,0,z,0],[0,0,0,1]])*Matrix.Translation(-c.X,-c.Y,-c.Z)
    @staticmethod
    def Rotation(angle,axis,c):
        a,b=math.cos(angle),math.sin(angle)
        return Matrix.Translation(c.X,c.Y,c.Z)*Matrix([[a,-b,0,0],[b,a,0,0],[0,0,1,0],[0,0,0,1]])*Matrix.Translation(-c.X,-c.Y,-c.Z)


class Plane:
    def __init__(self, center, axis): self.center=center


class Geometry:
    IsValid=True
    def __init__(self, x=0): self.points=[[x,0,0],[x+10,20,30]]
    def Duplicate(self): return copy.deepcopy(self)
    def DataCRC(self, value): return crc(self.points)
    def GetBoundingBox(self, accurate):
        return Box([min(p[i] for p in self.points) for i in range(3)],[max(p[i] for p in self.points) for i in range(3)])
    def Transform(self, transform):
        self.points=[[sum(transform.m[i][k]*([*p,1][k]) for k in range(4)) for i in range(3)] for p in self.points]
        return True
    def Dispose(self): pass


class Curve(Geometry): pass
class Mesh(Geometry): pass
class Brep(Geometry): pass
class Extrusion(Geometry):
    def ToBrep(self): return copy.deepcopy(self)
class Instance(Geometry): pass


class Attributes:
    def __init__(self): self.ObjectColor=(0,0,0);self.ColorSource=0
    def Duplicate(self): return copy.deepcopy(self)
    def DataCRC(self,value): return crc([self.ObjectColor,self.ColorSource])
    def Dispose(self): pass


class NativeObject:
    def __init__(self, key, geometry):
        self.Id=key;self.Geometry=geometry;self.Attributes=Attributes()
        self.IsDeleted=False;self.IsLocked=False;self.IsReference=False;self.IsHidden=False;self.sub=[]
    def GetSelectedSubObjects(self): return self.sub


class Component:
    IsDeleted=False
    def __init__(self, key): self.Id=key;self.changed=0
    def DataCRC(self,n): return self.changed


class Objects:
    def __init__(self, rows):
        self.rows={r.Id:r for r in rows};self.selected=[rows[0]];self.writes=0;self.replace_calls=0
        self.fail_replace=None;self.on_replace=None
    def GetObjectList(self, kind): return list(self.rows.values())
    def GetSelectedObjects(self, lights, grips): return self.selected
    def FindId(self,key): return self.rows.get(key)
    def Replace(self,key,geometry):
        self.replace_calls+=1
        if self.fail_replace==self.replace_calls: return False
        self.rows[key].Geometry=geometry.Duplicate();self.writes+=1
        if self.on_replace:self.on_replace(self,key)
        return True
    def ModifyAttributes(self,key,attrs,quiet):
        self.rows[key].Attributes=attrs.Duplicate();self.writes+=1;return True
    def Delete(self,key,quiet): del self.rows[key];self.writes+=1;return True
    def Undelete(self,obj): self.rows[obj.Id]=obj;obj.IsDeleted=False;return True


class Doc:
    def __init__(self):
        self.Objects=Objects([NativeObject('target',Brep()),NativeObject('untouched',Mesh(100))])
        self.RuntimeSerialNumber=7;self.Path='test.3dm';self.ModelUnitSystem='mm'
        self.ModelAbsoluteTolerance=.001;self.ModelAngleToleranceRadians=.001;self.Modified=False
        self.Layers=[Component('layer')];self.Materials=[Component('material')]
        self.Groups=[];self.InstanceDefinitions=[];self.Linetypes=[];self.HatchPatterns=[]
        self.Views=types.SimpleNamespace(Redraw=lambda:None)
        self.undo=[];self.begin=10;self.on_end=None
    def BeginUndoRecord(self,name): self.undo.append(['begin',name]);return self.begin
    def EndUndoRecord(self,record):
        self.undo.append(['end',record])
        if self.on_end:self.on_end(self)


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        w._clear();self.doc=Doc()
        self.sdk=types.SimpleNamespace(RhinoDoc=types.SimpleNamespace(ActiveDoc=self.doc),
          DocObjects=types.SimpleNamespace(ObjectType=types.SimpleNamespace(AnyObject=0),ObjectColorSource=types.SimpleNamespace(ColorFromObject=1)),
          Geometry=types.SimpleNamespace(Curve=Curve,Mesh=Mesh,Brep=Brep,Extrusion=Extrusion,Point3d=Point,Plane=Plane,Vector3d=types.SimpleNamespace(ZAxis=Point(0,0,1)),Transform=Matrix),
          UnitSystem=types.SimpleNamespace(Millimeters='mm'),RhinoMath=types.SimpleNamespace(UnitScale=lambda a,b:1))
        self.sdk_mock=mock.patch.object(w,'_sdk',return_value=self.sdk);self.sdk_mock.start()
        self.preview_mock=mock.patch.object(w,'_show_preview');self.preview_observer=self.preview_mock.start()
        self.maintenance=mock.patch.object(w,'_maintenance_guard');self.maintenance_observer=self.maintenance.start()
        color=types.SimpleNamespace(FromArgb=lambda *args:tuple(args))
        self.system=mock.patch.dict(sys.modules,{'System':types.SimpleNamespace(Drawing=types.SimpleNamespace(Color=color)), 'System.Drawing':types.SimpleNamespace(Color=color)})
        self.system.start()
    def tearDown(self):
        w._clear();self.system.stop();self.preview_mock.stop();self.sdk_mock.stop();self.maintenance.stop()
    def prepare(self,changes=None):
        r=w.handle('workbench_freeze',{'confirmed':True})
        return w.handle('workbench_preview',{'confirmed':True,'scope_id':r['scope_id'],'changes':changes or {'translation_mm':[50,0,0]}})
    def test_preview_is_native_duplicate_only(self):
        before=w._snapshot(self.doc)
        result=self.prepare()
        self.assertEqual(self.doc.Objects.writes,0)
        self.assertEqual(w._snapshot(self.doc),before)
        self.assertIsNotNone(result['plan_id'])
        self.assertEqual(w._state['preview_geometry']['target'].points[0],[50,0,0])
        self.preview_observer.assert_called_once()
    def test_frozen_bounds_are_in_mm_and_do_not_follow_later_selection(self):
        self.sdk.RhinoMath.UnitScale=lambda a,b:1000 if a=='meters' and b=='mm' else 0.001 if a=='mm' and b=='meters' else 1
        self.doc.ModelUnitSystem='meters'
        frozen=w.handle('workbench_freeze',{'confirmed':True})
        self.assertEqual(frozen['bounds_mm'],{'min':[0,0,0],'max':[10000,20000,30000]})
        self.assertEqual(frozen['dimensions_mm'],[10000,20000,30000])
        self.doc.Objects.selected=[self.doc.Objects.rows['untouched']]
        self.assertEqual(w.status(self.doc)['dimensions_mm'],frozen['dimensions_mm'])
    def test_actual_rhino_attribute_api_falls_back_to_archive_serialization(self):
        class Options:
            WriteUserData=False
        class ArchiveAttributes:
            def __init__(self,color):self.color=color;self.user_data_was_included=False
            def ToJSON(self,options):
                self.user_data_was_included=options.WriteUserData
                return json.dumps({'color':self.color,'userdata':'preserved'},sort_keys=True)
        self.sdk.FileIO=types.SimpleNamespace(SerializationOptions=Options)
        a,b=ArchiveAttributes('#AABBCC'),ArchiveAttributes('#000000')
        self.assertTrue(w._stamp(a).startswith('archive-sha256:'))
        self.assertEqual(w._stamp(a),w._stamp(copy.deepcopy(a)))
        self.assertNotEqual(w._stamp(a),w._stamp(b))
        self.assertTrue(a.user_data_was_included)
    def test_apply_preserves_guid_and_every_outside_object(self):
        before=w._snapshot(self.doc);result=self.prepare({'translation_mm':[50,0,0],'color':'#AABBCC'})
        applied=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertTrue(applied['ok'],applied)
        self.assertEqual(self.doc.Objects.FindId('target').Geometry.points[0],[50,0,0])
        self.assertEqual(self.doc.Objects.FindId('target').Attributes.ObjectColor,(170,187,204))
        after=w._snapshot(self.doc)
        self.assertEqual(before['objects']['untouched'],after['objects']['untouched'])
        self.assertEqual(before['context'],after['context'])
        self.assertEqual(self.doc.undo[-1],['end',10])
        writes=self.doc.Objects.writes
        with self.assertRaises(w.WorkbenchError):w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertEqual(writes,self.doc.Objects.writes)
    def test_changed_frozen_model_blocks_before_mutation(self):
        result=self.prepare();self.doc.Objects.rows['untouched'].Geometry.points[0][0]+=1
        with self.assertRaisesRegex(w.WorkbenchError,'changed after freezing'):
            w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertEqual(self.doc.Objects.writes,0)
    def test_changed_document_or_saved_path_requires_new_scope(self):
        result=self.prepare();self.doc.Path='different.3dm'
        with self.assertRaises(w.WorkbenchError):w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertEqual(self.doc.Objects.writes,0)
    def test_failed_second_replace_restores_all_originals(self):
        self.doc.Objects.selected=list(self.doc.Objects.rows.values())
        before=w._snapshot(self.doc);result=self.prepare();self.doc.Objects.fail_replace=2
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertFalse(failed['ok']);self.assertTrue(failed['restored'],failed)
        self.assertEqual(w._snapshot(self.doc),before)
        writes=self.doc.Objects.writes
        with self.assertRaises(w.WorkbenchError):w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertEqual(writes,self.doc.Objects.writes)
    def test_scope_violation_is_detected_and_restored(self):
        before=w._snapshot(self.doc);result=self.prepare()
        def mutate(table,key):
            table.on_replace=None
            table.rows['untouched'].Geometry.points[0][0]+=6
            table.rows['event-object']=NativeObject('event-object',Curve(500))
        self.doc.Objects.on_replace=mutate
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertFalse(failed['ok']);self.assertTrue(failed['restored'],failed)
        self.assertEqual(w._snapshot(self.doc),before)
    def test_unrestorable_shared_table_change_stays_uncertain(self):
        result=self.prepare()
        def mutate(table,key):
            table.on_replace=None;self.doc.Materials[0].changed+=1
        self.doc.Objects.on_replace=mutate
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertEqual(failed['code'],'RECOVERY_INCOMPLETE')
        self.assertTrue(failed['outcome_requires_review'])
    def test_end_undo_observer_cannot_mutate_an_outside_object_undetected(self):
        before=w._snapshot(self.doc);result=self.prepare()
        def observer(doc):
            doc.on_end=None;doc.Objects.rows['untouched'].Geometry.points[0][0]+=100
        self.doc.on_end=observer
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertFalse(failed['ok']);self.assertTrue(failed['restored'],failed)
        self.assertEqual(w._snapshot(self.doc),before)
    def test_attribute_success_flag_does_not_replace_native_readback(self):
        before=w._snapshot(self.doc);result=self.prepare({'color':'#AABBCC'})
        original=self.doc.Objects.ModifyAttributes
        calls=[]
        def ignored(key,attrs,quiet):
            calls.append(key)
            if len(calls)==1:return True
            return original(key,attrs,quiet)
        self.doc.Objects.ModifyAttributes=ignored
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':result['plan_id']})
        self.assertFalse(failed['ok']);self.assertTrue(failed['restored'],failed)
        self.assertEqual(w._snapshot(self.doc),before)
    def test_subobjects_blocks_and_readonly_objects_are_rejected(self):
        for geometry,sub,locked,reference in [(Instance(),[],False,False),(Brep(),[1],False,False),(Brep(),[],True,False),(Brep(),[],False,True)]:
            obj=self.doc.Objects.rows['target'];obj.Geometry=geometry;obj.sub=sub;obj.IsLocked=locked;obj.IsReference=reference
            with self.subTest(case=(type(geometry),sub,locked,reference)),self.assertRaises(w.WorkbenchError):w.freeze(self.doc)
        self.assertEqual(self.doc.Objects.writes,0)
    def test_typed_changes_refuse_code_unknown_fields_and_invalid_numbers(self):
        for value in [{'script':'erase everything'},{'scale':[0,1,1]},{'scale':[True,1,1]},{'translation_mm':[float('nan'),0,0]},{'color':'red'}]:
            with self.subTest(value=value),self.assertRaises(w.WorkbenchError):self.prepare(value)
        self.assertEqual(self.doc.Objects.writes,0)
    def test_cancel_never_writes_and_submit_only_creates_local_inbox(self):
        self.prepare();pending=w.handle('workbench_submit',{'confirmed':True,'prompt':'Please edit these objects'})
        self.assertFalse(pending['pending_request']['automatically_sent_to_chat'])
        self.assertEqual(pending['pending_request']['scope_id'],pending['scope_id'])
        cancelled=w.handle('workbench_cancel',{'confirmed':True})
        self.assertIsNone(cancelled['plan_id']);self.assertEqual(self.doc.Objects.writes,0)
    def test_confirmation_and_undo_record_are_required(self):
        with self.assertRaises(w.WorkbenchError):w.handle('workbench_freeze',{})
        r=self.prepare();self.doc.begin=0
        failed=w.handle('workbench_apply',{'confirmed':True,'plan_id':r['plan_id']})
        self.assertFalse(failed['ok']);self.assertEqual(self.doc.Objects.writes,0)
    def test_native_panel_write_cannot_bypass_maintenance_guard(self):
        r=self.prepare();self.maintenance_observer.side_effect=w.WorkbenchError('PENDING','Maintenance pending')
        with self.assertRaises(w.WorkbenchError):w.apply(self.doc,{'plan_id':r['plan_id']})
        self.assertEqual(self.doc.Objects.writes,0)
    def panel(self, area=None, owner=True):
        """Run actual Eto callbacks with controls/events isolated from the desktop."""
        class Event:
            def __init__(self):self.callbacks=[]
            def __iadd__(self,callback):self.callbacks.append(callback);return self
            def fire(self):
                for callback in self.callbacks:callback(None,None)
        class Control:
            def __init__(self):self.Text=''
        class Form(Control):
            def __init__(self):Control.__init__(self);self.Closed=Event();self.shown=False
            def Show(self):self.shown=True
        class Button(Control):
            items=[]
            def __init__(self):Control.__init__(self);self.Click=Event();self.items.append(self)
        class TextBox(Control):
            items=[]
            def __init__(self):Control.__init__(self);self.items.append(self)
        class TextArea(Control):
            items=[]
            def __init__(self):Control.__init__(self);self.items.append(self)
        class Layout(Control):
            def __init__(self):self.rows=[]
            def AddRow(self,*items):self.rows.append(items)
        class Scrollable(Control):pass
        screen=types.SimpleNamespace(WorkingArea=area or types.SimpleNamespace(X=0,Y=0,Width=1920,Height=1040))
        forms=types.ModuleType('Eto.Forms')
        forms.Form=Form;forms.Button=Button;forms.TextBox=TextBox;forms.TextArea=TextArea
        forms.Label=Control;forms.DynamicLayout=Layout;forms.Scrollable=Scrollable
        forms.Screen=types.SimpleNamespace(PrimaryScreen=screen);forms.WrapMode=types.SimpleNamespace(Word=1)
        drawing=types.ModuleType('Eto.Drawing')
        drawing.Color=types.SimpleNamespace(FromArgb=lambda *values:values)
        drawing.Size=lambda width,height:types.SimpleNamespace(Width=width,Height=height)
        drawing.Point=lambda x,y:types.SimpleNamespace(X=x,Y=y)
        drawing.Padding=lambda value:value
        eto=types.ModuleType('Eto');eto.Forms=forms;eto.Drawing=drawing
        self.sdk.UI=types.SimpleNamespace(RhinoEtoApp=types.SimpleNamespace(MainWindowForDocument=lambda doc:types.SimpleNamespace(Screen=screen) if owner else None))
        self.doc.Name='SDK test document'
        with mock.patch.dict(sys.modules,{'Eto':eto,'Eto.Forms':forms,'Eto.Drawing':drawing}),mock.patch.object(w,'_panel',None):
            w.open_panel(self.doc)
            return types.SimpleNamespace(form=w._panel,inputs=TextBox.items,areas=TextArea.items,
                                         buttons={button.Text:button for button in Button.items},scroll_type=Scrollable)
    def test_panel_changed_inputs_cannot_accept_earlier_preview_without_input_events(self):
        w.freeze(self.doc);panel=self.panel()
        panel.inputs[0].Text='50, 0, 0';panel.buttons['预览变化'].Click.fire()
        prepared=w.status(self.doc)['plan_id'];panel.inputs[0].Text='100, 0, 0'
        panel.buttons['接受并应用'].Click.fire()
        self.assertIn('PANEL_INPUT_CHANGED',panel.areas[0].Text)
        self.assertEqual(self.doc.Objects.writes,0)
        self.assertEqual(w.status(self.doc)['plan_id'],prepared)
        # A new actual preview, rather than a status refresh, authorizes B.
        panel.buttons['预览变化'].Click.fire();panel.buttons['接受并应用'].Click.fire()
        self.assertTrue(w.status(self.doc)['last_result']['applied'])
        self.assertEqual(self.doc.Objects.FindId('target').Geometry.points[0],[100,0,0])
    def test_panel_rejects_different_external_plan_and_consumed_plan(self):
        w.freeze(self.doc);panel=self.panel()
        panel.inputs[0].Text='50, 0, 0';panel.buttons['预览变化'].Click.fire()
        w.preview(self.doc,{'scope_id':w.status(self.doc)['scope_id'],'changes':{'translation_mm':[80,0,0]}})
        panel.buttons['接受并应用'].Click.fire()
        self.assertIn('PANEL_INPUT_CHANGED',panel.areas[0].Text);self.assertEqual(self.doc.Objects.writes,0)
        panel.inputs[0].Text='80, 0, 0';panel.buttons['接受并应用'].Click.fire()
        writes=self.doc.Objects.writes;self.assertGreater(writes,0)
        panel.buttons['接受并应用'].Click.fire()
        self.assertIn('PANEL_PREVIEW_REQUIRED',panel.areas[0].Text);self.assertEqual(self.doc.Objects.writes,writes)
    def test_panel_without_preview_or_with_invalid_parameters_never_writes(self):
        w.freeze(self.doc);panel=self.panel()
        panel.buttons['接受并应用'].Click.fire()
        self.assertIn('PANEL_PREVIEW_REQUIRED',panel.areas[0].Text)
        panel.inputs[0].Text='1, two, 3';panel.buttons['预览变化'].Click.fire()
        self.assertIn('INVALID_CHANGES',panel.areas[0].Text)
        panel.inputs[0].Text='NaN, 0, 0';panel.buttons['预览变化'].Click.fire()
        self.assertIn('INVALID_CHANGES',panel.areas[0].Text)
        self.assertEqual(self.doc.Objects.writes,0)
    def test_short_or_negative_origin_screen_uses_visible_scrollable_panel(self):
        for area,owner in [(types.SimpleNamespace(X=-1280,Y=-100,Width=1280,Height=680),True),
                           (types.SimpleNamespace(X=0,Y=0,Width=360,Height=280),False)]:
            with self.subTest(area=area,owner=owner):
                panel=self.panel(area,owner);form=panel.form
                self.assertTrue(form.shown);self.assertIsInstance(form.Content,panel.scroll_type)
                self.assertTrue(form.Content.ExpandContentWidth)
                # The actual Eto layout receives one full-width control per
                # row, avoiding mixed columns that can hide the accept button.
                self.assertTrue(all(len(row)==1 for row in form.Content.Content.rows))
                controls=[row[0] for row in form.Content.Content.rows]
                self.assertTrue(all(button in controls for button in panel.buttons.values()))
                self.assertGreaterEqual(form.Location.X,area.X);self.assertGreaterEqual(form.Location.Y,area.Y)
                self.assertLessEqual(form.Location.X+form.ClientSize.Width+32,area.X+area.Width)
                self.assertLessEqual(form.Location.Y+form.ClientSize.Height+56,area.Y+area.Height)
                self.assertGreater(form.ClientSize.Height,0)


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_managed_root_is_rejected_without_mutating_any_files(self):
        path=self.root/'managed-slot.json';path.write_text('{}')
        with self.assertRaisesRegex(w.WorkbenchError,'portable projects'):w._maintenance_guard(str(self.root))
        self.assertEqual(path.read_text(),'{}')
    def test_any_relocation_marker_is_not_a_permission_to_write(self):
        folder=self.root/'state/native';folder.mkdir(parents=True)
        path=folder/'relocation-gate.json';path.write_text('{"state":"verified"}')
        with self.assertRaisesRegex(w.WorkbenchError,'relocation'):w._maintenance_guard(str(self.root))
        self.assertEqual(path.read_text(),'{"state":"verified"}')
    def test_source_change_after_loading_requires_reload(self):
        with mock.patch.object(w,'SOURCE_SHA256','0'*64):
            with self.assertRaisesRegex(w.WorkbenchError,'source changed'):w._maintenance_guard(str(self.root))


if __name__=='__main__':unittest.main()
