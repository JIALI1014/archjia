"""Prepare source-bound Adobe design jobs; execute native steps separately."""
import hashlib,json,math,uuid,subprocess,shutil
from pathlib import Path
from core.task_jobs import ordinary

APPS=('photoshop','illustrator','indesign')
ROOT=Path(__file__).resolve().parents[1]

def asset_info(path):
    p=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-I','-B',str(ROOT/'core/graphics_asset_worker.py'),str(path)],
        capture_output=True,text=True,encoding='utf-8',timeout=40,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    result=json.loads(p.stdout)
    if p.returncode or not result.get('ok'):raise ValueError(result.get('error','Asset reader failed'))
    return result

def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def load(path):
    path=ordinary(Path(path).absolute())
    if path.stat().st_size>4*1024*1024:raise ValueError('Specification exceeds 4 MiB')
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError('Duplicate JSON field: '+k)
            out[k]=v
        return out
    return json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=pairs),path

def text(value,limit=2000):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or '\x00' in value:raise ValueError('Use bounded nonblank text')
    return value

def inspect(spec_path):
    original=sha(ordinary(Path(spec_path).absolute()))
    data,path=load(spec_path)
    if not isinstance(data,dict) or set(data)-{'schema_version','revision','title','page_size_mm','font','applications','assets','panels'}:raise ValueError('Unexpected graphics specification fields')
    if data.get('schema_version')!='archjia-graphics/1':raise ValueError('Use archjia-graphics/1')
    for key in ('revision','title'):text(data.get(key),160)
    size=data.get('page_size_mm')
    if not isinstance(size,list) or len(size)!=2 or any(type(n) not in (int,float) or not math.isfinite(n) or not 100<=n<=1200 for n in size):raise ValueError('Use a paper size in millimetres, 100..1200')
    if data.get('font'):text(data['font'],160)
    selected=data.get('applications',list(APPS))
    if not isinstance(selected,list) or not selected or len(set(selected))!=len(selected) or any(a not in APPS for a in selected):raise ValueError('Select unique supported Adobe applications')
    assets=data.get('assets');panels=data.get('panels')
    if not isinstance(assets,list) or len(assets)>40 or not isinstance(panels,list) or not 1<=len(panels)<=20:raise ValueError('Use up to 40 assets and 1..20 panels')
    names=set();records=[];errors=[];warnings=[]
    for row in assets:
        if not isinstance(row,dict) or set(row)-{'id','path','kind','source','scale_note','revision'}:raise ValueError('Unexpected asset fields')
        name=text(row.get('id'),80)
        if name in names:raise ValueError('Duplicate asset ID')
        names.add(name)
        if row.get('kind') not in ('drawing','render','model-view','analysis'):raise ValueError('Select a graphics asset kind')
        text(row.get('source'),1000)
        if row.get('revision')!=data['revision']:raise ValueError('Every asset must use the confirmed revision')
        if row['kind']=='drawing':text(row.get('scale_note'),500)
        asset=Path(text(row.get('path'),2000))
        if not asset.is_absolute():asset=path.parent/asset
        asset=ordinary(asset.absolute())
        if asset.suffix.lower() not in ('.png','.jpg','.jpeg','.pdf'):raise ValueError('Use actual PNG, JPEG or PDF assets')
        if not asset.is_file():errors.append('Missing asset: '+name);continue
        if asset.stat().st_size>256*1024*1024:raise ValueError('Asset exceeds 256 MiB')
        digest=sha(asset);info=asset_info(asset)
        if sha(asset)!=digest:raise ValueError('Asset changed during inspection')
        if asset.suffix.lower()=='.pdf':
            if info['pages']!=1:raise ValueError('Export each CAD sheet to a separate single-page PDF before placing it')
            warnings.append('Photoshop requires a reviewed raster image for PDF asset '+name+'; Illustrator/InDesign can place the PDF directly.')
        records.append({**row,'path':str(asset),'sha256':digest})
    for panel in panels:
        if not isinstance(panel,dict) or set(panel)-{'title','body','asset_id','nodes'}:raise ValueError('Unexpected panel fields')
        text(panel.get('title'),160);text(panel.get('body'),2000)
        if panel.get('asset_id') and panel['asset_id'] not in names:raise ValueError('Unknown panel asset')
        if 'nodes' in panel:
            if not isinstance(panel['nodes'],list) or not 2<=len(panel['nodes'])<=8:raise ValueError('Use 2..8 diagram node labels')
            for node in panel['nodes']:text(node,80)
    if not assets:errors.append('Supply actual drawing, render or model-view assets before preparing native scripts')
    if sha(path)!=original:raise ValueError('Specification changed during inspection')
    return data,{'ok':not errors,'schema_version':'archjia-graphics-plan/1','revision':data['revision'],
        'spec_path':str(path),'spec_sha256':original,'assets':records,'panel_count':len(panels),
        'errors':errors,'warnings':warnings,'native_execution_performed':False,
        'scope':'Local source and composition planning. Native Adobe execution and visual/print review are separate.'}

