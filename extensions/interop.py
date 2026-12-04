"""Offline DXF and IFC/IDS checks using isolated, pinned open-source libraries."""
from pathlib import Path
import json,subprocess,sys,uuid
ROOT=Path(__file__).resolve().parents[1]

def tools():
    path={'type':'string','minLength':1}
    def tool(name,description,props,required,write=False):
        return {'name':name,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':props,'required':required},
            'annotations':{'readOnlyHint':not write,'destructiveHint':False,'openWorldHint':False}}
    return [tool('archjia_dxf_inspect','Read and audit a DXF with ezdxf; report units, layers, entity types and native DXF errors without CAD.',{'dxf_path':path},['dxf_path']),
        tool('archjia_plan_export_dxf','Export a validated ArchJIA plan to a NEW millimeter DXF with real dimensions using ezdxf; read it back and audit.',{'plan_path':path,'output_path':path,'confirmed':{'const':True}},['plan_path','output_path','confirmed'],True),
        tool('archjia_ifc_validate','Run IfcOpenShell schema validation and optional official IfcTester IDS validation locally. This checks data requirements, not building-code certification.',{'ifc_path':path,'ids_path':path},['ifc_path']),
        tool('archjia_ifc_compare','Compare IFC roots by GlobalId, class, names and property sets. This is an information diff, not geometric clash detection.',{'before_path':path,'after_path':path},['before_path','after_path']),
        tool('archjia_coordinate_check','Check project coordination: units, rigid transforms, control points, native/source identifiers, metadata and revision against hash-bound observation files. Refresh native reads separately.',{'exchange_path':path},['exchange_path']),
        tool('archjia_coordinate_example','Create a NEW synthetic five-host coordinate/revision teaching case. Executes numeric checks only; no CAD, SketchUp, Rhino, Blender or Revit operation.',{'output_dir':path,'confirmed':{'const':True}},['output_dir','confirmed'],True),
        tool('archjia_cad_paper_layout_create','Create a NEW millimetre DXF copy with A1/A2/A3/A4 paper layout, locked viewport, exact 1:N scale and a paper calibration bar. Actual PDF plotting requires the host plot device.',{'dxf_path':path,'output_path':path,'layout_name':path,'scale_denominator':{'type':'number','minimum':1,'maximum':1000},'center_mm':{'type':'array','minItems':2,'maxItems':2,'items':{'type':'number'}},'title':path,'paper_format':{'enum':['A1','A2','A3','A4']},'allow_crop':{'type':'boolean'},'confirmed':{'const':True}},['dxf_path','output_path','layout_name','scale_denominator','center_mm','confirmed'],True),
        tool('archjia_cad_paper_layout_check','Read a saved CAD DXF paper layout and measure locked viewport 1:N scale, paper units and plotting parameters.',{'dxf_path':path,'layout_name':path,'scale_denominator':{'type':'number','minimum':1,'maximum':1000}},['dxf_path','layout_name','scale_denominator']),
        tool('archjia_ifc_issue_review','Review IFC coordination issues by GUID: units, placement, spatial container, optional source/revision mapping and tracked elements. Compare earlier issue reports from the same project.',{'ifc_path':path,'revision':path,'required_guids':{'type':'array','maxItems':10000,'items':path,'uniqueItems':True},'require_mapping':{'type':'boolean'},'previous_report_path':path},['ifc_path','revision'])]

def call(name,params,context):
    root=Path(context['root']);folder=root/'jobs/interop'/uuid.uuid4().hex;folder.mkdir(parents=True)
    (folder/'request.json').write_text(json.dumps({'tool':name,'arguments':params},ensure_ascii=False,indent=2),encoding='utf-8')
    if name in ('archjia_coordinate_example','archjia_cad_paper_layout_create') and params.get('confirmed') is not True:
        raise ValueError('confirmed:true is required')
    if name=='archjia_plan_export_dxf':
        from core import plans
        plans.validate(json.loads(Path(params['plan_path']).read_text(encoding='utf-8-sig')))
        if params.get('confirmed') is not True:raise ValueError('confirmed:true is required')
    worker=root/'core/interop_worker.py'
    try:
        result=subprocess.run([str(root/'runtime/python/python.exe'),'-B',str(worker),name],
            input=json.dumps(params,ensure_ascii=False).encode('utf-8'),capture_output=True,timeout=120,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        data=json.loads(result.stdout.decode('utf-8-sig'))
        if result.returncode and data.get('ok') is not False:raise ValueError('Worker failed without a verified result')
    except subprocess.TimeoutExpired:
        data={'ok':False,'code':'INTEROP_TIMEOUT','error':'Offline processing timed out; inspect output artifacts before manually retrying an export'}
    except Exception as exc:data={'ok':False,'code':'INTEROP_FAILED','error':str(exc)}
    report=folder/'report.json';report.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    # The exact findings remain in the report. Keep all warnings and failure
    # counts visible; omit only repetitive entity details from the chat response.
    summary={k:v for k,v in data.items() if k not in ('entities','specifications','added','removed','changed','schema_issues')}
    summary['report_path']=str(report)
    for key in ('schema_issues','specifications','added','removed','changed'):
        if key in data:summary[key+'_count']=len(data[key])
    return summary
