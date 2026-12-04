# -*- coding: utf-8 -*-
"""ArchJIA RhinoCommon bridge; load from Rhino's Python script command.

Rhino 7 IronPython 2.7 and Rhino 8 Python engines are supported by the source.
This adapter is only live after start() runs in a licensed Rhino process.
"""
from __future__ import absolute_import
import math
import os
import sys
import re
import hashlib
import threading
_BRIDGES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BRIDGES not in sys.path:
    sys.path.insert(0, _BRIDGES)
_had_bytecode_setting = hasattr(sys, 'dont_write_bytecode')
_previous_bytecode_setting = getattr(sys, 'dont_write_bytecode', False)
try:
    sys.dont_write_bytecode = True
    from python_transport import BridgeServer, BridgeError, reject, document_key, validated_script, vector3
finally:
    if _had_bytecode_setting:
        sys.dont_write_bytecode = _previous_bytecode_setting
    else:
        del sys.dont_write_bytecode

_server = None
_idle_handler = None
_ui_timer = None
_ui_dispatcher = None
_workbench_module = None


def _workbench():
    global _workbench_module
    if _workbench_module is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'workbench.py')
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location('archjia_rhino_workbench', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except ImportError:
            import imp
            module = imp.load_source('archjia_rhino_workbench', path)
        _workbench_module = module
    return _workbench_module


def _sdk():
    import Rhino
    return Rhino


def _capture_fit(width,height,source_width,source_height):
    """Fit the native viewport aspect inside the requested canvas, never crop."""
    if source_width<=0 or source_height<=0:
        reject('VIEW_SIZE_REQUIRED','The native viewport has no usable pixel size.')
    scale=min(float(width)/source_width,float(height)/source_height)
    content_width=max(1,min(width,int(round(source_width*scale))))
    content_height=max(1,min(height,int(round(source_height*scale))))
    return content_width,content_height,(width-content_width)//2,(height-content_height)//2


def _doc():
    doc = _sdk().RhinoDoc.ActiveDoc
    if doc is None:
        reject("DOCUMENT_REQUIRED", "Open a Rhino document before using this operation.")
    return doc


def identity():
    doc = _doc()
    serial = int(doc.RuntimeSerialNumber)
    path = doc.Path or ""
    # ObjectTable.Count includes objects retained for Undo. Model counts must
    # describe live geometry, not deleted entries in the native table.
    active_count=sum(1 for obj in doc.Objects.GetObjectList(_sdk().DocObjects.ObjectType.AnyObject) if not obj.IsDeleted)
    return {"application":"rhino", "process_id":os.getpid(),
        "document_key":document_key((os.getpid(), serial, path)),
        "document_runtime_serial":serial, "document_runtime_serial_number":serial, "runtime_serial_number":serial,
        "title":doc.Name or "", "path":path, "modified":bool(doc.Modified),
        "units":str(doc.ModelUnitSystem), "top_level_entity_count":active_count,"object_count_scope":"non-deleted document objects", "mutation_ready":True,
        "script_execution_ready":bool(path),"script_execution_blocker":None if path else 'SAVED_DOCUMENT_REQUIRED'}


def _unit_scale():
    Rhino = _sdk()
    return Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, _doc().ModelUnitSystem)


def _object(params):
    import System
    try:
        object_id = System.Guid(params["object_id"])
    except Exception:
        reject("INVALID_ARGUMENT", "object_id must be a Rhino object GUID.")
    obj = _doc().Objects.FindId(object_id)
    if obj is None or obj.IsDeleted:
        reject("OBJECT_NOT_FOUND", "The requested Rhino object does not exist.")
    if obj.IsLocked or obj.IsReference:
        reject("OBJECT_READ_ONLY", "The requested object is locked or referenced.")
    return obj


def _summary(obj):
    bbox = obj.Geometry.GetBoundingBox(True)
    scale = 1.0 / _unit_scale()
    layer_index=obj.Attributes.LayerIndex
    layer=_doc().Layers[layer_index] if layer_index>=0 else None
    return {"object_id":str(obj.Id), "name":obj.Attributes.Name or "", "type":str(obj.ObjectType),
        "layer":layer.FullPath if layer is not None else None,"material_index":obj.Attributes.MaterialIndex,
        "is_valid":bool(obj.Geometry.IsValid),"is_solid":getattr(obj.Geometry,'IsSolid',None),
        "locked":bool(obj.IsLocked),"hidden":bool(obj.IsHidden),
        "bounds_mm":{"min":[bbox.Min.X*scale,bbox.Min.Y*scale,bbox.Min.Z*scale],
                     "max":[bbox.Max.X*scale,bbox.Max.Y*scale,bbox.Max.Z*scale]}}