def template(output_dir,confirmed=False):
    if confirmed is not True:raise ValueError('Confirm a new graphics template')
    folder=ordinary(Path(output_dir).absolute());folder.mkdir(parents=True,exist_ok=False)
    data={'schema_version':'archjia-graphics/1','revision':'R01','title':'Architectural scheme','page_size_mm':[420,297],
      'assets':[],'panels':[{'title':t,'body':b,'nodes':['Site','Form','Space','Material'] if i==0 else ['Drawing','Design','Review']}
         for i,(t,b) in enumerate([('Design intent','Describe the actual site, program and design decisions.'),('Drawings','Add dimensioned plans, elevations and sections from the confirmed CAD revision.'),('Atmosphere','Add reviewed model views or renders; distinguish AI imagery from native captures.')])]}
    path=folder/'graphics.json';path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return {'ok':True,'spec_path':str(path),'requires_actual_assets':True,'native_execution_performed':False}

def js_header(payload):
    return '// Generated by ArchJIA\n(function(){\nvar s='+json.dumps(payload,ensure_ascii=True,allow_nan=False)+';\n'

def script(application,payload):
    head=js_header(payload)
    guard='''function fresh(p){var f=new File(p);if(f.exists)throw new Error('Output already exists: '+p);return f;}
var nativeFile=fresh(s.native_path),pdfFile=fresh(s.pdf_path);
if(!app.documents.length)throw new Error('Open and bind the intended Adobe document first');
var doc=app.activeDocument;
function requireSize(w,h){if(Math.abs(w-s.page_size_mm[0])>.5||Math.abs(h-s.page_size_mm[1])>.5)throw Error('Current paper size differs from the reviewed specification. Read the document and use its actual size before proceeding.');}
'''
    if application=='photoshop':
        body='''requireSize(doc.width.as('mm'),doc.height.as('mm'));if(s.font)app.fonts.getByName(s.font);
var group=doc.layerSets.add();group.name='ArchJIA '+s.revision;
var W=doc.width.as('px'),H=doc.height.as('px');
function label(value,x,y,size){var l=group.artLayers.add();l.kind=LayerKind.TEXT;l.name=value.substring(0,80);l.textItem.kind=TextType.PARAGRAPHTEXT;l.textItem.width=UnitValue(W*.32,'px');l.textItem.height=UnitValue(H*.13,'px');l.textItem.contents=value;l.textItem.position=[UnitValue(x,'px'),UnitValue(y,'px')];l.textItem.size=UnitValue(size,'px');var color=new SolidColor();color.rgb.red=24;color.rgb.green=24;color.rgb.blue=24;l.textItem.color=color;if(s.font)l.textItem.font=s.font;return l;}
label(s.title,W*.05,H*.08,Math.max(18,W*.025));
for(var i=0;i<s.panels.length;i++){var p=s.panels[i],top=H*(.13+i*.8/s.panels.length),height=H*.8/s.panels.length;
label(p.title,W*.05,top+height*.1,Math.max(14,W*.015));label(p.body,W*.05,top+height*.3,Math.max(10,W*.008));label('Scaled reference / '+(p.scale_note||'visual analysis'),W*.42,top+height*.9,Math.max(8,W*.005));
if(p.asset_path){if(/\\.pdf$/i.test(p.asset_path))throw new Error('Use the reviewed raster version for Photoshop');
var descriptor=new ActionDescriptor();descriptor.putPath(charIDToTypeID('null'),new File(p.asset_path));executeAction(charIDToTypeID('Plc '),descriptor,DialogModes.NO);
var item=doc.activeLayer;item.name=p.title+' / '+p.asset_id;item.move(group,ElementPlacement.INSIDE);
var b=item.bounds,iw=b[2].as('px')-b[0].as('px'),ih=b[3].as('px')-b[1].as('px');
var scale=Math.min(W*.53/iw,height*.85/ih)*100;item.resize(scale,scale,AnchorPosition.MIDDLECENTER);
b=item.bounds;item.translate(UnitValue(W*.42-b[0].as('px'),'px'),UnitValue(top-b[1].as('px'),'px'));}}
var options=new PhotoshopSaveOptions();options.layers=true;doc.saveAs(nativeFile,options,true,Extension.LOWERCASE);
doc.saveAs(pdfFile,new PDFSaveOptions(),true,Extension.LOWERCASE);
'''
    elif application=='illustrator':
        body='''var ab=doc.artboards[doc.artboards.getActiveArtboardIndex()].artboardRect;
requireSize((ab[2]-ab[0])*25.4/72,(ab[1]-ab[3])*25.4/72);if(s.font)app.textFonts.getByName(s.font);
var group=doc.groupItems.add();group.name='ArchJIA '+s.revision;
var W=ab[2]-ab[0],H=ab[1]-ab[3],X=ab[0],Y=ab[1];
var black=new GrayColor();black.gray=100;
function label(value,x,y,size){var box=group.pathItems.rectangle(Y-y,X+x,W*.32,H*.13);box.filled=false;box.stroked=false;var t=doc.textFrames.areaText(box);t.move(group,ElementPlacement.PLACEATEND);t.contents=value;t.textRange.characterAttributes.size=size;t.textRange.characterAttributes.fillColor=black;if(s.font)t.textRange.characterAttributes.textFont=app.textFonts.getByName(s.font);return t;}
label(s.title,W*.05,H*.07,Math.max(16,W*.028));
for(var i=0;i<s.panels.length;i++){var p=s.panels[i],top=H*(.13+i*.8/s.panels.length),height=H*.8/s.panels.length;
label(p.title,W*.05,top+height*.12,Math.max(12,W*.017));label(p.body,W*.05,top+height*.28,Math.max(8,W*.009));
label('Scaled reference / '+(p.scale_note||'visual analysis'),W*.42,top+height*.9,Math.max(6,W*.006));
if(p.asset_path){var item=doc.placedItems.add();item.file=new File(p.asset_path);var sc=Math.min(W*.53/item.width,height*.75/item.height)*100;item.resize(sc,sc);item.position=[X+W*.42,Y-top];item.move(group,ElementPlacement.PLACEATEND);item.embed();}
var nodes=p.nodes||[];for(var j=0;j<nodes.length;j++){var nx=W*(.06+j*.34/Math.max(1,nodes.length-1)),ny=top+height*.6;
var c=group.pathItems.ellipse(Y-ny,X+nx,8,8);c.filled=false;c.stroked=true;c.strokeColor=black;c.strokeWidth=.7;label(nodes[j],nx,ny+18,Math.max(7,W*.007));
if(j){var previous=W*(.06+(j-1)*.34/(nodes.length-1));var line=group.pathItems.add();line.setEntirePath([[X+previous+8,Y-ny-4],[X+nx,Y-ny-4]]);line.filled=false;line.stroked=true;line.strokeWidth=.7;
line.strokeColor=black;var arrow=group.pathItems.add();arrow.setEntirePath([[X+nx-4,Y-ny-1],[X+nx,Y-ny-4],[X+nx-4,Y-ny-7]]);arrow.filled=false;arrow.stroked=true;arrow.strokeColor=black;arrow.strokeWidth=.7;}}}
var options=new IllustratorSaveOptions();options.pdfCompatible=true;var pdfOptions=new PDFSaveOptions();pdfOptions.artboardRange=String(doc.artboards.getActiveArtboardIndex()+1);doc.saveAs(pdfFile,pdfOptions);doc.saveAs(nativeFile,options);
'''
    else:
        body='''var oldUnits=app.scriptPreferences.measurementUnit;
var prefs=app.pdfExportPreferences,oldRange=prefs.pageRange,oldSingle=prefs.exportAsSinglePages,oldSpreads=prefs.exportReaderSpreads,oldView=prefs.viewPDF,oldOmitPDF=prefs.omitPDF,oldOmitBitmaps=prefs.omitBitmaps,oldSecurity=prefs.useSecurity;
var initialPages=doc.pages.length;
try{app.scriptPreferences.measurementUnit=MeasurementUnits.POINTS;
requireSize(Number(doc.documentPreferences.pageWidth)*25.4/72,Number(doc.documentPreferences.pageHeight)*25.4/72);if(s.font&&!app.fonts.itemByName(s.font).isValid)throw Error('Requested font is unavailable');
var ink=doc.colors.add({name:'ArchJIA Ink '+s.job_id,model:ColorModel.PROCESS,space:ColorSpace.RGB,colorValue:[24,24,24]});
var style=doc.paragraphStyles.add({name:'ArchJIA Heading '+s.revision+' '+s.job_id,pointSize:24,fillColor:ink});
for(var i=0;i<s.panels.length;i++){var p=s.panels[i],page=doc.pages.add(LocationOptions.AT_END),b=page.bounds;
var top=b[0],left=b[1],H=b[2]-b[0],W=b[3]-b[1];
var heading=page.textFrames.add();heading.geometricBounds=[top+H*.05,left+W*.06,top+H*.16,left+W*.94];heading.contents=p.title;heading.parentStory.paragraphs.everyItem().appliedParagraphStyle=style;
var body=page.textFrames.add();body.geometricBounds=[top+H*.18,left+W*.06,top+H*.34,left+W*.94];body.contents=p.body;
body.parentStory.texts.everyItem().fillColor=ink;
if(s.font){heading.parentStory.texts.everyItem().appliedFont=s.font;body.parentStory.texts.everyItem().appliedFont=s.font;}
if(p.asset_path){var frame=page.rectangles.add();frame.geometricBounds=[top+H*.37,left+W*.06,top+H*.88,left+W*.94];frame.place(new File(p.asset_path));frame.fit(FitOptions.PROPORTIONALLY);frame.fit(FitOptions.CENTER_CONTENT);}
var footer=page.textFrames.add();footer.geometricBounds=[top+H*.92,left+W*.06,top+H*.97,left+W*.94];footer.contents=s.title+' / '+s.revision+' / '+page.name+' / Scaled reference: '+(p.scale_note||'visual analysis');
footer.parentStory.texts.everyItem().fillColor=ink;
if(heading.overflows||body.overflows||footer.overflows)throw Error('Text overflow on page '+page.name+'; inspect the partial native result before continuing');}
prefs.pageRange='+'+(initialPages+1)+'-+'+doc.pages.length;prefs.exportAsSinglePages=false;prefs.exportReaderSpreads=false;prefs.viewPDF=false;prefs.omitPDF=false;prefs.omitBitmaps=false;prefs.useSecurity=false;
doc.saveACopy(nativeFile);doc.exportFile(ExportFormat.PDF_TYPE,pdfFile,false);
}finally{app.scriptPreferences.measurementUnit=oldUnits;prefs.pageRange=oldRange;prefs.exportAsSinglePages=oldSingle;prefs.exportReaderSpreads=oldSpreads;prefs.viewPDF=oldView;prefs.omitPDF=oldOmitPDF;prefs.omitBitmaps=oldOmitBitmaps;prefs.useSecurity=oldSecurity;}
'''
    return head+guard+body+'\nreturn {ok:true,application:'+json.dumps(application)+',revision:s.revision,native_path:s.native_path,pdf_path:s.pdf_path,added_panels:s.panels.length};\n})();\n'

