"""Explicit file-engine tools; never substitute for an interactive document."""
def tools():
    path={'type':'string','minLength':1}
    vector=lambda count:{'type':'array','items':{'type':'number'},'minItems':count,'maxItems':count}
    proof={'type':'object','additionalProperties':False,'properties':{'line_mm':vector(4),'color_rgb':{'type':'array','items':{'type':'integer','minimum':0,'maximum':255},'minItems':3,'maxItems':3},'tolerance_mm':{'type':'number','exclusiveMinimum':0,'maximum':0.2}},'required':['line_mm','color_rgb','tolerance_mm']}
    return [{'name':'archjia_cad_file_job_prepare','description':'Prepare a separate reviewed Core Console job from DWG/DXF. New DWG, readback DXF and optional PDF; no current CAD document is used.',
      'inputSchema':{'type':'object','additionalProperties':False,'properties':{'input_path':path,'pdf':{'type':'boolean'},'paper_name':{'type':'string','maxLength':200,'description':'Exact media name supported by the selected DWG To PDF driver; localized names differ.'},
        'plot_mode':{'enum':['fit','fixed'],'description':'Default fit preserves automatic fitting. Fixed requires explicit paper, window and scale.'},'scale_denominator':{'type':'number','minimum':1,'maximum':100000,'description':'50 means 1 paper mm = 50 model mm; a request alone is not physical proof.'},'plot_window_mm':vector(4),'paper_size_mm':vector(2),
        'orientation':{'enum':['landscape','portrait']},'lineweights':{'type':'boolean'},'scale_proof':proof},'required':['input_path']},'annotations':{'readOnlyHint':False,'destructiveHint':False}},
      {'name':'archjia_cad_file_job_run','description':'Run a hash-reviewed new CAD file job using an installed Autodesk-signed Core Console. Does not connect to or edit the interactive CAD document. Never replay after timeout.',
      'inputSchema':{'type':'object','additionalProperties':False,'properties':{'manifest_path':path,'sha256':{'type':'string','pattern':'^[0-9a-fA-F]{64}$'},'executable':path,'confirmed':{'const':True},'timeout':{'type':'integer','minimum':1,'maximum':3600}},'required':['manifest_path','sha256','executable','confirmed']},'annotations':{'readOnlyHint':False,'destructiveHint':True}}]
def call(name,params,context):
    from scripts import cad_file_job
    if name=='archjia_cad_file_job_prepare':return cad_file_job.prepare(root=context['root'],**params)
    if name=='archjia_cad_file_job_run':return cad_file_job.run(root=context['root'],**params)
    raise ValueError('Unknown CAD file tool')