def _path(params, extension=None):
    path = params.get("output_path", "")
    if not os.path.isabs(path):
        reject("OUTPUT_PATH", "An absolute output path is required.")
    path = os.path.realpath(path)
    if extension and not path.lower().endswith(extension):
        reject("FORMAT_UNSUPPORTED", "This adapter exports " + extension + " files only.")
    if os.path.exists(path):
        reject("OUTPUT_EXISTS", "Use a new output path; existing files are preserved.")
    if not os.path.isdir(os.path.dirname(path)):
        reject("OUTPUT_DIRECTORY", "The output parent directory must already exist.")
    return path


def _receipt(path):
    with open(path, "rb") as stream:
        digest = hashlib.sha256(stream.read()).hexdigest()
    if not os.path.getsize(path):
        reject("OUTPUT_EMPTY", "The host produced an empty output file.")
    return {"output_path":path, "bytes":os.path.getsize(path), "sha256":digest}


def audit_objects(doc,objects,params):
    """Read-only geometry and project organization QA, with exact GUID evidence."""
    scope=params.get('project_id') or ''
    namespace=params.get('metadata_namespace','ArchJIA')
    if not isinstance(namespace,(type(''),type(u''))) or not namespace or len(namespace)>100:reject('INVALID_ARGUMENT','Invalid metadata namespace')
    counts={};roles={};issues={'invalid_geometry_ids':[],'missing_name_ids':[],'missing_role_ids':[],
        'default_layer_object_ids':[],'unmanaged_object_ids':[],'duplicate_names':[]}
    names={};managed=[]
    for obj in objects:
        attrs=obj.Attributes;project=attrs.GetUserString(namespace+'.ProjectId') or ''
        if not project:issues['unmanaged_object_ids'].append(str(obj.Id));continue
        counts[project]=counts.get(project,0)+1
        if scope and project!=scope:continue
        managed.append(str(obj.Id));role=attrs.GetUserString(namespace+'.Role') or ''
        if role:roles[role]=roles.get(role,0)+1
        else:issues['missing_role_ids'].append(str(obj.Id))
        name=(attrs.Name or '').strip()
        if name:names.setdefault(name,[]).append(str(obj.Id))
        else:issues['missing_name_ids'].append(str(obj.Id))
        if obj.Geometry is None or not obj.Geometry.IsValid:issues['invalid_geometry_ids'].append(str(obj.Id))
        layer=doc.Layers[attrs.LayerIndex] if attrs.LayerIndex>=0 else None
        if layer is None or layer.Name.lower()=='default':issues['default_layer_object_ids'].append(str(obj.Id))
    issues['duplicate_names']=[{'name':name,'object_ids':ids} for name,ids in sorted(names.items()) if len(ids)>1]
    warnings=[]
    if scope and scope not in counts:warnings.append('No project objects match project_id')
    if any(issues.values()):warnings.append('Inspect the reported object IDs before downstream use')
    return {'status':'ERROR' if issues['invalid_geometry_ids'] else 'WARNING' if warnings else 'PASS',
        'scope_project_id':scope or None,'metadata_namespace':namespace,'document':doc.Name or '',
        'model_unit_system':str(doc.ModelUnitSystem),'absolute_tolerance':doc.ModelAbsoluteTolerance,
        'counts':{'all_objects':len(objects),'managed_in_scope':len(managed),'unmanaged_all_projects':len(issues['unmanaged_object_ids']),
            'invalid_geometry':len(issues['invalid_geometry_ids']),'missing_names':len(issues['missing_name_ids']),
            'missing_roles':len(issues['missing_role_ids']),'default_layer_objects':len(issues['default_layer_object_ids']),'duplicate_names':len(issues['duplicate_names'])},
        'project_counts':counts,'role_counts_in_scope':roles,'issues':issues,'warnings':warnings,
        'notice':'Read-only geometry and model-organization QA; no engineering certification.'}


def dispatch(method,params,expected=None):
    if method in ('create_box','transform_object','set_material','delete_object'):
        doc=_doc();record=doc.BeginUndoRecord('ArchJIA '+method)
        try:return _dispatch(method,params,expected)
        finally:
            if record:doc.EndUndoRecord(record)
    return _dispatch(method,params,expected)