def prepare(spec_path,output_dir,confirmed=False):
    if confirmed is not True:raise ValueError('Confirm new reviewed graphics scripts')
    data,plan=inspect(spec_path)
    if not plan['ok']:raise ValueError('; '.join(plan['errors']))
    folder=ordinary(Path(output_dir).absolute());folder.mkdir(parents=True,exist_ok=False)
    byid={row['id']:row for row in plan['assets']};outputs=[];linked_assets=[]
    for app,ext in zip(APPS,('psd','ai','indd')):
        if app not in data.get('applications',APPS):continue
        # Photoshop PDF import needs an explicit reviewed rasterization choice.
        panels=[]
        for panel in data['panels']:
            row=dict(panel)
            if panel.get('asset_id'):
                row['asset_path']=byid[panel['asset_id']]['path'];row['scale_note']=byid[panel['asset_id']].get('scale_note','Visual reference')
            panels.append(row)
        if app in ('photoshop','illustrator') and (len(panels)>3 or any(len(p['body'])>160 for p in panels)):
            outputs.append({'application':app,'prepared':False,'reason':'Use at most three short panels (body <=160 characters) per PS canvas/AI artboard; use InDesign for long multi-page reports.'});continue
        if app=='photoshop' and any(row.get('asset_path','').lower().endswith('.pdf') for row in panels):
            outputs.append({'application':app,'prepared':False,'reason':'Supply reviewed PNG/JPEG versions of the PDF drawing assets for Photoshop.'});continue
        output=folder/app;output.mkdir()
        if app=='indesign':
            links=output/'Links';links.mkdir()
            for i,panel in enumerate(panels):
                if panel.get('asset_path'):
                    original=byid[panel['asset_id']]
                    target=links/(str(i+1)+Path(panel['asset_path']).suffix.lower())
                    shutil.copyfile(panel['asset_path'],target)
                    if sha(target)!=original['sha256']:raise ValueError('A source changed while preparing InDesign links')
                    panel['asset_path']=str(target);linked_assets.append({'path':str(target),'sha256':sha(target)})
        payload={**data,'panels':panels,'job_id':uuid.uuid4().hex[:12],'native_path':str(output/('ArchJIA-'+app+'.'+ext)),'pdf_path':str(output/('ArchJIA-'+app+'.pdf'))}
        script_path=folder/(app+'.jsx');script_path.write_text(script(app,payload),encoding='utf-8')
        outputs.append({'application':app,'prepared':True,'script_path':str(script_path),'script_sha256':sha(script_path),
            'native_path':payload['native_path'],'pdf_path':payload['pdf_path']})
    # Record absolute source identities; consumers recheck these before execution.
    job={'schema_version':'archjia-graphics-job/1','revision':data['revision'],'plan':plan,'outputs':outputs,'linked_assets':linked_assets,
         'native_execution_performed':False,'visual_review_required':True}
    job_path=folder/'graphics-job.json';job_path.write_text(json.dumps(job,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return {'ok':True,'job_path':str(job_path),'outputs':outputs,'native_execution_performed':False,'warnings':plan['warnings']}

def run_step(job_path,application,expected_process_id,expected_document_key,confirmed=False,root=None,executor=None):
    if confirmed is not True:raise ValueError('Confirm this native design step')
    job,path=load(job_path)
    if job.get('schema_version')!='archjia-graphics-job/1' or application not in APPS:raise ValueError('Select a graphics job and Adobe host')
    selected=next((r for r in job['outputs'] if r['application']==application),None)
    if not selected or not selected['prepared']:raise ValueError('Prepare the selected host script with suitable assets first')
    plan=job['plan']
    for row in [{'path':plan['spec_path'],'sha256':plan['spec_sha256']},*plan['assets'],*job.get('linked_assets',[]),
                {'path':selected['script_path'],'sha256':selected['script_sha256']}]:
        if sha(ordinary(Path(row['path'])))!=row['sha256']:raise ValueError('A graphics source changed before native execution')
    for key in ('native_path','pdf_path'):
        if Path(selected[key]).exists():raise ValueError('An export already exists; inspect the previous native outcome')
    marker=path.parent/(application+'-attempt.json')
    try:
        with marker.open('x',encoding='utf-8') as stream:json.dump({'state':'dispatch_pending','id':uuid.uuid4().hex},stream)
    except FileExistsError:raise ValueError('This native stage was already attempted; inspect its receipt and current document, do not replay')
    if executor is None:
        from core import adobe_bridge
        executor=lambda **kw:adobe_bridge.run_script(root=root,**kw)
    try:
        result=executor(application=application,script_path=selected['script_path'],script_sha256=selected['script_sha256'],
                        expected_process_id=expected_process_id,expected_document_key=expected_document_key,confirmed=True)
        for row in [{'path':plan['spec_path'],'sha256':plan['spec_sha256']},*plan['assets'],*job.get('linked_assets',[]),{'path':selected['script_path'],'sha256':selected['script_sha256']}]:
            if sha(ordinary(Path(row['path'])))!=row['sha256']:
                result={**result,'ok':False,'code':'GRAPHICS_SOURCE_CHANGED_DURING_EXECUTION','outcome_requires_review':True}
    except Exception as error:
        result={'ok':False,'application':application,'code':'GRAPHICS_OUTCOME_REQUIRES_REVIEW','error':str(error),'outcome_requires_review':True}
    receipt=path.parent/(application+'-result.json')
    receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return {**result,'graphics_receipt_path':str(receipt),'automatic_replay':False}

def verify(job_path,receipt_paths=None):
    job,_=load(job_path)
    if job.get('schema_version')!='archjia-graphics-job/1':raise ValueError('Use a graphics job')
    plan=job['plan'];errors=[];results=[]
    for row in [{'path':plan['spec_path'],'sha256':plan['spec_sha256']},*plan['assets'],*job.get('linked_assets',[])]:
        if not Path(row['path']).is_file() or sha(row['path'])!=row['sha256']:errors.append('Source changed: '+row['path'])
    receipts=[]
    for path in receipt_paths or []:
        value,_=load(path);receipts.append(value)
    def grew(receipt,application):
        try:
            before=receipt['before']['document'];after=receipt['after']['document']
            if application=='indesign':return after['page_count']-before['page_count']==plan['panel_count']
            field='layer_count' if application=='photoshop' else 'page_item_count'
            return after[field]>before[field]
        except (KeyError,TypeError):return False
    for row in job['outputs']:
        if not row['prepared']:results.append({'application':row['application'],'ready':False,'reason':row['reason']});continue
        present=all(Path(row[k]).is_file() and Path(row[k]).stat().st_size>32 for k in ('native_path','pdf_path'))
        intact=Path(row['script_path']).is_file() and sha(row['script_path'])==row['script_sha256']
        matching=[r for r in receipts if r.get('ok') is True and r.get('executed') is True and r.get('script_sha256')==row['script_sha256'] and r.get('application')==row['application']
          and r.get('script_result',{}).get('revision')==job['revision'] and r.get('script_result',{}).get('native_path')==row['native_path']
          and r.get('script_result',{}).get('pdf_path')==row['pdf_path'] and r.get('script_result',{}).get('added_panels')==plan['panel_count'] and grew(r,row['application'])]
        valid_pdf=False
        if present:
            try:valid_pdf=asset_info(row['pdf_path']).get('pages',0)==(plan['panel_count'] if row['application']=='indesign' else 1)
            except Exception:valid_pdf=False
        results.append({'application':row['application'],'ready':present and intact and valid_pdf and bool(matching),
           'files_present':present,'script_unchanged':intact,'pdf_parses':valid_pdf,'native_receipt_supplied':bool(matching)})
    return {'ok':not errors and all(row['ready'] for row in results),'revision':job['revision'],'errors':errors,'outputs':results,
      'native_file_parser_verified':False,'independent_visual_review_performed':False,
      'scope':'Source hashes, actual export presence/PDF parsing and supplied native execution receipts. Reopen native documents and visually inspect typography, links, overset text, image DPI and print scale separately.'}
