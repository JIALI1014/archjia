"""ArchJIA Blender adapter; socket IO is separate from main-thread bpy work."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import sys

_BRIDGES = str(Path(__file__).resolve().parents[1])
if _BRIDGES not in sys.path:
    sys.path.insert(0, _BRIDGES)
_had_bytecode_setting = hasattr(sys, 'dont_write_bytecode')
_previous_bytecode_setting = getattr(sys, 'dont_write_bytecode', False)
try:
    # Only owned dependency imports are covered; restore the host's preference.
    sys.dont_write_bytecode = True
    from python_transport import BridgeServer, reject, document_key, validated_script, vector3
    from blender.semantic import compile_model, mesh as prism_mesh
finally:
    if _had_bytecode_setting:
        sys.dont_write_bytecode = _previous_bytecode_setting
    else:
        del sys.dont_write_bytecode

_server = None
_timer = None


def _bpy():
    import bpy
    return bpy


def identity():
    bpy = _bpy()
    scene = bpy.context.scene
    if scene is None:
        reject("DOCUMENT_REQUIRED", "No active Blender scene is available.")
    return {"application":"blender", "process_id":os.getpid(),
        "document_key":document_key((os.getpid(), scene.as_pointer(), bpy.data.filepath)),
        "title":scene.name, "path":bpy.data.filepath, "modified":bool(bpy.data.is_dirty),
        "units":"mm", "scene_units":scene.unit_settings.system,
        "scale_length":float(scene.unit_settings.scale_length), "object_count":len(scene.objects),
        "mutation_ready":bpy.context.mode == "OBJECT"}


def _unit():
    # scale_length metres per Blender coordinate unit.
    value = float(_bpy().context.scene.unit_settings.scale_length)
    if not math.isfinite(value) or value <= 0:
        reject("UNITS_INVALID", "The active scene has an invalid unit scale.")
    return 0.001 / value


def _object(params):
    name = params.get("object_name")
    obj = _bpy().context.scene.objects.get(name) if isinstance(name,str) else None
    if obj is None:
        reject("OBJECT_NOT_FOUND", "No object with that name exists in the active scene.")
    if obj.library is not None or obj.hide_select:
        reject("OBJECT_READ_ONLY", "The object is linked or selection-locked.")
    return obj


def _summary(obj):
    return {"object_name":obj.name, "type":obj.type,
        "location_mm":[float(x)/_unit() for x in obj.location],
        "dimensions_mm":[float(x)/_unit() for x in obj.dimensions],
        "rotation_deg":[math.degrees(x) for x in obj.rotation_euler],
        "scale":[float(x) for x in obj.scale]}


def _output(params, extensions):
    value = params.get("output_path", "")
    if not isinstance(value,str) or not os.path.isabs(value):
        reject("OUTPUT_PATH", "An absolute output path is required.")
    path = Path(value).resolve()
    if path.suffix.lower() not in extensions:
        reject("FORMAT_UNSUPPORTED", "Supported output extensions: " + ", ".join(extensions))
    if not path.parent.is_dir():
        reject("OUTPUT_DIRECTORY", "Create the output directory before exporting.")
    if path.exists() and params.get("overwrite") is not True:
        reject("OUTPUT_EXISTS", "The output exists; choose another path or explicitly allow overwrite.")
    if path.is_dir():
        reject("OUTPUT_PATH", "Output must be a file path.")
    return path


def _receipt(path):
    if not path.is_file() or not path.stat().st_size:
        reject("OUTPUT_MISSING", "Blender did not produce a nonempty output file.")
    return {"output_path":str(path), "bytes":path.stat().st_size,
        "sha256":hashlib.sha256(path.read_bytes()).hexdigest()}


def _create_box(params):
    bpy = _bpy()
    position = vector3(params.get("position_mm"), "position_mm")
    dimensions = vector3(params.get("dimensions_mm"), "dimensions_mm", True)
    name = params.get("name")
    if not isinstance(name,str) or not name:
        reject("INVALID_ARGUMENT", "A nonempty box name is required.")
    # The position is the minimum corner. All geometry is expressed in local
    # millimetres, then converted using the current scene unit scale.
    dx,dy,dz = [x * _unit() for x in dimensions]
    vertices = [(0,0,0),(dx,0,0),(dx,dy,0),(0,dy,0),(0,0,dz),(dx,0,dz),(dx,dy,dz),(0,dy,dz)]
    faces = [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
    mesh = bpy.data.meshes.new(name + " mesh")
    obj = None
    try:
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        collection_name = params.get("collection")
        if collection_name:
            collection = bpy.data.collections.get(collection_name)
            if collection is None:
                collection = bpy.data.collections.new(collection_name)
                bpy.context.scene.collection.children.link(collection)
            elif collection.library is not None:
                reject("COLLECTION_READ_ONLY", "The requested collection is linked.")
            # Do not silently link into a collection outside the current scene.
            if collection.name not in {item.name for item in bpy.context.scene.collection.children_recursive}:
                reject("COLLECTION_OUTSIDE_SCENE", "The collection is not part of the active scene.")
        else:
            collection = bpy.context.scene.collection
        collection.objects.link(obj)
        obj.location = [x * _unit() for x in position]
        bpy.context.view_layer.update()
        return obj
    except BaseException:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise


def _camera(name, direction, collection_name=None, aspect=None):
    bpy = _bpy()
    from mathutils import Vector
    objects = _collection(collection_name).all_objects if collection_name else bpy.context.scene.objects
    points = [obj.matrix_world @ Vector(corner) for obj in objects if obj.type == "MESH" for corner in obj.bound_box]
    if not points:
        reject("EMPTY_SCENE", "The active scene contains no mesh bounds to frame.")
    minimum = Vector([min(p[i] for p in points) for i in range(3)])
    maximum = Vector([max(p[i] for p in points) for i in range(3)])
    center = (minimum + maximum) * 0.5
    size = max((maximum - minimum).length, 0.001)
    directions = {"front":(0,-1,0), "right":(1,0,0), "top":(0,0,1), "axon":(1,-1,1)}
    if direction not in directions:
        reject("INVALID_ARGUMENT", "Unknown camera direction.")
    camera_data = bpy.data.cameras.new(name)
    camera = bpy.data.objects.new(name, camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = center + Vector(directions[direction]).normalized() * size * 2
    rotation = (center-camera.location).to_track_quat("-Z", "Y")
    camera.rotation_euler = rotation.to_euler()
    camera_data.type = "ORTHO"
    if aspect is None:
        render=bpy.context.scene.render
        aspect=float(render.resolution_x*render.pixel_aspect_x)/float(render.resolution_y*render.pixel_aspect_y)
    inverse=rotation.inverted()
    projected=[inverse @ (p-center) for p in points]
    width=max(p.x for p in projected)-min(p.x for p in projected)
    height=max(p.y for p in projected)-min(p.y for p in projected)
    # AUTO sensor fit uses horizontal scale for landscape, vertical for portrait.
    camera_data.ortho_scale = max(width,height*aspect,0.001)*1.1 if aspect>=1 else max(height,width/aspect,0.001)*1.1
    camera_data.clip_start = max(size / 10000, 0.0001)
    camera_data.clip_end = max(size * 10, 100)
    return camera


def _collection(name):
    bpy=_bpy()
    if not isinstance(name,str) or not name:reject('COLLECTION_REQUIRED','A collection name is required')
    collection=bpy.data.collections.get(name)
    active={bpy.context.scene.collection.name}|{c.name for c in bpy.context.scene.collection.children_recursive}
    if collection is None or name not in active:reject('COLLECTION_OUTSIDE_SCENE','Collection is not in the active scene')
    return collection


def _generate_architecture(model,params):
    bpy=_bpy()
    import copy,hashlib,subprocess
    hole_ids={item['id'] for floor in model.get('storeys',[]) for key in ('slabs','spaces') for item in floor.get(key,[]) if item.get('holes')}
    if hole_ids:
        simple=copy.deepcopy(model)
        for floor in simple.get('storeys',[]):
            for key in ('slabs','spaces'):
                for item in floor.get(key,[]):item.pop('holes',None)
        plan=compile_model(simple)
        root=Path(__file__).resolve().parents[2];compiler=root/'scripts/compile_blender_meshes.py';python=root/'runtime/python/python.exe'
        if not compiler.is_file() or not python.is_file():reject('GEOMETRY_COMPILER_REQUIRED','The local ArchJIA geometry compiler and Python runtime are required for polygon holes')
        raw=json.dumps({'model':model,'material_map':params.get('material_map')},ensure_ascii=False,allow_nan=False).encode('utf-8')
        result=subprocess.run([str(python),'-X','utf8','-B',str(compiler)],input=raw,capture_output=True,timeout=60)
        if len(result.stdout)>16*1024*1024:reject('GEOMETRY_LIMIT','Compiled geometry exceeds 16 MiB')
        data=json.loads(result.stdout.decode('utf-8-sig'))
        expected=hashlib.sha256(json.dumps(model,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
        if not data.get('ok') or data.get('source_sha256')!=expected or data.get('vertex_units')!='m':reject('GEOMETRY_COMPILATION_FAILED',data.get('error','Geometry source hash or unit mismatch'))
        meshes={item['id']:item for item in data['meshes'] if item['id'] in hole_ids}
        if set(meshes)!=hole_ids:reject('GEOMETRY_COMPILATION_FAILED','A requested slab or space hole mesh is missing')
        for item in plan:
            if item['id'] in meshes:item['compiled_mesh']=meshes[item['id']];item['color']=meshes[item['id']]['color']
    else:plan=compile_model(model)
    palette=params.get('material_map',{})
    if not isinstance(palette,dict):reject('MATERIAL_MAP','material_map must be an object')
    import re
    colors=[]
    for item in plan:
        entry=palette.get(item['material'],{})
        if not isinstance(entry,dict):reject('MATERIAL_MAP','Material mappings must be objects')
        model_entry=model.get('materials',{}).get(item['material'],model.get('materials',{}).get('default',{}))
        color=item['color'] or entry.get('hex') or entry.get('color') or model_entry.get('color') or model_entry.get('hex') or {'glass':'#A8CBD5','wood':'#BA9064','rc':'#B4B4B4','site':'#C7CEC0'}.get(item['material'],'#DDDDDD')
        if not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color):reject('MATERIAL_MAP','Colors must use #RRGGBB')
        colors.append(color)
    collection=bpy.data.collections.new('ArchJIA '+model['project']['id'])
    created=[];materials={};counts={}
    try:
        bpy.context.scene.collection.children.link(collection)
        collection['ArchJIA.ProjectId']=model['project']['id']
        for item,color in zip(plan,colors):
            if 'compiled_mesh' in item:
                mesh=item['compiled_mesh'];vertices=[[v*1000*_unit() for v in point] for point in mesh['vertices']];faces=mesh['faces']
            else:vertices,faces=prism_mesh(item,_unit())
            data=bpy.data.meshes.new(item['id']+' mesh')
            # Register the object before linking; every failure can remove it.
            obj=bpy.data.objects.new(item['id'],data);created.append(obj)
            data.from_pydata(vertices,[],faces);data.update();collection.objects.link(obj)
            if color not in materials:
                mat=bpy.data.materials.new('ArchJIA '+color);materials[color]=mat
                mat.diffuse_color=tuple(int(color[i:i+2],16)/255 for i in (1,3,5))+(1.0,)
            data.materials.append(materials[color])
            for key,value in [('ProjectId',model['project']['id']),('SourceId',item['id']),('Role',item['role']),('StoreyId',item['storey']),('GeometryKind','closed_mesh')]:obj['ArchJIA.'+key]=str(value)
            counts[item['role']]=counts.get(item['role'],0)+1
        bpy.context.view_layer.update()
        return {'collection':collection.name,'object_count':len(created),'counts':counts,'units':bpy.context.scene.unit_settings.system,
            'scale_length':float(bpy.context.scene.unit_settings.scale_length),'source_units':'mm','geometry_kind':'closed_mesh','preserved_existing_objects':True}
    except BaseException:
        for obj in created:
            data=obj.data;bpy.data.objects.remove(obj,do_unlink=True)
            if data.users==0:bpy.data.meshes.remove(data)
        bpy.data.collections.remove(collection)
        for mat in materials.values():
            if mat.users==0:bpy.data.materials.remove(mat)
        raise


def dispatch(method, params, expected=None):
    bpy = _bpy()
    scene = bpy.context.scene
    if method in ("bridge_status", "get_document_info", "get_scene_info"):
        result = identity()
        result.update({"protocol":"archjia.bridge/1", "version":"0.3.1", "host_version":bpy.app.version_string,
            "connected":True, "document_read":True,
            "supported_methods":["bridge_status","get_document_info","get_scene_info","get_context","get_selection","create_box","transform_entity","set_material","delete_entity","generate_model","create_named_views","capture_view","save_scene","export_scene","run_script"]})
        if method=='get_scene_info':
            result.update({'objects':[_summary(obj) for obj in scene.objects],
                'collections':[c.name for c in scene.collection.children_recursive],'active_camera':scene.camera.name if scene.camera else None})
        return result
    if method == "get_context":
        return {"document":identity(), "mode":bpy.context.mode, "active_object":bpy.context.active_object.name if bpy.context.active_object else None,
            "objects":[_summary(obj) for obj in scene.objects]}
    if method == "get_selection":
        return {"objects":[_summary(obj) for obj in bpy.context.selected_objects]}
    if bpy.context.mode != "OBJECT":
        reject("OBJECT_MODE_REQUIRED", "Finish editing and switch Blender to Object Mode before a native write.")
    if method == "create_box":
        return _summary(_create_box(params))
    if method == "transform_entity":
        from mathutils import Vector
        obj = _object(params)
        translation = vector3(params["translation_mm"], "translation_mm") if "translation_mm" in params else None
        rotation = vector3(params["rotation_deg"], "rotation_deg") if "rotation_deg" in params else None
        scale = vector3(params["scale"], "scale", True) if "scale" in params else None
        if rotation is not None and obj.rotation_mode in ("QUATERNION", "AXIS_ANGLE"):
            reject("ROTATION_MODE_UNSUPPORTED", "Euler rotation mode is required; the existing mode is preserved.")
        if translation is not None:
            obj.location += Vector([x * _unit() for x in translation])
        if rotation is not None:
            for i, value in enumerate(rotation):
                obj.rotation_euler[i] += math.radians(value)
        if scale is not None:
            for i, value in enumerate(scale):
                obj.scale[i] *= value
        bpy.context.view_layer.update()
        return _summary(obj)
    if method == "set_material":
        import re
        obj = _object(params)
        if obj.type != "MESH":
            reject("OBJECT_TYPE_UNSUPPORTED", "Material assignment currently supports mesh objects.")
        color = params.get("color", "")
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            reject("INVALID_ARGUMENT", "color must be #RRGGBB.")
        opacity = float(params.get("opacity", 1))
        if not 0 <= opacity <= 1:
            reject("INVALID_ARGUMENT", "opacity must be between zero and one.")
        material = bpy.data.materials.new(params["material_name"])
        rgba = tuple(int(color[i:i+2],16) / 255 for i in (1,3,5)) + (opacity,)
        material.diffuse_color = rgba
        material.use_nodes = True
        bsdf = material.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Alpha"].default_value = opacity
        # A linked mesh may be shared by objects: keep other objects unchanged.
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        obj.data.materials.clear()
        obj.data.materials.append(material)
        return {"object_name":obj.name, "material_name":material.name}
    if method == "delete_entity":
        obj = _object(params)
        name = obj.name
        bpy.data.objects.remove(obj, do_unlink=True)
        return {"deleted_object_name":name}
    if method == "generate_model":
        model = params.get("model")
        if "model_path" in params:
            if model is not None:
                reject("INVALID_ARGUMENT", "Supply model or model_path, not both.")
            path = Path(params["model_path"])
            if not path.is_absolute() or path.stat().st_size > 8*1024*1024:
                reject("MODEL_PATH", "Supply an absolute model JSON file up to 8 MiB.")
            model = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(model,dict) and model.get('schema_version')=='1.0':
            return _generate_architecture(model,params)
        if not isinstance(model,dict) or model.get("schema_version") != "archjia-boxes/1" or model.get("units") != "mm":
            reject("MODEL_SCHEMA", "Native Blender generation accepts archjia-boxes/1 millimetre boxes only.")
        elements = model.get("elements")
        if not isinstance(elements,list) or not 1 <= len(elements) <= 1000:
            reject("MODEL_SCHEMA", "Supply between one and 1000 box elements.")
        validated = []
        for item in elements:
            if not isinstance(item,dict) or item.get("kind", item.get("type", "box")) != "box":
                reject("MODEL_SCHEMA", "Every element must be a box.")
            position = item.get("position_mm", item.get("origin_mm"))
            dimensions = item.get("dimensions_mm", item.get("size_mm"))
            vector3(position, "position_mm")
            vector3(dimensions, "dimensions_mm", True)
            name = item.get("name", item.get("source_id"))
            if not isinstance(name,str) or not name:
                reject("MODEL_SCHEMA", "Each element needs a name or source_id.")
            angle = item.get("rotation_z_deg", 0)
            if isinstance(angle, bool) or not isinstance(angle,(int,float)) or not math.isfinite(angle):
                reject("MODEL_SCHEMA", "rotation_z_deg must be a finite number.")
            validated.append(dict(name=name, position_mm=position, dimensions_mm=dimensions, collection="ArchJIA " + str(model.get("model_id", "generated")),rotation_z_deg=angle,source_id=item.get("source_id")))
        objects = []
        try:
            for item in validated:
                obj = _create_box(item)
                objects.append(obj)
                obj.rotation_euler.z = math.radians(item["rotation_z_deg"])
                if item["source_id"]:
                    obj["archjia_source_id"] = item["source_id"]
        except BaseException:
            for obj in objects:
                mesh = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
            raise
        return {"created_objects":[_summary(obj) for obj in objects], "schema_version":"archjia-boxes/1"}
    if method == "create_named_views":
        views=params.get('views',['front','right','top','axon'])
        if not isinstance(views,list) or not views or len(views)>4 or len(set(views))!=len(views) or any(v not in ('front','right','top','axon') for v in views):reject('INVALID_ARGUMENT','views must be unique front/right/top/axon directions')
        names = []
        for direction in views:
            names.append(_camera("ArchJIA " + direction, direction,params.get('collection')).name)
        return {"camera_object_names":names, "active_camera_unchanged":True}
    if method == "capture_view":
        path = _output(params, (".png",))
        direction = params.get("view", "current")
        width, height = params.get("width",1600), params.get("height",1000)
        if type(width) is not int or type(height) is not int or not 320 <= width <= 4096 or not 320 <= height <= 4096:
            reject("INVALID_ARGUMENT", "Capture width/height must be integers from 320 to 4096.")
        if direction == "current" and scene.camera is None:
            reject("CAMERA_REQUIRED", "Current view rendering requires an active scene camera.")
        camera = None
        render = scene.render
        original = (scene.camera,render.filepath,render.resolution_x,render.resolution_y,render.resolution_percentage,render.image_settings.file_format)
        try:
            if direction != "current":
                camera = _camera("ArchJIA temporary capture", direction,params.get('collection'),float(width*render.pixel_aspect_x)/float(height*render.pixel_aspect_y))
                scene.camera = camera
            render.filepath,render.resolution_x,render.resolution_y,render.resolution_percentage = str(path),width,height,100
            render.image_settings.file_format = "PNG"
            result = bpy.ops.render.render(write_still=True)
            if "FINISHED" not in result:
                reject("CAPTURE_FAILED", "Blender did not finish rendering.")
            return _receipt(path)
        finally:
            scene.camera,render.filepath,render.resolution_x,render.resolution_y,render.resolution_percentage,render.image_settings.file_format = original
            if camera is not None:
                data = camera.data
                bpy.data.objects.remove(camera,do_unlink=True)
                if data.users == 0:
                    bpy.data.cameras.remove(data)
    if method == "save_scene":
        path = _output(params, (".blend",))
        copy=params.get('copy',True)
        if type(copy) is not bool:reject('INVALID_ARGUMENT','copy must be boolean')
        result = bpy.ops.wm.save_as_mainfile(filepath=str(path),copy=copy,check_existing=False)
        if "FINISHED" not in result:
            reject("SAVE_FAILED", "Blender did not finish saving the scene.")
        return dict(_receipt(path),copy=copy,active_path=bpy.data.filepath)
    if method == "export_scene":
        path = _output(params, ('.blend','.obj','.glb','.gltf','.fbx','.stl'))
        if path.suffix.lower()=='.blend':return dispatch('save_scene',params,expected)
        selected=list(bpy.context.selected_objects);active=bpy.context.view_layer.objects.active
        collection=_collection(params['collection']) if params.get('collection') else None
        use_selection=bool(collection or params.get('selected_only',False))
        # Exporters may create sidecars. An isolated subdirectory prevents overwrites.
        import tempfile,shutil
        temporary=Path(tempfile.mkdtemp(prefix='archjia-export-',dir=str(path.parent)))
        staging=temporary/path.name
        try:
            if collection:
                for obj in selected:obj.select_set(False)
                for obj in collection.all_objects:
                    if obj.name in bpy.context.view_layer.objects:obj.select_set(True)
            suffix=path.suffix.lower()
            if suffix=='.obj':result=bpy.ops.wm.obj_export(filepath=str(staging),export_selected_objects=use_selection,check_existing=False)
            elif suffix=='.stl':result=bpy.ops.wm.stl_export(filepath=str(staging),export_selected_objects=use_selection,check_existing=False)
            elif suffix=='.fbx':result=bpy.ops.export_scene.fbx(filepath=str(staging),use_selection=use_selection,check_existing=False)
            else:result=bpy.ops.export_scene.gltf(filepath=str(staging),export_format='GLB' if suffix=='.glb' else 'GLTF_SEPARATE',use_selection=use_selection,check_existing=False)
            if 'FINISHED' not in result or not staging.is_file():reject('EXPORT_FAILED','Blender did not finish the export')
            files=[p for p in temporary.rglob('*') if p.is_file()]
            for file in files:
                target=path.parent/file.relative_to(temporary)
                if target.exists() and (target!=path or params.get('overwrite') is not True):reject('SIDECAR_EXISTS','An exporter sidecar already exists; choose a fresh directory')
            for file in files:
                target=path.parent/file.relative_to(temporary);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,target)
            return dict(_receipt(path),format=suffix[1:],selected_only=use_selection,outputs=[str(path.parent/p.relative_to(temporary)) for p in files])
        finally:
            for obj in list(bpy.context.selected_objects):obj.select_set(False)
            for obj in selected:obj.select_set(True)
            bpy.context.view_layer.objects.active=active
            shutil.rmtree(temporary)
    if method == "run_script":
        path, source, digest = validated_script(params, _server.config)
        namespace = {"__name__":"__archjia_reviewed_script__", "__file__":path, "bpy":bpy}
        exec(compile(source,path,"exec"), namespace, namespace)
        return {"executed":True,"sha256":digest,"result":namespace.get("ARCHJIA_RESULT", namespace.get("result")),"document":identity()}
    reject("METHOD_UNSUPPORTED", "This Blender method is not implemented by the native adapter.")


def start(config_path):
    global _server, _timer
    if _server is not None and _server.running:
        return {"already_running":True,"document":identity()}
    bpy = _bpy()
    server = BridgeServer(config_path,"blender",dispatch,identity)
    server.start()
    def timer():
        if not server.running:
            return None
        server.pump()
        return 0.05
    _timer,_server = timer,server
    bpy.app.timers.register(timer,first_interval=0.05,persistent=True)
    return {"started":True,"document":identity()}


def stop():
    global _server,_timer
    if _server:
        _server.stop()
    if _timer and _bpy().app.timers.is_registered(_timer):
        _bpy().app.timers.unregister(_timer)
    _server,_timer = None,None
