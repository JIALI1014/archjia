"""Offline architectural presentation planning, editable PPTX and evidence.

Reads local reviewed PNG/JPEG only; never captures or opens native documents.
PPTX generation and OOXML checks do not certify PowerPoint visual rendering.
"""
from __future__ import annotations
import argparse, copy, hashlib, html, json, math, os, re, shutil, struct, subprocess, sys, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.task_jobs import new_job, ordinary, project_info

SCHEMA = 'archjia-presentation/1'
LAYOUTS = ('cover', 'statement', 'hero', 'compare', 'process', 'drawings', 'metrics', 'closing')
KINDS = ('site', 'concept', 'cad-plan', 'cad-elevation', 'cad-section', 'model', 'render', 'analysis', 'photo', 'diagram')
THEMES = ('black-gold', 'white-paper')
NS = {'p':'http://schemas.openxmlformats.org/presentationml/2006/main', 'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}

def sha(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()

def read_json(path):
    path = ordinary(Path(path).absolute())
    if path.stat().st_size > 4 * 1024 * 1024: raise ValueError('Specification exceeds 4 MiB')
    return json.loads(path.read_text(encoding='utf-8-sig'))

def write_json(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False); stream.write('\n')

def _text(value, label, limit=240, required=True):
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit or any(ord(c)<32 and c not in '\n\t' for c in value):
        raise ValueError(label + ': invalid or excessive text')
    return value

def _keys(value, allowed, label):
    if not isinstance(value, dict) or set(value)-set(allowed): raise ValueError(label + ': unknown fields or not an object')

def image_info(path):
    """Read PNG/JPEG dimensions without executing image code or fetching URLs."""
    path=ordinary(Path(path).absolute())
    if path.suffix.lower() not in ('.png','.jpg','.jpeg') or not path.is_file(): raise ValueError('Use an existing local PNG/JPEG: '+str(path))
    if not 24 <= path.stat().st_size <= 64*1024*1024: raise ValueError('Image size outside 24 bytes..64 MiB')
    with path.open('rb') as stream:
        head=stream.read(24)
        if head[:8]==b'\x89PNG\r\n\x1a\n' and head[12:16]==b'IHDR': width,height=struct.unpack('>II',head[16:24])
        elif head[:2]==b'\xff\xd8':
            stream.seek(2); width=height=0
            while stream.tell()<path.stat().st_size:
                if stream.read(1)!=b'\xff': continue
                marker=stream.read(1)
                while marker==b'\xff': marker=stream.read(1)
                if not marker or marker in (b'\xd9',b'\xda'): break
                if marker[0] in (0x00,0x01,*range(0xD0,0xD9)): continue
                raw=stream.read(2)
                if len(raw)!=2: break
                length=struct.unpack('>H',raw)[0]
                if length<2: break
                if marker[0] in (0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF):
                    raw=stream.read(5)
                    if len(raw)==5: height,width=struct.unpack('>HH',raw[1:5])
                    break
                stream.seek(length-2,1)
        else: raise ValueError('Image signature is not PNG/JPEG')
    if not 1 <= width <= 30000 or not 1 <= height <= 30000 or width*height > 160000000: raise ValueError('Invalid or excessive image dimensions')
    return {'width':width,'height':height,'sha256':sha(path),'bytes':path.stat().st_size}

def preflight(root=ROOT):
    root=Path(root).absolute(); provider=root/'providers/presentation'; node=root/'runtime/node/node.exe'
    missing=[]
    for path in (node,provider/'build.cjs',provider/'package-lock.json',provider/'node_modules/pptxgenjs/package.json'):
        if not path.is_file(): missing.append(str(path.relative_to(root)))
    value={'ok':False,'state':'MISSING_DEPENDENCY' if missing else 'CHECKING','missing':missing,'backend':'PptxGenJS','expected_version':'4.0.1','global_node_fallback':False,'native_capture_performed':False,'network_requests':0,'powerpoint_rendering_verified':False}
    if missing: return value
    try:
        ordinary(node); ordinary(provider)
        process=subprocess.run([str(node),str(provider/'build.cjs'),'--preflight'],cwd=provider,capture_output=True,text=True,encoding='utf-8',timeout=20,check=False)
        info=json.loads(process.stdout)
        value.update(ok=process.returncode==0 and info.get('ok') is True and info.get('version')=='4.0.1',details=info)
        value['state']='LOCAL_PPTX_READY' if value['ok'] else 'DEPENDENCY_ERROR'
    except Exception as error: value.update(state='DEPENDENCY_ERROR',error=str(error))
    return value

def _spec(spec_path):
    path=ordinary(Path(spec_path).absolute()); spec=read_json(path)
    _keys(spec,('schema_version','project','author','audience','duration_minutes','theme','language','assets','slides','delivery_policy'), 'spec')
    if spec.get('schema_version')!=SCHEMA: raise ValueError('Expected '+SCHEMA)
    _text(spec.get('project'),'project',80); _text(spec.get('author','ArchJIA'),'author',80)
    _text(spec.get('audience','设计评审'),'audience',80)
    if spec.get('theme','black-gold') not in THEMES: raise ValueError('Unsupported theme')
    minutes=spec.get('duration_minutes',10)
    if type(minutes) not in (int,float) or not math.isfinite(minutes) or not 1<=minutes<=180: raise ValueError('duration_minutes must be 1..180')
    lang=spec.get('language','zh-CN'); _text(lang,'language',20)
    assets=spec.get('assets',[]); slides=spec.get('slides')
    if not isinstance(assets,list) or len(assets)>160 or not isinstance(slides,list) or not 1<=len(slides)<=80: raise ValueError('Use 1..80 slides and at most 160 images')
    ids={}; missing=[]; warnings=[]
    for asset in assets:
        _keys(asset,('id','path','kind','caption','source','view','scale_note','callouts','evidence'), 'asset')
        aid=asset.get('id')
        if not isinstance(aid,str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,47}',aid) or aid in ids: raise ValueError('Asset ids must be unique simple identifiers')
        if asset.get('kind') not in KINDS: raise ValueError('Unsupported asset kind')
        for name,limit in (('path',1024),('caption',120),('source',1000)):_text(asset.get(name),'asset.'+name,limit)
        for name in ('view','scale_note'):
            if name in asset:_text(asset[name],'asset.'+name,180)
        raw=asset['path']
        if '\x00' in raw or '://' in raw or '..' in Path(raw).parts: raise ValueError('Images must be local paths without traversal')
        source=Path(raw); source=source if source.is_absolute() else path.parent/source
        source=ordinary(source.absolute()); ids[aid]={**asset,'absolute_path':str(source)}
        if source.is_file(): ids[aid]['image']=image_info(source)
        else: missing.append({'id':aid,'path':str(source)})
        callouts=asset.get('callouts',[])
        if not isinstance(callouts,list) or len(callouts)>6: raise ValueError('At most 6 editable callouts per image')
        for item in callouts:
            _keys(item,('label','x','y'),'callout'); _text(item.get('label'),'callout.label',22)
            if any(type(item.get(key)) not in (int,float) or not math.isfinite(item[key]) or not 0<=item[key]<=1 for key in ('x','y')): raise ValueError('Callout coordinates must be normalized 0..1')
        if asset['kind'].startswith('cad-') and not asset.get('scale_note'):warnings.append('Asset '+aid+': no scale evidence; do not infer printed scale')
    normalized=[]
    for index,slide in enumerate(slides,1):
        _keys(slide,('layout','title','subtitle','body','assets','labels','table','notes','stage'),'slide')
        layout=slide.get('layout')
        if layout not in LAYOUTS: raise ValueError('Unsupported slide layout')
        _text(slide.get('title'),'slide.title',48)
        for key,limit in (('subtitle',100),('notes',5000),('stage',40)):
            if key in slide:_text(slide[key],'slide.'+key,limit,required=False)
        body=slide.get('body',[])
        if not isinstance(body,list) or len(body)>6: raise ValueError('At most 6 short body paragraphs; split crowded slides')
        for paragraph in body:_text(paragraph,'slide.body',92)
        refs=slide.get('assets',[])
        if not isinstance(refs,list) or len(refs)!=len(set(refs)) or any(ref not in ids for ref in refs): raise ValueError('Slide asset references must exist and be unique')
        wanted={'compare':2,'drawings':3,'process':3,'hero':1,'cover':1,'closing':1,'statement':0,'metrics':0}[layout]
        if len(refs)>wanted: raise ValueError('Too many images for '+layout)
        if layout in ('compare','drawings','process','hero') and not refs:warnings.append('Slide '+str(index)+': image layout has no images')
        labels=slide.get('labels',[])
        if not isinstance(labels,list) or len(labels)>3:raise ValueError('At most 3 labels')
        for label in labels:_text(label,'label',48)
        table=slide.get('table',[])
        if not isinstance(table,list) or len(table)>8:raise ValueError('Table supports at most 8 rows including header')
        for row in table:
            if not isinstance(row,list) or not 1<=len(row)<=4:raise ValueError('Table supports 1..4 columns')
            for cell in row:_text(cell,'table cell',64)
        if table and (layout!='metrics' or len({len(row) for row in table})!=1):raise ValueError('Use a rectangular table in metrics layout')
        if layout=='metrics' and not table:raise ValueError('Metrics slide requires a table')
        normalized.append({**slide,'body':body,'assets':refs,'notes':slide.get('notes',''),'index':index})
    if not any(a['kind']=='cad-plan' for a in assets):warnings.append('No CAD plan supplied; narrative completeness is not architectural document completeness')
    if not any(a['kind']=='render' for a in assets):warnings.append('No render supplied; do not label a viewport or concept diagram as a rendered result')
    return path,{**spec,'theme':spec.get('theme','black-gold'),'author':spec.get('author','ArchJIA'),'language':lang,'slides':normalized},ids,missing,warnings

def plan(spec_path, root=ROOT):
    path,spec,assets,missing,warnings=_spec(spec_path)
    from core.scheme_delivery import assess
    delivery=assess(spec.get('delivery_policy'),assets,spec['slides'])
    ready=not missing and (delivery is None or delivery['ok'])
    return {'ok':ready,'state':'PLAN_READY' if ready else 'MISSING_ASSETS' if missing else 'MISSING_SCHEME_EVIDENCE','schema_version':SCHEMA,'spec_path':str(path),'project':spec['project'],'theme':spec['theme'],'slide_count':len(spec['slides']),'slides':[{'index':s['index'],'layout':s['layout'],'title':s['title'],'assets':s['assets']} for s in spec['slides']],'missing_assets':missing,'delivery_validation':delivery,'warnings':warnings,'suggested_seconds_per_slide':round(float(spec.get('duration_minutes',10))*60/len(spec['slides'])),'native_capture_performed':False,'files_written':False,'network_requests':0}

def _new_output(output_dir, root, category='presentation'):
    project_info(root)
    if output_dir is None:return new_job(root,category)
    folder=Path(output_dir)
    if not folder.is_absolute():raise ValueError('output_dir must be an absolute NEW directory')
    folder=ordinary(folder)
    if folder.exists():raise ValueError('Refusing existing output directory')
    folder.parent.mkdir(parents=True,exist_ok=True);ordinary(folder.parent);folder.mkdir(exist_ok=False)
    return folder

def example_spec():
    return {
        'schema_version':SCHEMA,'project':'建筑方案汇报 · ArchJIA 示例','author':'ArchJIA','audience':'建筑学生与方案评审','duration_minutes':10,'theme':'black-gold','language':'zh-CN',
        'assets':[
            {'id':'plan','path':'assets/layout-top.png','kind':'diagram','caption':'随包示例 · 概念平面视图','source':'ArchJIA examples/generated/ArchJIA-layout-top.png；随包标准示例模型截图，非CAD导出或当前用户设计','view':'top','scale_note':'屏幕截图，无纸面比例证明'},
            {'id':'axon','path':'assets/layout-axon.png','kind':'model','caption':'随包示例 · 轴测视图','source':'ArchJIA examples/generated/ArchJIA-layout-axon.png；随包标准示例截图，非当前用户设计','view':'axon'}],
        'slides':[
            {'layout':'cover','title':'建筑方案设计汇报','subtitle':'ArchJIA 汇报工作流 · 本地功能示例','assets':['axon'],'notes':'这是随包示例，不是实际项目设计。先介绍本次设计任务、对象、阶段与评审目标。'},
            {'layout':'statement','title':'任务、场地与设计问题','body':['交代使用人群、场地条件与核心矛盾。','区分已知条件、设计假设和仍需核实的信息。','正式项目应补充真实区位、现状照片和来源。'],'stage':'场地与问题','notes':'不要虚构日照、面积或法规结论。解释哪些证据支持设计问题。'},
            {'layout':'process','title':'概念与体量推演','subtitle':'用连续步骤解释设计选择，而不是堆积关键词','assets':['plan','axon'],'labels':['功能组织示例','空间体量示例'],'body':['正式汇报替换为同视角、同尺度的三步概念过程。'],'notes':'本页两张图展示同一随包示例的不同视图，不是有时间顺序的设计迭代。'},
            {'layout':'drawings','title':'总平面与平立剖','assets':['plan','axon'],'labels':['平面视图','轴测视图'],'body':['本例未提供立面和剖面，正式汇报需补充真实图纸。'],'notes':'逐一讲清入口、分区、交通、标高、空间关系；截图不能证明打印比例。'},
            {'layout':'compare','title':'CAD 与建模结果对照','assets':['plan','axon'],'labels':['平面资料','建模视图'],'notes':'对照平面组织与空间关系。不要把没有来源的图元认定为原生CAD测量结果。'},
            {'layout':'hero','title':'关键空间与材料策略','assets':['axon'],'body':['选取能说明空间体验的关键视图。','材料、构造和性能需与真实模型或技术资料对应。'],'notes':'本例仅为示例模型视图；正式项目需要材料说明和真实关键空间镜头。'},
            {'layout':'statement','title':'效果图与设计表达','body':['正式项目加入D5或Blender等实际渲染输出。','标明镜头、阶段与素材来源，区分模型截图和效果图。','AI图像应标注概念表现，不当作模型建成证据。'],'notes':'本例没有渲染图。讲解光影、尺度、材料与设计目标的对应关系。'},
            {'layout':'metrics','title':'技术指标与依据','table':[['项目','本例状态','正式汇报依据'],['面积与净尺寸','未核验','原生模型或图纸量测'],['日照与能耗','未模拟','真实计算报告'],['图纸比例','未核验','纸张与标尺量测']],'notes':'本表列示证据状态，不提供虚构性能或面积结论。正式汇报改成真实数值、单位和来源。'},
            {'layout':'closing','title':'方案回应与下一步','body':['回扣最初的设计问题，说明方案选择。','保留尚未解决的约束和下一阶段工作。'],'subtitle':'设计判断，建立在可追溯的图纸与模型之上','notes':'总结时说明得到了什么证据、还有什么未验证；准备评审可能追问的问题。'}]}

def template(output_dir=None, confirmed=False, root=ROOT):
    if confirmed is not True:raise ValueError('Creating a local template needs confirmed=true')
    folder=_new_output(output_dir,root,'presentation-template');(folder/'assets').mkdir()
    for source,target in (('layout-top.png','layout-top.png'),('layout-axon.png','layout-axon.png')):
        candidate=Path(root)/'examples/presentation/assets'/source
        if candidate.is_file():shutil.copyfile(candidate,folder/'assets'/target)
    write_json(folder/'presentation.json',example_spec())
    return {'ok':True,'state':'TEMPLATE_READY','spec_path':str(folder/'presentation.json'),'folder':str(folder),'native_capture_performed':False,'network_requests':0}


def scheme_template(output_dir=None, confirmed=False, root=ROOT):
    if confirmed is not True:raise ValueError('Creating a scheme template requires confirmed=true')
    from core.scheme_delivery import template_spec
    folder=_new_output(output_dir,root,'scheme-presentation');(folder/'assets').mkdir()
    write_json(folder/'presentation.json',template_spec())
    return {'ok':True,'state':'SCHEME_TEMPLATE_AWAITING_REAL_ASSETS','spec_path':str(folder/'presentation.json'),'folder':str(folder),'final_render_source':'ai-image','d5_role':'live-preview-only','generated_drawings':False,'generated_images':False,'network_requests':0}

def _notes(spec,assets):
    sections=[]
    for slide in spec['slides']:
        lines=[f"{slide['index']:02d}. {slide['title']}",slide.get('notes','')]
        for aid in slide['assets']:lines.append('图源：'+assets[aid]['source'])
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)+'\n'

def _preview(spec,assets):
    # This is a review companion, deliberately not advertised as a PPTX raster render.
    bg,fg,muted=('#090909','#f4f0e8','#c8b58a') if spec['theme']=='black-gold' else ('#f7f5ef','#202020','#6c614c')
    sections=[]
    for slide in spec['slides']:
        images=''.join('<figure><img src="'+html.escape(assets[aid]['relative_media'],quote=True)+'"><figcaption>'+html.escape(assets[aid]['caption'])+'</figcaption></figure>' for aid in slide['assets'])
        table=''
        if slide.get('table'):table='<table>'+''.join('<tr>'+''.join('<td>'+html.escape(c)+'</td>' for c in r)+'</tr>' for r in slide['table'])+'</table>'
        sections.append('<section><small>'+str(slide['index']).zfill(2)+'</small><h1>'+html.escape(slide['title'])+'</h1><p>'+html.escape(slide.get('subtitle',''))+'</p><div class="images">'+images+'</div>'+''.join('<p>'+html.escape(p)+'</p>' for p in slide.get('body',[]))+table+'<details><summary>演讲备注</summary><p>'+html.escape(slide.get('notes',''))+'</p></details></section>')
    return '<!doctype html><html lang="'+html.escape(spec.get('language','zh-CN'),quote=True)+'"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+html.escape(spec['project'])+'</title><style>body{margin:0;background:'+bg+';color:'+fg+';font:18px/1.6 system-ui,"Microsoft YaHei",sans-serif}header,section{max-width:1200px;margin:auto;padding:40px}section{border-top:1px solid '+muted+'}small,figcaption{color:'+muted+'}h1{font-size:36px}.images{display:flex;gap:20px;flex-wrap:wrap}figure{flex:1;min-width:240px;margin:0}img{width:100%;height:400px;object-fit:contain}td{padding:12px;border-bottom:1px solid '+muted+'}details{margin-top:20px}summary{cursor:pointer}</style><header><b>'+html.escape(spec['project'])+'</b><p>内容审阅页；不是 PowerPoint 渲染截图。正式交付前须打开 PPTX 检查字体与图文排版。</p></header>'+''.join(sections)+'</html>'

def build(spec_path, output_dir=None, confirmed=False, root=ROOT):
    if confirmed is not True:raise ValueError('Creating a PPTX needs confirmed=true')
    path,spec,assets,missing,warnings=_spec(spec_path)
    sha_bytes_spec=sha(path)
    if missing:return {'ok':False,'state':'MISSING_ASSETS','missing_assets':missing,'files_written':False}
    from core.scheme_delivery import assess
    delivery=assess(spec.get('delivery_policy'),assets,spec['slides'])
    if delivery is not None and not delivery['ok']:return {'ok':False,'state':'MISSING_SCHEME_EVIDENCE','delivery_validation':delivery,'files_written':False}
    ready=preflight(root)
    if not ready['ok']:return ready
    folder=_new_output(output_dir,root);media=folder/'media';media.mkdir();manifest=[]
    for aid,item in assets.items():
        source=Path(item['absolute_path']);target=media/(aid+source.suffix.lower());before=item['image']['sha256']
        shutil.copyfile(source,target)
        if sha(target)!=before or sha(source)!=before:raise ValueError('Source image changed while copying: '+aid)
        item['relative_media']='media/'+target.name;item['render_path']=str(target)
        manifest.append({k:item[k] for k in ('id','kind','caption','source') }|{'original_path':str(source),'packaged_path':item['relative_media'],**item['image'],'view':item.get('view'),'scale_note':item.get('scale_note'),'evidence':item.get('evidence')})
    payload={'spec':spec,'assets':assets,'output':str(folder/'presentation.pptx')}
    write_json(folder/'render-input.json',payload)
    script=Path(root)/'providers/presentation/build.cjs'
    proc=subprocess.run([str(Path(root)/'runtime/node/node.exe'),str(script),str(folder/'render-input.json')],cwd=script.parent,capture_output=True,text=True,encoding='utf-8',timeout=180,check=False)
    if proc.returncode:raise ValueError('PPTX generation failed: '+proc.stderr[-1800:]+proc.stdout[-600:])
    renderer=json.loads(proc.stdout);validated=validate(folder/'presentation.pptx')
    if not validated['ok']:raise ValueError('Generated PPTX validation failed: '+str(validated['errors']))
    if sha(path)!=sha_bytes_spec or any(sha(item['absolute_path'])!=item['image']['sha256'] for item in assets.values()):raise ValueError('Presentation specification or source images changed while building')
    delivery=assess(spec.get('delivery_policy'),assets,spec['slides'])
    if delivery is not None and not delivery['ok']:raise ValueError('Scheme evidence changed while building; inspect the unapproved output')
    write_json(folder/'sources.json',{'schema_version':'archjia-presentation-sources/1','assets':manifest,'spec_sha256':sha(path),'native_capture_performed':False})
    write_json(folder/'spec.json',spec)
    (folder/'speaker-notes.txt').write_text(_notes(spec,assets),encoding='utf-8')
    (folder/'preview.html').write_text(_preview(spec,assets),encoding='utf-8')
    receipt={'ok':True,'state':'PPTX_READY','schema_version':'archjia-presentation-receipt/1','pptx_path':str(folder/'presentation.pptx'),'pptx_sha256':sha(folder/'presentation.pptx'),'spec_path':str(path),'spec_sha256':sha(path),'theme':spec['theme'],'slide_count':len(spec['slides']),'notes_path':str(folder/'speaker-notes.txt'),'sources_path':str(folder/'sources.json'),'preview_path':str(folder/'preview.html'),'receipt_path':str(folder/'receipt.json'),'validation':validated,'renderer':renderer,'warnings':warnings,'editable_text_and_notes':True,'images_embedded':True,'native_capture_performed':False,'host_model_modified':False,'network_requests':0,'powerpoint_rendering_verified':False,'preview_is_pptx_render':False}
    receipt['delivery_validation']=delivery
    write_json(folder/'receipt.json',receipt);return receipt

def validate(path):
    path=ordinary(Path(path).absolute());errors=[]
    result={'ok':False,'path':str(path),'errors':errors,'powerpoint_rendering_verified':False,'scope':'OOXML structure, packaged relationships, images, notes and slide-boundary geometry; not visual rendering or font fit.'}
    if path.suffix.lower()!='.pptx' or not path.is_file():raise ValueError('Select an existing .pptx file')
    if path.stat().st_size>256*1024*1024:raise ValueError('PPTX exceeds 256 MiB')
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist(); unique=set(names)
        if len(names)!=len(unique):errors.append('duplicate ZIP members')
        if sum(i.file_size for i in archive.infolist())>512*1024*1024:raise ValueError('Expanded PPTX exceeds 512 MiB')
        for name in names:
            if name.startswith('/') or '..' in Path(name).parts or '\\' in name:errors.append('unsafe ZIP member')
        if archive.testzip():errors.append('ZIP CRC failure')
        slides=sorted(name for name in names if re.fullmatch(r'ppt/slides/slide\d+\.xml',name))
        if not slides or '[Content_Types].xml' not in unique:errors.append('missing presentation structure')
        presentation=ET.fromstring(archive.read('ppt/presentation.xml'));size=presentation.find('p:sldSz',NS)
        width,height=int(size.get('cx')),int(size.get('cy'))
        text_count=image_count=notes_count=0
        for name in names:
            if name.endswith(('.xml','.rels')):
                node=ET.fromstring(archive.read(name))
                if name.endswith('.rels'):
                    import posixpath
                    base=posixpath.dirname(posixpath.dirname(name))
                    for rel in node:
                        if rel.get('TargetMode')=='External':errors.append('external relationship: '+name);continue
                        target=posixpath.normpath(posixpath.join(base,rel.get('Target','')))
                        if target.startswith('/'):target=target[1:]
                        if target not in unique:errors.append('missing relationship target: '+target)
                if name in slides:
                    if node.findall('.//a:t',NS):text_count+=1
                    for xfrm in node.findall('.//a:xfrm',NS):
                        off=xfrm.find('a:off',NS);ext=xfrm.find('a:ext',NS)
                        if off is None or ext is None:continue
                        x,y,cx,cy=(int(off.get('x')),int(off.get('y')),int(ext.get('cx')),int(ext.get('cy')))
                        # A handful of EMUs of rounding are harmless.
                        if min(x,y,cx,cy)<-10 or x+cx>width+100 or y+cy>height+100:errors.append('shape outside slide: '+name)
                    for frame in node.findall('.//p:graphicFrame',NS):
                        xfrm=frame.find('p:xfrm',NS)
                        if xfrm is None:continue
                        off=xfrm.find('a:off',NS);ext=xfrm.find('a:ext',NS)
                        if off is None or ext is None:continue
                        x,y,cx,cy=(int(off.get('x')),int(off.get('y')),int(ext.get('cx')),int(ext.get('cy')))
                        table=frame.find('.//a:tbl',NS)
                        if table is not None:
                            rows=table.findall('a:tr',NS)
                            row_height=sum(int(row.get('h','0')) for row in rows)
                            if any(int(row.get('h','0'))<=0 for row in rows):errors.append('invalid table row height: '+name)
                            cy=max(cy,row_height)
                        if min(x,y,cx,cy)<-10 or x+cx>width+100 or y+cy>height+100:errors.append('graphic frame or table outside slide: '+name)
                    notes_name='ppt/notesSlides/notesSlide'+re.search(r'(\d+)\.xml$',name)[1]+'.xml'
                    if notes_name in unique:notes_count+=1
        image_count=sum(n.startswith('ppt/media/') and not n.endswith('/') for n in names)
        if text_count!=len(slides):errors.append('slides missing editable text')
        if notes_count!=len(slides):errors.append('slides missing speaker notes')
        result.update(slide_count=len(slides),slides_with_editable_text=text_count,notes_slide_count=notes_count,embedded_media_count=image_count,zip_crc_passed=True)
    result['ok']=not errors;return result

def standard_case(confirmed=False, root=ROOT):
    if confirmed is not True:raise ValueError('Standard cases create new local jobs; use confirmed=true')
    ready=preflight(root)
    if not ready['ok']:return ready
    base=new_job(root,'presentation-acceptance');prepared=template(base/'input',True,root)
    results=[]
    for theme in THEMES:
        spec=read_json(prepared['spec_path']);spec['theme']=theme
        path=base/(theme+'.json')
        # References remain explicit absolute paths after moving the spec.
        for asset in spec['assets']:asset['path']=str(base/'input'/asset['path'])
        write_json(path,spec);results.append(build(path,base/theme,True,root))
    result={'ok':all(r['ok'] for r in results),'state':'LOCAL_STANDARD_PASSED','job':str(base),'themes':results,'host_model_modified':False,'network_requests':0,'actual_native_capture_verified':False,'powerpoint_rendering_verified':False}
    write_json(base/'result.json',result);return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('preflight','template','scheme-template','plan','build','validate','standard-case'));p.add_argument('--spec',type=Path);p.add_argument('--output-dir',type=Path);p.add_argument('--path',type=Path);p.add_argument('--confirmed',action='store_true');a=p.parse_args()
    if a.action=='preflight':return preflight()
    if a.action=='template':return template(a.output_dir,a.confirmed)
    if a.action=='scheme-template':return scheme_template(a.output_dir,a.confirmed)
    if a.action=='plan':return plan(a.spec)
    if a.action=='build':return build(a.spec,a.output_dir,a.confirmed)
    if a.action=='validate':return validate(a.path)
    return standard_case(a.confirmed)

if __name__=='__main__':
    sys.dont_write_bytecode=True;sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'state':'FAILED','error':str(error),'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));raise SystemExit(0 if result.get('ok') else 2 if result.get('state') in ('MISSING_DEPENDENCY','MISSING_ASSETS') else 1)
