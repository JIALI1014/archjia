"""Transport invariants verified without loading or modifying a user CAD app."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bridges"))
import python_transport as transport


class NativeTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.token = "a" * 64
        (self.folder/"token").write_text(self.token,encoding="ascii")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1",0))
            self.port = probe.getsockname()[1]
        self.config = dict(protocol=transport.PROTOCOL,token_file=str(self.folder/"token"),script_roots=[str(self.folder)],endpoints=dict(blender=dict(host="127.0.0.1",port=self.port)))
        self.config_path = self.folder/"bridge.json"
        self.config_path.write_text(json.dumps(self.config),encoding="utf-8")
        self.calls=[]
        self.target=dict(process_id=99,document_key="b"*64,path=str(self.folder/"new.blend"))
        def dispatch(method,params,expected):
            self.calls.append((method,threading.current_thread().ident))
            return dict(method=method,document=self.target)
        self.server=transport.BridgeServer(str(self.config_path),"blender",dispatch,lambda:dict(self.target))

    def tearDown(self):
        self.server.stop()
        self.temp.cleanup()

    def request(self,method="get_document_info",**extra):
        return dict(protocol=transport.PROTOCOL,request_id="test_"+os.urandom(12).hex(),token=self.token,method=method,params={},**extra)

    def enqueue(self,request):
        task=self.server.validate(request)
        self.server.pending.put_nowait(task)
        return task

    def test_network_dispatch_is_main_thread_only(self):
        self.server.start()
        received=[]
        def send():
            with socket.create_connection(("127.0.0.1",self.port),timeout=2) as stream:
                stream.sendall((json.dumps(self.request())+"\n").encode())
                received.append(json.loads(stream.makefile("rb").readline()))
        thread=threading.Thread(target=send)
        thread.start()
        deadline=time.time()+3
        while self.server.pending.empty() and time.time()<deadline:
            time.sleep(.01)
        self.assertEqual(self.calls,[])
        self.server.pump()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(received[0]["ok"])
        self.assertEqual(self.calls[0][1],threading.current_thread().ident)

    def test_failed_authentication_never_enters_queue(self):
        request=self.request()
        request["token"]="b"*64
        with self.assertRaises(transport.BridgeError) as caught:
            self.server.validate(request)
        self.assertEqual(caught.exception.code,"AUTH_FAILED")
        self.assertTrue(self.server.pending.empty())
        self.assertEqual(self.server.seen,set())

    def test_failed_ui_notification_keeps_deadline_and_never_executes_late(self):
        self.server.start();received=[]
        def broken_notification():raise RuntimeError('UI dispatcher unavailable')
        self.server.work_available=broken_notification
        def send():
            with socket.create_connection(('127.0.0.1',self.port),timeout=3) as stream:
                stream.sendall((json.dumps(self.request(timeout_seconds=1))+'\n').encode())
                received.append(json.loads(stream.makefile('rb').readline()))
        thread=threading.Thread(target=send);thread.start();thread.join(3)
        self.assertFalse(thread.is_alive());self.assertEqual(received[0]['error']['code'],'EXECUTION_NOT_STARTED')
        self.server.pump();self.assertEqual(self.calls,[])

    def test_legacy_protocol_is_rejected(self):
        request=self.request()
        request["protocol"]="other.bridge/1"
        with self.assertRaises(transport.BridgeError) as caught:
            self.server.validate(request)
        self.assertEqual(caught.exception.code,"PROTOCOL_MISMATCH")

    def test_request_id_is_never_replayed(self):
        request=self.request()
        self.server.validate(request)
        with self.assertRaises(transport.BridgeError) as caught:
            self.server.validate(request)
        self.assertEqual(caught.exception.code,"REQUEST_REPLAY")

    def test_task_id_claim_survives_new_request_and_server_restart(self):
        def request():
            item=self.request('create_box',expected=dict(self.target));item['params']={'confirmed':True,'task_id':'task-persistent-123'};return item
        first=self.enqueue(request());self.server.pump();self.assertTrue(first.response['ok'])
        duplicate=self.enqueue(request());self.server.pump()
        self.assertEqual(duplicate.response['error']['code'],'TASK_ALREADY_ATTEMPTED')
        restarted=transport.BridgeServer(str(self.config_path),'blender',self.server.dispatch,lambda:dict(self.target))
        third=restarted.validate(request());restarted.pending.put_nowait(third);restarted.pump()
        self.assertEqual(third.response['error']['code'],'TASK_ALREADY_ATTEMPTED')
        self.assertEqual(len(self.calls),1)

    def test_expired_queued_write_is_not_executed(self):
        request=self.request("create_box",expected=self.target)
        request["params"]={"confirmed":True}
        task=self.enqueue(request)
        task.deadline=time.time()-1
        self.server.pump()
        self.assertEqual(task.response["error"]["code"],"EXECUTION_NOT_STARTED")
        self.assertEqual(self.calls,[])

    def test_changed_document_rejects_write_before_dispatch(self):
        request=self.request("create_box",expected=dict(self.target))
        request["params"]={"confirmed":True}
        task=self.enqueue(request)
        self.target["document_key"]="c"*64
        self.server.pump()
        self.assertEqual(task.response["error"]["code"],"TARGET_CHANGED")
        self.assertEqual(self.calls,[])

    def test_confirmation_is_not_truthy_integer(self):
        request=self.request("delete_entity",expected=dict(self.target))
        request["params"]={"confirmed":1}
        task=self.enqueue(request)
        self.server.pump()
        self.assertEqual(task.response["error"]["code"],"CONFIRMATION_REQUIRED")
        self.assertEqual(self.calls,[])

    def test_missing_target_is_not_inferred_by_host(self):
        request=self.request("create_box")
        request["params"]={"confirmed":True}
        task=self.enqueue(request)
        self.server.pump()
        self.assertEqual(task.response["error"]["code"],"TARGET_REQUIRED")

    def test_public_rhino_runtime_serial_binding_is_checked(self):
        self.target['document_runtime_serial_number']=123
        request=self.request('run_script',expected=dict(self.target))
        request['params']={'confirmed':True,'expected_document_runtime_serial_number':456}
        task=self.enqueue(request)
        self.server.pump()
        self.assertEqual(task.response['error']['code'],'TARGET_CHANGED')
        self.assertEqual(self.calls,[])

    def test_long_reviewed_script_deadline_preserves_requested_timeout(self):
        request=self.request('run_script',expected=dict(self.target),timeout_seconds=3600)
        request['params']={'confirmed':True,'timeout_seconds':60}
        before=time.time()
        task=self.server.validate(request)
        self.assertGreaterEqual(task.deadline-before,3599)
        self.assertLessEqual(task.deadline-before,3601)

    def test_legacy_parameter_timeout_is_used_if_top_level_is_absent(self):
        request=self.request()
        request['params']={'timeout_seconds':600}
        before=time.time()
        task=self.server.validate(request)
        self.assertGreaterEqual(task.deadline-before,599)
        self.assertLessEqual(task.deadline-before,601)

    def test_invalid_deadline_is_rejected_before_acceptance(self):
        for timeout in (True,0,3601,float('nan'),float('inf')):
            request=self.request(timeout_seconds=timeout)
            with self.assertRaises(transport.BridgeError):self.server.validate(request)
            self.assertNotIn(request['request_id'],self.server.seen)

    def test_ui_pump_rejects_background_thread(self):
        errors=[]
        def run():
            try:self.server.pump()
            except transport.BridgeError as exc:errors.append(exc.code)
        thread=threading.Thread(target=run)
        thread.start();thread.join()
        self.assertEqual(errors,["WRONG_THREAD"])

    def test_idle_accept_polls_readiness_without_exception_loop(self):
        server=transport.BridgeServer(str(self.config_path),'blender',lambda *args:None,lambda:{})
        server.listener=mock.Mock();server.running=True;polls=[]
        def idle(read,write,error,timeout):
            polls.append((read,timeout))
            if len(polls)==5:server.running=False
            return [],[],[]
        with mock.patch.object(transport.select,'select',side_effect=idle):server._accept()
        self.assertEqual(len(polls),5)
        self.assertTrue(all(row==([server.listener],0.5) for row in polls))
        server.listener.accept.assert_not_called()

    def test_host_exception_is_never_success(self):
        def broken(*args):raise SyntaxError("reviewed source fails")
        self.server.dispatch=broken
        task=self.enqueue(self.request())
        self.server.pump()
        self.assertFalse(task.response["ok"])
        self.assertIn("SyntaxError",task.response["error"]["message"])

    def test_invalid_remote_bind_configuration_rejected(self):
        self.config["endpoints"]["blender"]["host"]="0.0.0.0"
        self.config_path.write_text(json.dumps(self.config))
        with self.assertRaises(transport.BridgeError) as caught:
            transport.read_config(str(self.config_path),"blender")
        self.assertEqual(caught.exception.code,"CONFIG_HOST")

    def test_verified_script_requires_current_hash_and_header(self):
        path=self.folder/"checked.py"
        raw=b"# Generated by ArchJIA\nARCHJIA_RESULT = 42\n"
        path.write_bytes(raw)
        args=dict(script_path=str(path),sha256=hashlib.sha256(raw).hexdigest().upper())
        resolved,source,digest=transport.validated_script(args,self.config)
        self.assertEqual(Path(resolved),path.resolve())
        self.assertIn("ARCHJIA_RESULT",source)
        path.write_bytes(raw+b"# changed after review\n")
        with self.assertRaises(transport.BridgeError) as caught:
            transport.validated_script(args,self.config)
        self.assertEqual(caught.exception.code,"SCRIPT_HASH")

    def test_script_outside_project_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            path=Path(outside)/"outside.py"
            raw=b"# Generated by ArchJIA\n"
            path.write_bytes(raw)
            with self.assertRaises(transport.BridgeError) as caught:
                transport.validated_script(dict(script_path=str(path),sha256=hashlib.sha256(raw).hexdigest()),self.config)
            self.assertEqual(caught.exception.code,"SCRIPT_ROOT")

    def test_reparse_escape_is_resolved_before_root_check(self):
        if os.name!="nt":self.skipTest("Windows junction acceptance")
        import subprocess
        with tempfile.TemporaryDirectory() as outside:
            target=Path(outside)/"outside.py"
            raw=b"# Generated by ArchJIA\n"
            target.write_bytes(raw)
            junction=self.folder/"escape"
            # Creating/removing this directory junction does not touch its target.
            ps="New-Item -ItemType Junction -Path '"+str(junction).replace("'","''")+"' -Target '"+outside.replace("'","''")+"' | Out-Null"
            result=subprocess.run(["powershell.exe","-NoProfile","-Command",ps],capture_output=True)
            if result.returncode:self.skipTest("junction unavailable")
            try:
                with self.assertRaises(transport.BridgeError) as caught:
                    transport.validated_script(dict(script_path=str(junction/"outside.py"),sha256=hashlib.sha256(raw).hexdigest()),self.config)
                self.assertEqual(caught.exception.code,"SCRIPT_ROOT")
            finally:os.rmdir(junction)

    def test_dimension_validation_rejects_nonfinite_and_nonpositive(self):
        for value in ([1,float("nan"),3],[1,float("inf"),3],[1,0,3],[1,True,3]):
            with self.assertRaises(transport.BridgeError):transport.vector3(value,"size",True)

    def test_stop_finishes_pending_requests_without_dispatch(self):
        task=self.enqueue(self.request())
        self.server.stop()
        self.assertTrue(task.event.is_set())
        self.assertEqual(task.response["error"]["code"],"BRIDGE_STOPPED")
        self.assertEqual(self.calls,[])


class NativeHostSourceTests(unittest.TestCase):
    def test_adapters_import_without_host_sdks_and_do_not_start(self):
        for name in ("rhino","blender"):
            path=ROOT/"bridges"/name/"bridge.py"
            spec=importlib.util.spec_from_file_location("archjia_test_"+name,path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertIsNone(module._server)
            self.assertTrue(callable(module.start))

    def test_revit_project_requires_real_sdk(self):
        project=(ROOT/"bridges/revit/ArchJIA.Revit.csproj").read_text()
        self.assertIn("HOST_SDK_MISSING",project)
        self.assertIn("net8.0-windows",project)
        self.assertIn("Private>false",project)


class HostParityTests(unittest.TestCase):
    def model(self):
        return {'schema_version':'1.0','units':'mm','project':{'id':'test'},'site':{'boundary':[[-100,-100],[1100,-100],[1100,1100],[-100,1100]]},
            'storeys':[{'id':'ground','z_mm':0,'height_mm':3000,'slabs':[{'id':'slab','polygon':[[0,0],[1000,0],[1000,1000],[0,1000]],'thickness_mm':100}],
            'spaces':[{'id':'room','polygon':[[0,0],[500,0],[500,500],[0,500]]}],
            'walls':[{'id':'wall','axis':[[0,0],[1000,0]],'thickness_mm':200,'height_mm':3000}],
            'openings':[{'id':'door','type':'door','host_wall_id':'wall','offset_mm':100,'width_mm':200,'sill_mm':0,'height_mm':2100},
                        {'id':'window','type':'window','host_wall_id':'wall','offset_mm':600,'width_mm':200,'sill_mm':1000,'height_mm':1000}],
            'columns':[{'id':'column','center':[500,500],'width_mm':200,'depth_mm':200,'height_mm':3000}],
            'beams':[{'id':'beam','axis':[[0,0],[1000,0]],'width_mm':200,'depth_mm':300,'base_offset_mm':2700}]}]}

    def test_semantic_wall_volume_excludes_real_door_and_window_voids(self):
        from blender.semantic import compile_model
        plan=compile_model(self.model());volume=0
        for item in plan:
            if item['role']!='wall':continue
            p=item['polygon_mm'];area=abs(sum(p[i][0]*p[(i+1)%len(p)][1]-p[(i+1)%len(p)][0]*p[i][1] for i in range(len(p)))/2)
            volume+=area*item['height_mm']
        self.assertAlmostEqual(volume,1000*200*3000-200*200*2100-200*200*1000)
        self.assertEqual(set(x['role'] for x in plan),{'site','wall','slab','space','door','window','column','beam'})

    def test_prism_mesh_has_closed_edge_incidence_at_nonmetre_scene_scale(self):
        from blender.semantic import compile_model,mesh
        from collections import Counter
        for item in compile_model(self.model()):
            vertices,faces=mesh(item,0.01)
            edges=Counter(tuple(sorted((face[i],face[(i+1)%len(face)]))) for face in faces for i in range(len(face)))
            self.assertTrue(all(count==2 for count in edges.values()))
            self.assertAlmostEqual(max(v[2] for v in vertices)-min(v[2] for v in vertices),item['height_mm']*0.01)

    def test_semantic_invalid_geometry_rejected_before_sdk(self):
        import copy
        from blender.semantic import compile_model
        models=[]
        m=self.model();m['storeys'][0]['openings'][0]['width_mm']=2000;models.append(m)
        m=self.model();m['storeys'][0]['openings'][1]['offset_mm']=150;models.append(m)
        m=self.model();m['storeys'][0]['walls'][0]['id']='ground';models.append(m)
        m=self.model();m['storeys'][0]['slabs'][0]['polygon']=[[0,0],[1000,1000],[0,1000],[1000,0]];models.append(m)
        m=self.model();m['storeys'][0]['walls'][0]['height_mm']=float('nan');models.append(m)
        for m in models:
            with self.assertRaises(ValueError):compile_model(m)

    def test_rhino_project_audit_filters_and_reports_metadata_issues(self):
        path=ROOT/'bridges/rhino/bridge.py';spec=importlib.util.spec_from_file_location('rhino_parity_qa',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        def obj(i,project,name,valid=True,role='wall'):
            values={'ArchJIA.ProjectId':project,'ArchJIA.Role':role}
            return SimpleNamespace(Id=i,Attributes=SimpleNamespace(Name=name,GetUserString=lambda k:values.get(k),LayerIndex=0),Geometry=SimpleNamespace(IsValid=valid))
        doc=SimpleNamespace(Name='private',ModelUnitSystem='Millimeters',ModelAbsoluteTolerance=.01,Layers=[SimpleNamespace(Name='Default')])
        report=module.audit_objects(doc,[obj('1','p','shared'),obj('2','p','shared',False),obj('3','q','outside'),obj('4','','foreign')],{'project_id':'p'})
        self.assertEqual(report['status'],'ERROR');self.assertEqual(report['counts']['managed_in_scope'],2)
        self.assertEqual(report['issues']['invalid_geometry_ids'],['2'])
        self.assertEqual(report['issues']['unmanaged_object_ids'],['4'])
        self.assertEqual(report['issues']['duplicate_names'][0]['object_ids'],['1','2'])
        self.assertEqual(report['counts']['invalid_geometry'],1)

    def test_blender_live_semantics_reject_unhandled_courtyard_before_sdk(self):
        from blender.semantic import compile_model
        m=self.model();m['storeys'][0]['slabs'][0]['holes']=[[[10,10],[10,20],[20,20],[20,10]]]
        with self.assertRaisesRegex(ValueError,'offline architecture Blender target'):compile_model(m)

    def test_blender_unfilled_opening_has_real_void_without_insert(self):
        from blender.semantic import compile_model
        m=self.model();m['storeys'][0]['openings'][0]['type']='opening'
        plan=compile_model(m)
        self.assertFalse(any(x['id']==m['storeys'][0]['openings'][0]['id'] for x in plan))
        self.assertTrue(any(x['role']=='wall' for x in plan))

    def test_rhino_unsaved_document_allows_bound_native_edit_readiness(self):
        path=ROOT/'bridges/rhino/bridge.py';spec=importlib.util.spec_from_file_location('rhino_unsaved_readiness',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        doc=SimpleNamespace(RuntimeSerialNumber=23,Path='',Name='Untitled',Modified=False,ModelUnitSystem='Millimeters',Objects=SimpleNamespace(Count=0,GetObjectList=lambda kind:[]))
        sdk=SimpleNamespace(DocObjects=SimpleNamespace(ObjectType=SimpleNamespace(AnyObject=0)))
        with mock.patch.object(module,'_doc',return_value=doc),mock.patch.object(module,'_sdk',return_value=sdk):status=module.identity()
        self.assertTrue(status['mutation_ready']);self.assertFalse(status['script_execution_ready'])
        self.assertEqual(status['script_execution_blocker'],'SAVED_DOCUMENT_REQUIRED')

    def test_rhino_count_excludes_deleted_undo_entries(self):
        path=ROOT/'bridges/rhino/bridge.py';spec=importlib.util.spec_from_file_location('rhino_live_count',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        doc=SimpleNamespace(RuntimeSerialNumber=23,Path='',Name='Untitled',Modified=True,ModelUnitSystem='Millimeters',
            Objects=SimpleNamespace(Count=2,GetObjectList=lambda kind:[SimpleNamespace(IsDeleted=False),SimpleNamespace(IsDeleted=True)]))
        sdk=SimpleNamespace(DocObjects=SimpleNamespace(ObjectType=SimpleNamespace(AnyObject=0)))
        with mock.patch.object(module,'_doc',return_value=doc),mock.patch.object(module,'_sdk',return_value=sdk):status=module.identity()
        self.assertEqual(status['top_level_entity_count'],1)

    def test_rhino_capture_fits_landscape_and_portrait_without_cropping(self):
        path=ROOT/'bridges/rhino/bridge.py';spec=importlib.util.spec_from_file_location('rhino_capture_fit',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        self.assertEqual(module._capture_fit(1000,750,1920,1080),(1000,562,0,94))
        self.assertEqual(module._capture_fit(1000,750,800,1600),(375,750,312,0))
        self.assertEqual(module._capture_fit(1000,750,1000,750),(1000,750,0,0))
        with self.assertRaises(transport.BridgeError):module._capture_fit(1000,750,0,750)

    def test_blender_save_default_is_copy_and_preserves_active_file(self):
        path=ROOT/'bridges/blender/bridge.py';spec=importlib.util.spec_from_file_location('blender_parity_save',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)/'new.blend';calls=[]
            def save(**kwargs):calls.append(kwargs);output.write_bytes(b'BLENDER-test');return {'FINISHED'}
            bpy=SimpleNamespace(context=SimpleNamespace(scene=object(),mode='OBJECT'),data=SimpleNamespace(filepath='original.blend'),ops=SimpleNamespace(wm=SimpleNamespace(save_as_mainfile=save)))
            with mock.patch.object(module,'_bpy',return_value=bpy):receipt=module.dispatch('save_scene',{'output_path':str(output)})
            self.assertTrue(calls[0]['copy']);self.assertTrue(receipt['copy']);self.assertEqual(receipt['active_path'],'original.blend')

    def test_rhino_export_copies_component_tables_and_disposes_on_failure(self):
        path=ROOT/'bridges/rhino/bridge.py';spec=importlib.util.spec_from_file_location('rhino_export_components',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        # Rhino Layer/Material wrappers do not expose GeometryBase.Duplicate.
        layer=SimpleNamespace(IsDeleted=False);material=SimpleNamespace(IsDeleted=False)
        geometry=SimpleNamespace(Duplicate=mock.Mock(return_value='copied geometry'))
        attrs=SimpleNamespace(Duplicate=mock.Mock(return_value='copied attributes'))
        doc=SimpleNamespace(ModelUnitSystem='Millimeters',Layers=[layer,SimpleNamespace(IsDeleted=True)],
            Materials=[material,SimpleNamespace(IsDeleted=True)],Objects=SimpleNamespace(GetObjectList=lambda kind:[
                SimpleNamespace(IsDeleted=False,Geometry=geometry,Attributes=attrs),SimpleNamespace(IsDeleted=True)]))
        for success in (True,False):
            snapshot=SimpleNamespace(Settings=SimpleNamespace(),AllLayers=SimpleNamespace(Add=mock.Mock()),
                AllMaterials=SimpleNamespace(Add=mock.Mock()),Objects=SimpleNamespace(Add=mock.Mock()),
                Write=mock.Mock(return_value=success),Dispose=mock.Mock())
            sdk=SimpleNamespace(FileIO=SimpleNamespace(File3dm=lambda:snapshot),DocObjects=SimpleNamespace(ObjectType=SimpleNamespace(AnyObject=0)))
            with mock.patch.object(module,'_sdk',return_value=sdk),mock.patch.object(module,'_doc',return_value=doc),mock.patch.object(module,'_path',return_value='private.3dm'),mock.patch.object(module,'_receipt',return_value={'bytes':123}):
                if success:self.assertEqual(module.dispatch('export_document',{}),{'bytes':123})
                else:
                    with self.assertRaises(transport.BridgeError) as caught:module.dispatch('export_document',{})
                    self.assertEqual(caught.exception.code,'EXPORT_FAILED')
            snapshot.AllLayers.Add.assert_called_once_with(layer);snapshot.AllMaterials.Add.assert_called_once_with(material)
            snapshot.Objects.Add.assert_called_once_with('copied geometry','copied attributes')
            snapshot.Dispose.assert_called_once()

    def test_real_installed_revit_2018_sdk_compiles_framework_adapter(self):
        import subprocess
        sdk=Path('F:/Revit 2018');compiler=Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
        if not (sdk/'RevitAPI.dll').is_file() or not compiler.is_file():self.skipTest('Matching local Revit 2018 SDK/compiler unavailable')
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)/'ArchJIA.Revit.dll'
            result=subprocess.run([str(compiler),'/nologo','/target:library','/out:'+str(output),'/reference:'+str(sdk/'RevitAPI.dll'),'/reference:'+str(sdk/'RevitAPIUI.dll'),'/reference:System.Core.dll','/reference:System.Web.Extensions.dll',str(ROOT/'bridges/revit/Bridge.Framework.cs')],capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace'))
            self.assertEqual(output.read_bytes()[:2],b'MZ');self.assertGreater(output.stat().st_size,16000)


if __name__=="__main__":unittest.main()
