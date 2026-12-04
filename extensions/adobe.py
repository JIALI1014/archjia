"""Native Adobe document tools and source-bound graphics reporting jobs."""
from pathlib import Path

def tools():
    path={'type':'string','minLength':1}
    app={'enum':['photoshop','illustrator','indesign']}
    binding={'expected_process_id':{'type':'integer','minimum':1},'expected_document_key':path,'confirmed':{'const':True}}
    def item(name,description,properties,required,write=False):
        return {'name':name,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':properties,'required':required},
          'annotations':{'readOnlyHint':not write,'destructiveHint':write,'openWorldHint':False}}
    return [
      item('archjia_adobe_status','Inspect Windows Photoshop, Illustrator or InDesign registration and attach only to an already running native COM session. Never launches the app.',{'application':app},['application']),
      item('archjia_adobe_read_document','Read the existing Photoshop, Illustrator or InDesign current native document, process identity and document key. No design edits.',{'application':app},['application']),
      item('archjia_adobe_run_script','Execute a reviewed local JSX in the bound current Photoshop, Illustrator or InDesign document using its actual COM scripting API; return native readback and receipts. Script hash is integrity, not a sandbox.',
           {'application':app,'script_path':path,'script_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},**binding},['application','script_path','script_sha256',*binding],True),
      item('archjia_graphics_template','Create a NEW architectural graphics reporting specification for Photoshop layered postproduction, Illustrator vector analysis and InDesign publication. Requires actual assets before native preparation.',{'output_dir':path,'confirmed':{'const':True}},['output_dir','confirmed'],True),
      item('archjia_graphics_plan','Read architectural graphics assets, revision and layout plan for Photoshop, Illustrator and InDesign; no native execution.',{'spec_path':path},['spec_path']),
      item('archjia_graphics_prepare','Prepare reviewed JSX and NEW native/PDF export destinations for Photoshop, Illustrator and InDesign from actual source-bound drawings and renders. Does not execute Adobe apps.',{'spec_path':path,'output_dir':path,'confirmed':{'const':True}},['spec_path','output_dir','confirmed'],True),
      item('archjia_graphics_run_step','Execute one prepared Photoshop, Illustrator or InDesign graphics step in the bound current document after source/revision hashes are rechecked. Preserve attempted outcomes and never automatically replay.',{'job_path':path,'application':app,**binding},['job_path','application',*binding],True),
      item('archjia_graphics_verify','Verify actual graphics exports, PDF parsing, unchanged sources and supplied Adobe native execution receipts. Native file reopening and independent visual/print review remain separate.',{'job_path':path,'receipt_paths':{'type':'array','items':path,'maxItems':3}},['job_path'])]

def call(name,params,context):
    root=Path(context['root'])
    if name.startswith('archjia_adobe_'):
        from core import adobe_bridge
        action=name.removeprefix('archjia_adobe_')
        return getattr(adobe_bridge,action)(root=root,**params)
    from core import graphics_reporting as graphics
    action=name.removeprefix('archjia_graphics_')
    if action=='plan':return graphics.inspect(**params)[1]
    if action=='run_step':return graphics.run_step(root=root,**params)
    return getattr(graphics,action)(**params)
