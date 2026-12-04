"""Bounded local geometry compilation, isolated from Blender's Python ABI."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import architecture as a
if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:raise ValueError('Input exceeds 8 MiB')
        request=json.loads(raw);source=request['model'];model=a.materialize(source,request.get('material_map'))
        result={'ok':True,'schema_version':'archjia-mesh-plan/1','source_sha256':a.digest(source),'vertex_units':'m','meshes':a.blender_meshes(a.prisms(model))}
        output=json.dumps(result,ensure_ascii=False,allow_nan=False)
        if len(output.encode('utf-8'))>16*1024*1024:raise ValueError('Compiled geometry exceeds 16 MiB')
    except Exception as error:result={'ok':False,'error':str(error)};output=json.dumps(result,ensure_ascii=False)
    sys.stdout.reconfigure(encoding='utf-8');print(output);raise SystemExit(int(not result['ok']))