def _dispatch(method, params, expected=None):
    Rhino = _sdk()
    doc = _doc()
    if method.startswith('workbench_'):
        workbench = _workbench()
        try:
            return workbench.handle(method, params)
        except workbench.WorkbenchError as error:
            reject(error.code, str(error))
    if method in ("bridge_status", "get_document_info", "get_scene_info"):
        info = identity()
        info.update({"protocol":"archjia.bridge/1", "version":"0.3.4", "host_version":str(Rhino.RhinoApp.Version),
            "ui_dispatch":"RhinoApp.InvokeOnUiThread",
            "connected":True, "document_read":True, "supported_methods":["bridge_status","get_document_info","get_scene_info","get_selection","audit_model","create_box","transform_object","set_material","delete_object","export_document","capture_view","run_script","workbench_open","workbench_status","workbench_freeze","workbench_preview","workbench_apply","workbench_cancel","workbench_submit","workbench_canvas_open"]})
        return info
    if method == "get_selection":
        return {"process_id":os.getpid(), "objects":[_summary(obj) for obj in doc.Objects.GetSelectedObjects(False, False)]}
    if method == "audit_model":
        objects = list(doc.Objects.GetObjectList(Rhino.DocObjects.ObjectType.AnyObject))
        return audit_objects(doc,objects,params)
    if method=='run_script' and not doc.Path:
        reject("SAVED_DOCUMENT_REQUIRED", "Save the intended Rhino document before issuing a native write.")
    if method == "create_box":
        import System
        p = [x * _unit_scale() for x in vector3(params.get("position_mm"), "position_mm")]
        d = [x * _unit_scale() for x in vector3(params.get("dimensions_mm"), "dimensions_mm", True)]
        box = Rhino.Geometry.BoundingBox(Rhino.Geometry.Point3d(*p), Rhino.Geometry.Point3d(*[p[i]+d[i] for i in range(3)]))
        attributes = Rhino.DocObjects.ObjectAttributes()
        attributes.Name = params.get("name", "ArchJIA box")
        layer_name = params.get("layer")
        if layer_name:
            layer_index = doc.Layers.FindByFullPath(layer_name, -1)
            if layer_index < 0:
                layer = Rhino.DocObjects.Layer()
                layer.Name = layer_name
                layer_index = doc.Layers.Add(layer)
            if layer_index < 0:
                reject("LAYER_FAILED", "Rhino did not create the requested layer.")
            attributes.LayerIndex = layer_index
        object_id = doc.Objects.AddBrep(Rhino.Geometry.Brep.CreateFromBox(box), attributes)
        if object_id == System.Guid.Empty:
            reject("CREATE_FAILED", "Rhino rejected the box geometry.")
        doc.Views.Redraw()
        return _summary(doc.Objects.FindId(object_id))
    if method == "transform_object":
        import System
        obj = _object(params)
        center = obj.Geometry.GetBoundingBox(True).Center
        transform = Rhino.Geometry.Transform.Identity
        if "scale" in params:
            scale = vector3(params["scale"], "scale", True)
            plane = Rhino.Geometry.Plane(center, Rhino.Geometry.Vector3d.ZAxis)
            transform = Rhino.Geometry.Transform.Scale(plane, *scale) * transform
        if "rotation_deg" in params:
            angles = vector3(params["rotation_deg"], "rotation_deg")
            axes = (Rhino.Geometry.Vector3d.XAxis, Rhino.Geometry.Vector3d.YAxis, Rhino.Geometry.Vector3d.ZAxis)
            for axis, angle in zip(axes, angles):
                transform = Rhino.Geometry.Transform.Rotation(math.radians(angle), axis, center) * transform
        if "translation_mm" in params:
            translation = [x * _unit_scale() for x in vector3(params["translation_mm"], "translation_mm")]
            transform = Rhino.Geometry.Transform.Translation(*translation) * transform
        object_id = doc.Objects.Transform(obj.Id, transform, True)
        if object_id == System.Guid.Empty:
            reject("TRANSFORM_FAILED", "Rhino rejected the transform.")
        doc.Views.Redraw()
        return _summary(doc.Objects.FindId(object_id))
    if method == "set_material":
        import System.Drawing
        obj = _object(params)
        color = params.get("color", "")
        if not re.match(r"^#[0-9a-fA-F]{6}$", color):
            reject("INVALID_ARGUMENT", "color must be #RRGGBB.")
        opacity = float(params.get("opacity", 1.0))
        if not 0 <= opacity <= 1:
            reject("INVALID_ARGUMENT", "opacity must be between zero and one.")
        material = Rhino.DocObjects.Material()
        material.Name = params["material_name"]
        material.DiffuseColor = System.Drawing.Color.FromArgb(int(color[1:3],16),int(color[3:5],16),int(color[5:7],16))
        material.Transparency = 1.0 - opacity
        index = doc.Materials.Add(material)
        if index < 0:
            reject("MATERIAL_FAILED", "Rhino rejected the material.")
        attrs = obj.Attributes.Duplicate()
        attrs.MaterialIndex = index
        attrs.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
        if not doc.Objects.ModifyAttributes(obj.Id, attrs, True):
            reject("MATERIAL_FAILED", "Rhino rejected the material assignment.")
        doc.Views.Redraw()
        return {"object_id":str(obj.Id), "material_index":index, "material_name":material.Name}
    if method == "delete_object":
        obj = _object(params)
        object_id = str(obj.Id)
        if not doc.Objects.Delete(obj.Id, True):
            reject("DELETE_FAILED", "Rhino did not delete the object.")
        doc.Views.Redraw()
        return {"deleted_object_id":object_id}
    if method == "export_document":
        path = _path(params, ".3dm")
        snapshot = Rhino.FileIO.File3dm()
        try:
            snapshot.Settings.ModelUnitSystem = doc.ModelUnitSystem
            # File3dm component tables copy components on Add. Layer does not
            # provide GeometryBase.Duplicate in supported Rhino 8.0 builds.
            for layer in doc.Layers:
                if not layer.IsDeleted:
                    snapshot.AllLayers.Add(layer)
            for material in doc.Materials:
                if not material.IsDeleted:
                    snapshot.AllMaterials.Add(material)
            for obj in doc.Objects.GetObjectList(Rhino.DocObjects.ObjectType.AnyObject):
                if not obj.IsDeleted:
                    snapshot.Objects.Add(obj.Geometry.Duplicate(), obj.Attributes.Duplicate())
            if not snapshot.Write(path, 7):
                reject("EXPORT_FAILED", "Rhino did not write the 3DM snapshot.")
        finally:
            snapshot.Dispose()
        return _receipt(path)
    if method == "capture_view":
        path = _path(params, ".png")
        direction = params.get("view", "current")
        if direction not in ('current','front','right','top','axon'):reject('INVALID_ARGUMENT','Unknown capture view')
        width, height = params.get("width", 1600), params.get("height", 1000)
        if not (isinstance(width,int) and isinstance(height,int) and 320 <= width <= 4096 and 320 <= height <= 4096):
            reject("INVALID_ARGUMENT", "Capture dimensions must be integers from 320 to 4096.")
        import System.Drawing.Imaging
        active=doc.Views.ActiveView
        if active is None:reject('VIEW_REQUIRED','Rhino has no active view')
        saved=Rhino.DocObjects.ViewInfo(active.ActiveViewport)
        capture = Rhino.Display.ViewCapture()
        capture.ScaleScreenItems = False
        bitmap=None;canvas=None;graphics=None
        try:
            if direction!='current':
                target={'front':'Front','right':'Right','top':'Top','axon':'Axon'}[direction]
                index=next((i for i,view in enumerate(doc.NamedViews) if view.Name.lower()==target.lower()),-1)
                if index<0 or not doc.NamedViews.Restore(index,active.ActiveViewport):reject('NAMED_VIEW_MISSING','Create the requested native named view first: '+target)
                active.Redraw()
            size=active.ActiveViewport.Size
            cw,ch,x,y=_capture_fit(width,height,size.Width,size.Height)
            capture.Width,capture.Height=cw,ch
            bitmap=capture.CaptureToBitmap(active)
            if bitmap is None:reject('CAPTURE_FAILED','Rhino could not capture the viewport')
            canvas=System.Drawing.Bitmap(width,height)
            graphics=System.Drawing.Graphics.FromImage(canvas)
            graphics.Clear(bitmap.GetPixel(0,0))
            graphics.DrawImageUnscaled(bitmap,x,y)
            canvas.Save(path, System.Drawing.Imaging.ImageFormat.Png)
        finally:
            if graphics is not None:graphics.Dispose()
            if canvas is not None:canvas.Dispose()
            if bitmap is not None:bitmap.Dispose()
            if direction!='current':
                if not active.ActiveViewport.SetViewProjection(saved.Viewport,False):reject('CAMERA_RESTORE_FAILED','The camera could not be restored; inspect the active view')
                active.ActiveViewport.Name=saved.Name
                active.Redraw()
            saved.Dispose()
        return dict(_receipt(path),view=direction,camera_restored=True,width=width,height=height,
                    aspect_preserved=True,content_rect={'x':x,'y':y,'width':cw,'height':ch},
                    native_viewport_size={'width':size.Width,'height':size.Height})
    if method == "run_script":
        serial = params.get("expected_document_runtime_serial_number")
        if serial is not None and serial != int(doc.RuntimeSerialNumber):
            reject("TARGET_CHANGED", "Rhino runtime serial number changed.")
        path, source, digest = validated_script(params, _server.config)
        namespace = {"__name__":"__archjia_reviewed_script__", "__file__":path, "Rhino":Rhino, "doc":doc}
        record = doc.BeginUndoRecord("ArchJIA reviewed script")
        try:
            code = compile(source, path, "exec")
            eval(code, namespace, namespace)
        finally:
            if record:
                doc.EndUndoRecord(record)
        doc.Views.Redraw()
        return {"executed":True, "sha256":digest, "result":namespace.get("ARCHJIA_RESULT", namespace.get("result")), "document":identity()}
    reject("METHOD_UNSUPPORTED", "This Rhino method is not implemented by the native adapter.")


