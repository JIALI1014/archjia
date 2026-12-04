"""Selected-object local workbench, driven by the current MCP client."""
import json,uuid
from pathlib import Path
from datetime import datetime,timezone

def tools():
    app={'enum':['sketchup','rhino']};key={'type':'string','minLength':1,'maxLength':160}
    vector={'type':'array','minItems':3,'maxItems':3,'items':{'type':'number','minimum':-1000000,'maximum':1000000}}
    changes={'type':'object','additionalProperties':False,'properties':{'translation_mm':vector,'scale':{'type':'array','minItems':3,'maxItems':3,'items':{'type':'number','minimum':0.01,'maximum':10}},'rotation_z_deg':{'type':'number','minimum':-360,'maximum':360},'color':{'type':'string','pattern':'^#[0-9a-fA-F]{6}$'}},'minProperties':1}
    def item(action,description,props,required,write=True):
        return {'name':'archjia_workbench_'+action,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':{'application':app,**props,**({'confirmed':{'const':True}} if write else {})},'required':['application',*required,*(['confirmed'] if write else [])]},'annotations':{'readOnlyHint':not write,'destructiveHint':action=='apply','openWorldHint':False}}
    return [item('open','Open the native local 3D edit window in the existing SketchUp or Rhino document; no model API call or new model.',{},[]),
      item('status','Read fresh SketchUp or Rhino workbench scope, preview and local pending prompt. Does not call the language model or automatically submit a chat.',{},[],False),
      item('freeze','Freeze the actual selected whole objects and protected model baseline for local SketchUp or Rhino editing; rejects unsupported selection.',{},[]),
      item('preview','Preview bounded SketchUp or Rhino whole-object translation, positive scale, Z rotation or object color without committing geometry.',{'scope_id':key,'changes':changes},['scope_id','changes']),
      item('apply','Apply one unchanged native preview to its frozen SketchUp or Rhino IDs, preserving outside objects. Refuses stale plans and duplicate application.',{'plan_id':key},['plan_id']),
      item('cancel','Remove the current temporary local edit preview without saving or committing model geometry.',{},[])]

def call(name,params,context):
    action=name.removeprefix('archjia_workbench_')
    if action not in ('open','status','freeze','preview','apply','cancel'):raise ValueError('Unknown workbench action')
    application=params['application'];arguments={k:v for k,v in params.items() if k!='application'}
    root=Path(context['root']);folder=root/'jobs/workbench'/uuid.uuid4().hex;folder.mkdir(parents=True,exist_ok=False)
    (folder/'request.json').write_text(json.dumps({'application':application,'action':action,'arguments':arguments,'at':datetime.now(timezone.utc).isoformat()},ensure_ascii=False,indent=2),encoding='utf-8')
    try:
        reply=context['native_call'](application,'workbench_'+action,arguments)
        result=reply.get('result',{})
        out={'ok':reply.get('ok') is True and result.get('ok',True) is not False,'application':application,'result':result,'native_reply':reply,'model_api_called_by_plugin':False,'automatic_replay':False}
    except Exception as error:
        out={'ok':False,'application':application,'code':getattr(error,'code','WORKBENCH_FAILED'),'error':str(error),'automatic_replay':False,'scope':'Refresh the actual native bridge and document. Installation or a stored scope is not a live preview.'}
    out['receipt_path']=str(folder/'report.json')
    (folder/'report.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    return out
