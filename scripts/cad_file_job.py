"""Explicit new-process CAD file jobs, independent of an interactive COM document."""
from pathlib import Path
import argparse,collections,hashlib,json,logging,math,os,shutil,subprocess,sys,uuid
ROOT=Path(__file__).resolve().parents[1]

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def _normalized(value):
    """Conservative comparison at six decimal places in the drawing's units."""
    if type(value) is int:return float(value)
    if isinstance(value,float):
        if not math.isfinite(value):raise ValueError('Non-finite CAD geometry')
        return round(value,6)+0.0
    if isinstance(value,dict):return {k:_normalized(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)) or type(value).__name__ in ('Vec2','Vec3'):return [_normalized(v) for v in value]
    return value

def _geometry(entity):
    """Selected native geometry, excluding regenerated handles and DIM blocks."""
    d=entity.dxf;kind=entity.dxftype()
    names={'LINE':('start','end','thickness','extrusion'),
        'CIRCLE':('center','radius','thickness','extrusion'),
        'ARC':('center','radius','start_angle','end_angle','thickness','extrusion'),
        'TEXT':('insert','height','text','rotation','width','oblique','halign','valign','align_point','extrusion')}
    if kind in names:return {name:getattr(d,name) for name in names[kind]}
    if kind=='LWPOLYLINE':return {'vertices':list(entity.get_points('xyseb')),'closed':entity.closed,'elevation':d.elevation,'const_width':d.const_width,'extrusion':d.extrusion}
    if kind=='DIMENSION':
        # actual_measurement may legitimately be -1 in AutoCAD's stored cache.
        result={name:getattr(d,name) for name in ('dimtype','defpoint','defpoint2','defpoint3','defpoint4','defpoint5','angle','text','text_rotation','extrusion')}
        result['geometric_measurement']=entity.get_measurement()
        return result
    if kind=='HATCH' and all(hasattr(path,'vertices') for path in entity.paths):
        return {'pattern_name':d.pattern_name,'solid_fill':d.solid_fill,'pattern_scale':d.pattern_scale,'pattern_angle':d.pattern_angle,
            'elevation':d.elevation,'extrusion':d.extrusion,'paths':[{'vertices':path.vertices,'closed':path.is_closed} for path in entity.paths]}
    return None