def start(config_path):
    global _server, _idle_handler, _ui_timer, _ui_dispatcher
    if _server is not None and _server.running:
        return {"started":False, "already_running":True, "document":identity()}
    Rhino = _sdk()
    server = BridgeServer(config_path, "rhino", dispatch, identity)
    # Fail before exposing a listener if there is no usable document.
    current_document = identity()
    # A script's temporary UI dispatcher may stop after the script completes.
    # Incoming TCP work wakes ONE background notifier, which only posts a
    # retained delegate through Rhino's official main-thread marshal API.
    # No periodic Python UI timer, nested message loop or SDK call runs on it.
    wake=threading.Event();gate=threading.Lock()
    state={'captured':False,'pumping':False,'scheduled':False,'closed':False,
           'last_error':None,'wake':wake,'gate':gate,'worker':None,'delegate':None}
    def log_error(error):
        message=type(error).__name__+': '+str(error)
        if message==state['last_error']:return
        state['last_error']=message
        try:
            import json
            folder=os.path.join(os.path.dirname(server.config['token_file']),'diagnostics')
            if not os.path.isdir(folder):os.makedirs(folder)
            with open(os.path.join(folder,'rhino-events.jsonl'),'ab') as log:
                log.write((json.dumps({'pid':os.getpid(),'error':message})+'\n').encode('utf-8'))
        except Exception:pass
    def on_ui():
        # Set the reentrancy guard before imports, thread queries or any SDK.
        with gate:
            if state['closed'] or not server.running:return
            if state['pumping']:return
            state['pumping']=True
        try:
            if not state['captured']:
                server.main_thread_id=threading.current_thread().ident
                state['captured']=True
            server.pump(limit=8)
        except BaseException as error:
            log_error(error)
        finally:
            with gate:
                state['pumping']=False;state['scheduled']=False
            if server.running and not server.pending.empty():wake.set()
    def notifier():
        while server.running and not state['closed']:
            wake.wait(0.5);wake.clear()
            if not server.running or state['closed']:break
            if server.pending.empty():continue
            with gate:
                if state['scheduled'] or state['pumping']:continue
                state['scheduled']=True
            try:
                Rhino.RhinoApp.InvokeOnUiThread(state['delegate'])
            except BaseException as error:
                with gate:state['scheduled']=False
                log_error(error)
                # Existing tasks retain their deadlines. No automatic SDK
                # replay; a future notification may only drain uncancelled work.
    try:
        import System
        state['delegate']=System.Action(on_ui)
        server.work_available=wake.set
        server.start()
        worker=threading.Thread(target=notifier,name='ArchJIA-Rhino-UI-wakeup')
        worker.daemon=True;state['worker']=worker;worker.start()
    except BaseException:
        state['closed']=True;server.stop();wake.set()
        raise
    _ui_dispatcher=state
    _idle_handler=None;_ui_timer=None
    _server = server
    return {"started":True, "document":current_document,"ui_dispatch":"RhinoApp.InvokeOnUiThread"}


def stop():
    global _server, _idle_handler, _ui_timer, _ui_dispatcher
    if _ui_dispatcher is not None:
        _ui_dispatcher['closed']=True
        _ui_dispatcher['wake'].set()
    if _ui_timer is not None:
        _ui_timer.Stop()
        if _idle_handler is not None:_ui_timer.Elapsed -= _idle_handler
        _ui_timer.Dispose()
        _ui_timer = None
    if _idle_handler is not None:
        _idle_handler = None
    if _server is not None:
        _server.stop()
        _server = None
    if _ui_dispatcher is not None:
        worker=_ui_dispatcher['worker']
        if worker is not None and worker is not threading.current_thread() and worker.is_alive():worker.join(1.0)
        _ui_dispatcher=None
