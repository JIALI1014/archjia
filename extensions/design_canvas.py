"""Public MCP tools for a local screenshot canvas and real image-tool handoff."""
from pathlib import Path
from core import design_canvas as canvas

def tools():
    key={'type':'string','pattern':'^[0-9a-f]{32}$'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
    region={'type':'object','additionalProperties':False,'properties':{k:{'type':'integer','minimum':1 if k in ('width','height') else 0,'maximum':8192} for k in ('x','y','width','height')},'required':['x','y','width','height']}
    def item(action,description,props,required,write=True):
        return {'name':'archjia_canvas_'+action,'description':description,'inputSchema':{'type':'object','additionalProperties':False,
            'properties':{**props,**({'confirmed':{'const':True}} if write else {})},'required':[*required,*(['confirmed'] if write else [])]},
            'annotations':{'readOnlyHint':not write,'destructiveHint':False,'openWorldHint':False}}
    return [item('open','Open a separate screenshot-design canvas window in the existing SketchUp or Rhino host. Image edits are handled by the current external MCP client; no hidden model API or geometry write.',
            {'application':{'enum':['sketchup','rhino']},'session_id':key},['application']),
        item('status','Read this project canvas sessions or images/pending image-edit requests. Image paths are supplied only to the current local MCP client; a stored capture is not a live connection.',{'session_id':key},[],False),
        item('request','Queue an edit for an actual canvas image; optional integer-pixel region is cropped for the current image tool. Does not itself generate an image or change a native model.',
            {'session_id':key,'image_id':key,'prompt':{'type':'string','minLength':1,'maxLength':4000},'region':region},['session_id','image_id','prompt']),
        item('claim','Claim one unchanged pending request before invoking a real available image-editing tool; never automatically replay paid/uncertain generation.',
            {'session_id':key,'request_id':key,'request_sha256':sha},['session_id','request_id','request_sha256']),
        item('complete','Register the real saved image-tool result with exact hashes. Regional results are deterministically composited over the preserved original; optional explicit fit_to_region resizes only that crop. No native model write.',
            {'session_id':key,'request_id':key,'request_sha256':sha,'claim_id':key,'result_path':{'type':'string','minLength':1,'maxLength':4096},'result_sha256':sha,'fit_to_region':{'type':'boolean'}},
            ['session_id','request_id','request_sha256','claim_id','result_path','result_sha256']),
        item('close','Close this exact local canvas service while preserving original images, requests and generated results. Does not close the modeling host or its document.',{'session_id':key},['session_id'])]

def call(name,params,context):
    action=name.removeprefix('archjia_canvas_');root=Path(context['root']);ident=params.get('session_id');secret=None
    try:
        if action=='open':
            app=params['application'];ident=ident or canvas.create(root,app)
            _,data=canvas.load(root,ident)
            if data['application']!=app:raise ValueError('Canvas session belongs to another application')
            canvas.start(root,ident);private_url=canvas.private_url(root,ident);secret=canvas.token(root,ident)
            reply=context['native_call'](app,'workbench_canvas_open',{'confirmed':True,'url':private_url})
            if reply.get('ok') is not True or reply.get('result',{}).get('ok',True) is False:raise ValueError('The host did not open the canvas window')
            return {'ok':True,'session_id':ident,'application':app,'native_window_opened':True,'state':canvas.state(root,ident),
                'model_api_called_by_canvas':False,'automatic_chat_submission':False,'native_model_modified':False}
        if action=='status':return canvas.state(root,ident,private=True) if ident else {'ok':True,'sessions':canvas.sessions(root),'current_native_connections_certified':False}
        if action=='request':return canvas.request_edit(root,ident,params['image_id'],params['prompt'],params.get('region'))
        if action=='claim':return canvas.claim(root,ident,params['request_id'],params['request_sha256'])
        if action=='complete':return canvas.complete(root,ident,params['request_id'],params['request_sha256'],params['claim_id'],params['result_path'],params['result_sha256'],params.get('fit_to_region',False))
        if action=='close':return canvas.remote(root,ident,'POST','/api/close',{})
        raise ValueError('Unknown canvas tool')
    except Exception as error:
        message=str(error)
        if secret:message=message.replace(secret,'[redacted]')
        return {'ok':False,'session_id':ident,'code':getattr(error,'code','CANVAS_FAILED'),'error':message[:1500],
            'automatic_replay':False,'model_api_called_by_canvas':False,'native_model_modified':False}
