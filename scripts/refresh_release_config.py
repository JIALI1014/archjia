"""Apply additive optional host schemas without changing existing tools."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
path=ROOT/'core/catalog.json';data=json.loads(path.read_text(encoding='utf-8'))
updates={
 'archjia_blender_generate_model':{'material_map':{'type':'object'}},
 'archjia_blender_create_named_views':{'views':{'type':'array','items':{'type':'string','enum':['front','right','top','axon']},'minItems':1,'maxItems':4,'uniqueItems':True},'collection':{'type':'string'}},
 'archjia_blender_capture_view':{'collection':{'type':'string'}},
 'archjia_blender_export_scene':{'collection':{'type':'string'},'selected_only':{'type':'boolean'}},
 'archjia_blender_save_scene':{'copy':{'type':'boolean','default':True}}
}
found=[]
for tool in data['tools']:
    if tool['name'] in updates:
        tool['inputSchema']['properties'].update(updates[tool['name']]);found.append(tool['name'])
path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'updated':found,'missing':sorted(set(updates)-set(found))}))