def _dxf_profile(path):
    import ezdxf
    document=ezdxf.readfile(path);audit=document.audit();entities=list(document.modelspace());records=[];unsupported=collections.Counter();dimensions=[]
    for entity in entities:
        geometry=_geometry(entity)
        if geometry is None:unsupported[entity.dxftype()]+=1
        else:records.append(_normalized({'type':entity.dxftype(),'layer':entity.dxf.layer,'geometry':geometry}))
        if entity.dxftype()=='DIMENSION':dimensions.append({'handle':entity.dxf.handle,'geometric_measurement':_normalized(entity.get_measurement()),'cached_actual_measurement':entity.dxf.get('actual_measurement')})
    signatures=collections.Counter(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')) for x in records)
    return {'valid':not audit.has_errors,'file_sha256':digest(path),'units':int(document.units),'dxf_version':document.dxfversion,
        'entity_count':len(entities),'entity_types':dict(collections.Counter(x.dxftype() for x in entities)),
        'entity_layers':dict(collections.Counter(x.dxf.layer for x in entities)),
        'geometry_checked_count':len(records),'geometry_unchecked_types':dict(unsupported),'dimensions':dimensions,
        'audit_errors':[{'code':int(x.code),'message':x.message} for x in audit.errors],
        'audit_fixes':[{'code':int(x.code),'message':x.message} for x in audit.fixes],
        '_geometry_signatures':signatures}

def _pdf_profile(path):
    import pypdf
    from pypdf.generic import ContentStream
    warnings=[]
    class Capture(logging.Handler):
        def emit(self,record):warnings.append(record.getMessage())
    logger=logging.getLogger('pypdf');handler=Capture();logger.addHandler(handler)
    try:
        reader=pypdf.PdfReader(path,strict=False)
        if reader.is_encrypted:raise ValueError('Generated PDF is encrypted')
        pages=[];painting={b'S',b's',b'f',b'F',b'f*',b'B',b'B*',b'b',b'b*',b'Tj',b'TJ',b"'",b'"',b'Do',b'sh'}
        for page in reader.pages:
            content=page.get_contents();bounds=[float(v) for v in page.mediabox]
            operations=ContentStream(content,reader).operations if content is not None else []
            pages.append({'media_box_points':bounds,'content_bytes':len(content.get_data()) if content is not None else 0,
                'painting_operation_count':sum(op in painting for _,op in operations)})
        valid=bool(pages) and all(all(math.isfinite(v) for v in p['media_box_points']) and p['media_box_points'][2]>p['media_box_points'][0]
            and p['media_box_points'][3]>p['media_box_points'][1] and p['content_bytes']>0 and p['painting_operation_count']>0 for p in pages)
        return {'valid':valid,'page_count':len(pages),'pages':pages,'warnings':warnings,'visual_layout_verified':False}
    finally:logger.removeHandler(handler)

def _inspect_artifacts(params):
    """Child process only: keep optional libraries out of the native broker."""
    sys.path.insert(0,str(ROOT/'runtime/interop-site'))
    import ezdxf,pypdf
    source=Path(params['source']);source_profile=_dxf_profile(source) if source.suffix.lower()=='.dxf' else None
    result={'ok':source_profile is None or source_profile['valid'],'engines':{'ezdxf':ezdxf.__version__,'pypdf':pypdf.__version__},
        'source':source_profile,'readback':None,'pdf':None,'source_comparison':None,
        'scope':'DXF modelspace entity counts, layers, units and selected geometry; no block-content, style, font or visual-equivalence guarantee.'}
    if params.get('readback'):
        target=_dxf_profile(Path(params['readback']));result['readback']=target;result['ok']=result['ok'] and target['valid']
        if source_profile is not None:
            a,b=source_profile['_geometry_signatures'],target['_geometry_signatures']
            comparison={'units_equal':source_profile['units']==target['units'],'entity_types_equal':source_profile['entity_types']==target['entity_types'],
                'entity_layers_equal':source_profile['entity_layers']==target['entity_layers'],'checked_geometry_equal':a==b,
                'geometry_missing_count':sum((a-b).values()),'geometry_added_count':sum((b-a).values()),'coordinate_rounding_decimals':6,
                'all_modelspace_geometry_checked':not source_profile['geometry_unchecked_types'] and not target['geometry_unchecked_types']}
            result['source_comparison']=comparison
            result['ok']=result['ok'] and all(comparison[k] for k in ('units_equal','entity_types_equal','entity_layers_equal','checked_geometry_equal'))
        else:result['source_comparison']={'available':False,'reason':'Binary DWG source; DXF readback audited without a source DXF geometry baseline.'}
    if params.get('pdf'):
        result['pdf']=_pdf_profile(Path(params['pdf']));result['ok']=result['ok'] and result['pdf']['valid']
        if params.get('plot'):
            sys.path.insert(0,str(ROOT/'scripts'))
            from cad_pdf_validation import validate_pdf_plot
            plotted=validate_pdf_plot(params['pdf'],params['plot'],params.get('readback') or params['source'])
            result['pdf']['plot_validation']=plotted;result['ok']=result['ok'] and plotted['ok']
    for key in ('source','readback'):
        if result[key] is not None:result[key].pop('_geometry_signatures',None)
    return result

def inspect_artifacts(source,readback=None,pdf=None,plot=None):
    python=ROOT/'runtime/python/python.exe'
    child=subprocess.run([str(python),'-B',str(Path(__file__).resolve()),'_inspect'],input=json.dumps({'source':str(source),
        'readback':str(readback) if readback else None,'pdf':str(pdf) if pdf else None,'plot':plot}).encode('utf-8'),capture_output=True,timeout=120,
        creationflags=0x08000000 if os.name=='nt' else 0)
    try:result=json.loads(child.stdout.decode('utf-8-sig'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError('CAD artifact validator returned no readable receipt') from exc
    if child.returncode and result.get('ok') is not False:raise ValueError('CAD artifact validator failed without an error receipt')
    return result
def literal(value,unicode_expression=False):
    value=str(value).replace('\\','/')
    if any(ord(x)<32 for x in value):raise ValueError('Control characters are not supported')
    if unicode_expression and any(ord(x)>127 for x in value):
        if any(ord(x)>65535 for x in value):raise ValueError('SCR literals currently support BMP Unicode only; choose a supported path/media name')
        chunks=[];ascii_chunk=''
        for char in value:
            if ord(char)<=127:ascii_chunk+=char;continue
            if ascii_chunk:chunks.append(literal(ascii_chunk));ascii_chunk=''
            chunks.append('(chr '+str(ord(char))+')')
        if ascii_chunk:chunks.append(literal(ascii_chunk))
        return '(strcat '+' '.join(chunks)+')'
    return '"'+value.replace('"','\\"')+'"'

def plot_options(mode='fit',scale_denominator=None,plot_window_mm=None,paper_size_mm=None,orientation='landscape',lineweights=True,scale_proof=None,paper_name='',pdf=True):
    """Normalized reviewed plot contract; reject invalid options before any job."""
    def numbers(value,count,label):
        if not isinstance(value,(list,tuple)) or len(value)!=count or any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>1e9 for x in value):raise ValueError(label+' must contain finite bounded numbers')
        return [float(x) for x in value]
    if mode not in ('fit','fixed') or orientation not in ('landscape','portrait') or type(lineweights) is not bool:raise ValueError('Invalid plot mode/orientation/lineweights')
    if not isinstance(paper_name,str) or len(paper_name)>200:raise ValueError('Invalid paper name')
    literal(paper_name)
    window=None if plot_window_mm is None else numbers(plot_window_mm,4,'plot_window_mm')
    if window and (window[2]<=window[0] or window[3]<=window[1]):raise ValueError('Plot window must have positive width and height')
    paper=None if paper_size_mm is None else numbers(paper_size_mm,2,'paper_size_mm')
    if paper and (any(x<10 or x>5000 for x in paper) or (orientation=='landscape' and paper[0]<paper[1]) or (orientation=='portrait' and paper[0]>paper[1])):raise ValueError('Paper size must be positive millimetres in the selected orientation')
    if mode=='fixed':
        if type(scale_denominator) not in (int,float) or not math.isfinite(scale_denominator) or not 1<=scale_denominator<=100000:raise ValueError('Fixed scale_denominator must be finite and 1..100000')
        if not paper_name.strip() or paper is None or window is None:raise ValueError('Fixed plotting requires explicit paper_name, paper_size_mm and plot_window_mm')
        scale_denominator=float(scale_denominator)
        if (window[2]-window[0])/scale_denominator>paper[0] or (window[3]-window[1])/scale_denominator>paper[1]:raise ValueError('Fixed plot window does not fit the declared physical paper; use a larger paper or reviewed window')
    elif scale_denominator is not None or scale_proof is not None:raise ValueError('A scale denominator/proof requires fixed plot mode; fit is not a physical scale promise')
    proof=None
    if scale_proof is not None:
        if not isinstance(scale_proof,dict) or set(scale_proof)!={'line_mm','color_rgb','tolerance_mm'}:raise ValueError('scale_proof requires exactly line_mm, color_rgb and tolerance_mm')
        line=numbers(scale_proof['line_mm'],4,'scale_proof.line_mm');rgb=scale_proof['color_rgb'];tolerance=scale_proof['tolerance_mm']
        if math.hypot(line[2]-line[0],line[3]-line[1])<=0:raise ValueError('Proof line must have positive model length')
        if not isinstance(rgb,list) or len(rgb)!=3 or any(type(x) is not int or not 0<=x<=255 for x in rgb):raise ValueError('Proof color_rgb requires three byte integers')
        if type(tolerance) not in (int,float) or not math.isfinite(tolerance) or not 0<tolerance<=0.2:raise ValueError('Proof tolerance_mm must be finite and at most 0.2mm')
        proof={'line_mm':line,'color_rgb':rgb,'tolerance_mm':float(tolerance)}
    if type(pdf) is not bool:raise ValueError('pdf must be boolean')
    if not pdf and (mode!='fit' or window or paper or paper_name or orientation!='landscape' or not lineweights):raise ValueError('Plot options require PDF output')
    return {'mode':mode,'scale_denominator':scale_denominator,'window_mm':window,'paper_size_mm':paper,'orientation':orientation,'lineweights':lineweights,'scale_proof':proof}

def reviewed_plot(job):
    if job.get('schema_version')=='archjia-cad-file-job/1':return None
    value=job.get('plot')
    if not isinstance(value,dict) or set(value)!={'mode','scale_denominator','window_mm','paper_size_mm','orientation','lineweights','scale_proof'}:raise ValueError('Invalid reviewed plot contract')
    normalized=plot_options(value['mode'],value['scale_denominator'],value['window_mm'],value['paper_size_mm'],value['orientation'],value['lineweights'],value['scale_proof'],job['paper_name'],job['pdf'])
    if normalized!=value:raise ValueError('Plot contract is not normalized')
    return normalized

def script_for(job):
    f=Path(job['folder'])
    plot=reviewed_plot(job)
    quote=lambda value:literal(value,unicode_expression=plot is not None)
    lines=['(setvar "FILEDIA" 0)','(setvar "CMDDIA" 0)','(setvar "BACKGROUNDPLOT" 0)']
    if plot and any(ord(c)>127 for c in str(f)+job['paper_name']):
        # SCR input is locale-decoded by some releases. Keep its bytes ASCII,
        # construct Unicode strings inside the existing LISP engine, and never
        # change the registry-persisted LISPSYS setting to make a job succeed.
        lines+=['(if (not (member (getvar "LISPSYS") \'(1 2))) (progn (princ "ARCHJIA_UNICODE_LISP_REQUIRED") (command "_.QUIT" "_N")))']
    if plot and plot['mode']=='fixed':
        lines+=['(if (/= (getvar "INSUNITS") 4) (progn (princ "ARCHJIA_PLOT_MM_UNITS_REQUIRED") (command "_.QUIT" "_N")))',
                '(command "_.UCS" "_World")','(command "_.PLAN" "_World")']
    lines += [
        '(command "_.REGENALL")',
        '(command "_.SAVEAS" "2018" '+quote(f/'model.dwg')+')',
        '(command "_.DXFOUT" '+quote(f/'readback.dxf')+' "16")']
    if job['pdf']:
        args=['_.-PLOT','_Y','Model','DWG To PDF.pc3',job['paper_name'],'_M','_L' if not plot or plot['orientation']=='landscape' else '_P','_N']
        if plot and plot['window_mm']:
            x0,y0,x1,y1=plot['window_mm'];args+=['_W',format(x0,'.12g')+','+format(y0,'.12g'),format(x1,'.12g')+','+format(y1,'.12g')]
        else:args+=['_E']
        args+=['1='+format(plot['scale_denominator'],'.12g') if plot and plot['mode']=='fixed' else '_F','_C','_N','.','_Y' if not plot or plot['lineweights'] else '_N','_W',str(f/'sheet.pdf'),'_N','_Y']
        lines.append('(command '+' '.join(quote(x) for x in args)+')')
    return '\n'.join(lines+['(princ "ARCHJIA_FILE_JOB_COMPLETE")','(command "_.QUIT" "_N")',''])

def prepare(input_path,root=ROOT,pdf=True,paper_name='',plot_mode='fit',scale_denominator=None,plot_window_mm=None,paper_size_mm=None,orientation='landscape',lineweights=True,scale_proof=None):
    source=Path(input_path)
    if not source.is_absolute() or source.suffix.lower() not in ('.dxf','.dwg') or not source.is_file():raise ValueError('Use an existing absolute DWG or DXF')
    if source.stat().st_size>256*1024*1024:raise ValueError('Input exceeds 256 MiB')
    plot=plot_options(plot_mode,scale_denominator,plot_window_mm,paper_size_mm,orientation,lineweights,scale_proof,paper_name,pdf)
    folder=Path(root).resolve()/'jobs/cad-file'/uuid.uuid4().hex;folder.mkdir(parents=True)
    job={'schema_version':'archjia-cad-file-job/2','folder':str(folder),'input_path':str(source.resolve()),'input_sha256':digest(source),'pdf':pdf,'paper_name':paper_name,'plot':plot,
         'interactive_document_used':False,'plot_policy':'Explicit window and 1:'+str(scale_denominator)+' physical plot requested; paper and optional ruler are checked in the PDF.' if plot_mode=='fixed' else 'Fit to reviewed area; not a fixed physical scale promise.'}
    script=folder/'job.scr';script.write_text(script_for(job),encoding='utf-8',newline='\n');job['script_sha256']=digest(script)
    manifest=folder/'job.json';manifest.write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
    return {'ok':True,'manifest_path':str(manifest),'sha256':digest(manifest),'script_path':str(script),'script_sha256':job['script_sha256'],'host_executed':False}

def verify_executable(executable):
    exe=Path(executable).resolve()
    if os.name!='nt' or exe.name.casefold()!='accoreconsole.exe' or not exe.is_file():raise ValueError('Use an installed Windows accoreconsole.exe')
    q="'"+str(exe).replace("'","''")+"'"
    command='$ErrorActionPreference="Stop"; $s=Get-AuthenticodeSignature -LiteralPath '+q+'; @{status=[string]$s.Status;signer=$s.SignerCertificate.Subject} | ConvertTo-Json -Compress'
    shell=shutil.which('pwsh.exe') or shutil.which('powershell.exe')
    if not shell:raise ValueError('PowerShell is required for the native signature check')
    p=subprocess.run([shell,'-NoProfile','-NonInteractive','-Command',command],capture_output=True,timeout=20,creationflags=0x08000000)
    if p.returncode:raise ValueError('Native signature check could not run; no CAD process was launched')
    evidence=json.loads(p.stdout.decode('utf-8-sig'))
    if p.returncode or evidence['status']!='Valid' or 'Autodesk' not in (evidence.get('signer') or ''):raise ValueError('Core engine signature is not valid for Autodesk; repair the application installation')
    return {'path':str(exe),'sha256':digest(exe),'authenticode':evidence}

def run(manifest_path,sha256,executable,confirmed=False,timeout=180,root=ROOT):
    if confirmed is not True:raise ValueError('Explicit file-job intent is required')
    if type(timeout) is not int or not 1<=timeout<=3600:raise ValueError('Timeout must be 1..3600 seconds')
    manifest=Path(manifest_path).resolve();base=Path(root).resolve()/'jobs/cad-file'
    if manifest.name!='job.json' or not manifest.is_relative_to(base) or digest(manifest)!=sha256:raise ValueError('Review the exact owned manifest hash')
    job=json.loads(manifest.read_text(encoding='utf-8'));folder=manifest.parent
    if job.get('schema_version') not in ('archjia-cad-file-job/1','archjia-cad-file-job/2') or Path(job['folder']).resolve()!=folder:raise ValueError('Invalid job identity')
    plot=reviewed_plot(job)
    script=folder/'job.scr';source=Path(job['input_path'])
    if digest(source)!=job['input_sha256'] or digest(script)!=job['script_sha256'] or script.read_text(encoding='utf-8')!=script_for(job):raise ValueError('Prepared source or script changed; preserved without execution')
    outputs=[folder/'model.dwg',folder/'readback.dxf']+([folder/'sheet.pdf'] if job['pdf'] else [])
    if any(p.exists() for p in outputs):raise ValueError('An output already exists; inspect the previous job')
    preflight=inspect_artifacts(source)
    if not preflight.get('ok'):raise ValueError('Source DXF or artifact validation dependencies failed before execution: '+json.dumps(preflight,ensure_ascii=False))
    if plot and plot['mode']=='fixed' and preflight.get('source') is not None and preflight['source'].get('units')!=4:raise ValueError('Fixed plotting requires an explicitly millimetre DXF before execution')
    if plot and plot['scale_proof'] and source.suffix.lower()=='.dxf':
        proof_check=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B',str(Path(__file__).resolve()),'_ruler'],input=json.dumps({'source':str(source),'proof':plot['scale_proof']}).encode(),capture_output=True,timeout=60,creationflags=0x08000000 if os.name=='nt' else 0)
        if proof_check.returncode or not json.loads(proof_check.stdout.decode('utf-8-sig')).get('ok'):raise ValueError('Unique source calibration LINE/color could not be verified before execution')
    engine=verify_executable(executable)
    with (folder/'submitted.json').open('x',encoding='utf-8') as f:json.dump({'engine':engine,'manifest_sha256':sha256,'automatic_replay':False,'validation_preflight':preflight},f,ensure_ascii=False,indent=2)
    with (folder/'stdout.raw').open('xb') as out,(folder/'stderr.raw').open('xb') as err:
        p=subprocess.Popen([engine['path'],'/i',str(source),'/s',str(script)],cwd=str(folder),stdin=subprocess.DEVNULL,stdout=out,stderr=err,creationflags=0x08000000)
        (folder/'process.json').write_text(json.dumps({'process_id':p.pid,'interactive_document_used':False}))
        try:code=p.wait(timeout)
        except subprocess.TimeoutExpired:p.kill();p.wait();code='TIMEOUT'
    raw=(folder/'stdout.raw').read_bytes();log=raw.decode('utf-16-le',errors='replace') if raw.count(b'\0')>len(raw)//5 else raw.decode('utf-8',errors='replace')
    (folder/'stdout.txt').write_text(log,encoding='utf-8')
    artifacts=[{'path':str(x),'bytes':x.stat().st_size,'sha256':digest(x)} for x in outputs if x.is_file()]
    valid=len(artifacts)==len(outputs) and all(x['bytes']>0 for x in artifacts)
    if valid:
        valid=(folder/'model.dwg').read_bytes().startswith(b'AC1032')
        if job['pdf']:valid=valid and (folder/'sheet.pdf').read_bytes().startswith(b'%PDF-')
    validation={'ok':False,'error':'Native output files are missing, empty or have unexpected headers.'}
    if valid:
        try:validation=inspect_artifacts(source,folder/'readback.dxf',folder/'sheet.pdf' if job['pdf'] else None,plot=plot)
        except Exception as exc:validation={'ok':False,'error':type(exc).__name__+': '+str(exc)}
    (folder/'validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    result={'ok':code==0 and valid and validation.get('ok') is True and digest(source)==job['input_sha256'],'schema_version':'archjia-cad-file-result/1','returncode':code,'artifacts':artifacts,
        'validation':validation,'validation_path':str(folder/'validation.json'),
        'source_unchanged':digest(source)==job['input_sha256'],'interactive_document_used':False,'current_document_connected':False,'automatic_replay':False,'log_path':str(folder/'stdout.txt')}
    (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result

if __name__=='__main__':
    if sys.argv[1:]==['_ruler']:
        try:
            sys.path[:0]=[str(ROOT/'runtime/interop-site'),str(ROOT/'scripts')]
            from cad_pdf_validation import source_ruler
            v=json.load(sys.stdin);r=source_ruler(v['source'],v['proof'])
        except Exception as exc:r={'ok':False,'error':type(exc).__name__+': '+str(exc)}
        print(json.dumps(r,ensure_ascii=True));raise SystemExit(int(not r['ok']))
    if sys.argv[1:]==['_inspect']:
        try:r=_inspect_artifacts(json.load(sys.stdin))
        except Exception as exc:r={'ok':False,'error':type(exc).__name__+': '+str(exc)}
        sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(r,ensure_ascii=False,allow_nan=False));raise SystemExit(int(not r['ok']))
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='action',required=True)
    a=s.add_parser('prepare');a.add_argument('--input',type=Path,required=True);a.add_argument('--no-pdf',action='store_true');a.add_argument('--paper-name',default='')
    a.add_argument('--plot-mode',choices=['fit','fixed'],default='fit');a.add_argument('--scale-denominator',type=float);a.add_argument('--plot-window-mm',type=float,nargs=4);a.add_argument('--paper-size-mm',type=float,nargs=2)
    a.add_argument('--orientation',choices=['landscape','portrait'],default='landscape');a.add_argument('--no-lineweights',action='store_true');a.add_argument('--scale-proof',type=Path)
    a=s.add_parser('run');a.add_argument('--manifest',type=Path,required=True);a.add_argument('--sha256',required=True);a.add_argument('--executable',type=Path,required=True);a.add_argument('--confirmed',action='store_true');a.add_argument('--timeout',type=int,default=180)
    a=p.parse_args();sys.stdout.reconfigure(encoding='utf-8')
    try:r=prepare(a.input,pdf=not a.no_pdf,paper_name=a.paper_name,plot_mode=a.plot_mode,scale_denominator=a.scale_denominator,plot_window_mm=a.plot_window_mm,paper_size_mm=a.paper_size_mm,orientation=a.orientation,lineweights=not a.no_lineweights,scale_proof=json.loads(a.scale_proof.read_text(encoding='utf-8-sig')) if a.scale_proof else None) if a.action=='prepare' else run(a.manifest,a.sha256,a.executable,a.confirmed,a.timeout)
    except Exception as e:r={'ok':False,'error':str(e),'automatic_replay':False}
    print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(int(not r['ok']))
