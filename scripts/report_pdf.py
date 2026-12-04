"""Local PDF pages to PNG for architectural presentation evidence.

PDFium runs in a bounded-time child process. This does not establish CAD drawing
scale, native document readiness or architectural correctness.
"""
from __future__ import annotations
import argparse, hashlib, json, math, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.task_jobs import ordinary, new_job, project_info

MAX_PAGES=32; MAX_PAGE_PIXELS=32_000_000; MAX_TOTAL_PIXELS=120_000_000
EXPECTED={'pypdfium2':'5.15.2','Pillow':'13.0.0'}

def sha(path):
    with Path(path).open('rb') as handle:return hashlib.file_digest(handle,'sha256').hexdigest()

def _json(path,value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')

def _call_worker(root,request,timeout):
    root=ordinary(Path(root).absolute()); python=ordinary(root/'runtime/python/python.exe');script=ordinary(root/'scripts/report_pdf.py')
    proc=subprocess.run([str(python),'-I','-B',str(script),'_worker','--worker-root',str(root)],input=json.dumps(request,allow_nan=False),capture_output=True,text=True,encoding='utf-8',timeout=timeout,check=False)
    try:result=json.loads(proc.stdout)
    except ValueError:raise ValueError('PDF worker failed without a valid result; returncode='+str(proc.returncode))
    if proc.returncode or result.get('ok') is not True:raise ValueError(result.get('error','PDF worker failed'))
    return result

def preflight(root=ROOT):
    root=Path(root).absolute();required=('runtime/python/python.exe','scripts/report_pdf.py','runtime/interop-site/pypdfium2/__init__.py','runtime/interop-site/PIL/__init__.py','runtime/interop-site/pypdf/__init__.py')
    missing=[name for name in required if not (root/name).is_file()]
    result={'ok':False,'state':'MISSING_DEPENDENCY' if missing else 'CHECKING','missing':missing,'expected_versions':EXPECTED,'global_python_fallback':False,'network_requests':0,'native_cad_connection_verified':False,'physical_drawing_scale_verified':False}
    if missing:return result
    try:
        checked=_call_worker(root,{'operation':'preflight'},25)
        result.update(ok=True,state='LOCAL_PDF_RASTER_READY',details=checked)
    except Exception as error:result.update(state='DEPENDENCY_ERROR',error=str(error))
    return result

def _args(source_path,pages,dpi):
    source=Path(source_path)
    if not source.is_absolute() or source.suffix.lower()!='.pdf':raise ValueError('source_path must be an absolute local .pdf path')
    source=ordinary(source)
    if not source.is_file() or not 8<=source.stat().st_size<=256*1024*1024:raise ValueError('Select an existing PDF of at most 256 MiB')
    with source.open('rb') as stream:
        if stream.read(5)!=b'%PDF-':raise ValueError('Source is not a PDF')
    pages=[1] if pages is None else pages
    if not isinstance(pages,list) or not 1<=len(pages)<=MAX_PAGES or any(type(page) is not int or page<1 for page in pages) or len(pages)!=len(set(pages)):raise ValueError('pages must contain 1..32 unique positive one-based page numbers')
    if type(dpi) not in (int,float) or not math.isfinite(dpi) or not 72<=dpi<=300:raise ValueError('dpi must be 72..300')
    return source,pages,dpi

def render(source_path,output_dir=None,pages=None,dpi=144,confirmed=False,root=ROOT):
    if confirmed is not True:raise ValueError('Rendering PDF pages creates local files; confirmed=true is required')
    source,pages,dpi=_args(source_path,pages,dpi)
    project_info(root)
    folder=None
    if output_dir is not None:
        folder=Path(output_dir)
        if not folder.is_absolute():raise ValueError('output_dir must be an absolute NEW directory')
        folder=ordinary(folder)
        if folder.exists():raise ValueError('Refusing existing output directory')
    ready=preflight(root)
    if not ready['ok']:return ready
    original=sha(source)
    inspected=_call_worker(root,{'operation':'inspect','source_path':str(source),'pages':pages,'dpi':dpi},40)
    if sha(source)!=original:raise ValueError('PDF source changed during inspection')
    if folder is None:folder=new_job(root,'report-pdf')
    else:
        folder.parent.mkdir(parents=True,exist_ok=True);ordinary(folder.parent);folder.mkdir(exist_ok=False)
    result=_call_worker(root,{'operation':'render','source_path':str(source),'pages':pages,'dpi':dpi,'output_dir':str(folder)},180)
    if sha(source)!=original:raise ValueError('PDF source changed while rendering; inspect new output, no automatic replay')
    receipt={'ok':True,'state':'PDF_PAGES_READY','schema_version':'archjia-report-pdf/1','source_path':str(source),'source_sha256':original,'source_pdf_preserved':True,'page_count':inspected['page_count'],'selected_pages':pages,'dpi':dpi,'folder':str(folder),'images':result['images'],'receipt_path':str(folder/'receipt.json'),'physical_drawing_scale_verified':False,'native_cad_connection_verified':False,'host_model_modified':False,'network_requests':0,'backend':result['backend'],'scope':'Selected original PDF pages rasterized locally; not CAD scale or document certification.'}
    _json(folder/'receipt.json',receipt);return receipt

def _load_backend(root):
    site=ordinary(Path(root).absolute()/'runtime/interop-site');sys.path.insert(0,str(site))
    import pypdfium2 as pdfium
    import PIL
    from PIL import Image
    import pypdf
    for module in (pdfium,PIL,pypdf):
        if not Path(module.__file__).resolve().is_relative_to(site.resolve()):raise ValueError('PDF backend imported outside the bundled interop site')
    version=str(pdfium.PYPDFIUM_INFO.version)
    if version!=EXPECTED['pypdfium2'] or PIL.__version__!=EXPECTED['Pillow']:raise ValueError('PDF backend differs from pinned release versions')
    return pdfium,Image,pypdf,{'pypdfium2':version,'Pillow':PIL.__version__,'PDFium':str(pdfium.PDFIUM_INFO.version)}

def _worker(root,request):
    pdfium,Image,pypdf,versions=_load_backend(root)
    if request.get('operation')=='preflight':
        doc=pdfium.PdfDocument.new();doc.close();image=Image.new('RGB',(2,2));image.close()
        return {'ok':True,'versions':versions,'native_pdfium_loaded':True,'bundled_site_verified':True,'network_requests':0}
    source,pages,dpi=_args(request['source_path'],request['pages'],request['dpi'])
    reader=pypdf.PdfReader(source,strict=True)
    if reader.is_encrypted:raise ValueError('Encrypted PDFs are not accepted; provide an authorized unencrypted export')
    count=len(reader.pages)
    if any(number>count for number in pages):raise ValueError('Selected page exceeds PDF page count '+str(count))
    document=pdfium.PdfDocument(str(source));info=[];total=0
    try:
        if len(document)!=count:raise ValueError('PDF parsers disagree on page count')
        for number in pages:
            page=document[number-1]
            try:
                width,height=page.get_size();pixels=(math.ceil(width*dpi/72),math.ceil(height*dpi/72))
                if not all(math.isfinite(v) and v>0 for v in (width,height)) or pixels[0]*pixels[1]>MAX_PAGE_PIXELS or max(pixels)>20000:raise ValueError('PDF page exceeds pixel budget; choose a lower DPI')
                total+=pixels[0]*pixels[1]
                if total>MAX_TOTAL_PIXELS:raise ValueError('Selected pages exceed total pixel budget')
                info.append({'page':number,'page_width_points':width,'page_height_points':height,'expected_width_px':pixels[0],'expected_height_px':pixels[1]})
            finally:page.close()
        if request['operation']=='inspect':return {'ok':True,'page_count':count,'pages':info,'backend':versions}
        if request['operation']!='render':raise ValueError('Unknown PDF operation')
        folder=ordinary(Path(request['output_dir']))
        if not folder.is_dir() or list(folder.iterdir()):raise ValueError('PDF worker requires an empty new output directory')
        images=[]
        for pageinfo in info:
            page=document[pageinfo['page']-1];bitmap=None;image=None
            try:
                bitmap=page.render(scale=dpi/72);image=bitmap.to_pil()
                target=folder/('page-'+str(pageinfo['page']).zfill(4)+'.png')
                image.save(target,format='PNG')
                with Image.open(target) as verified:
                    verified.load();width,height=verified.size
                    if abs(width-pageinfo['expected_width_px'])>1 or abs(height-pageinfo['expected_height_px'])>1:raise ValueError('Rendered PNG dimensions disagree with requested page/DPI')
                images.append({**pageinfo,'path':str(target),'width_px':width,'height_px':height,'sha256':sha(target),'kind':'pdf-page','scale_note':'Rasterized page image; original CAD/print scale is not verified'})
            finally:
                if image:image.close()
                if bitmap:bitmap.close()
                page.close()
        return {'ok':True,'page_count':count,'images':images,'backend':versions}
    finally:document.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('preflight','render','_worker'));parser.add_argument('--source',type=Path);parser.add_argument('--output-dir',type=Path);parser.add_argument('--pages',type=int,nargs='+',default=[1]);parser.add_argument('--dpi',type=float,default=144);parser.add_argument('--confirmed',action='store_true');parser.add_argument('--worker-root',type=Path);args=parser.parse_args()
    if args.action=='_worker':return _worker(args.worker_root,json.load(sys.stdin))
    if args.action=='preflight':return preflight()
    return render(args.source,args.output_dir,args.pages,args.dpi,args.confirmed)

if __name__=='__main__':
    sys.dont_write_bytecode=True;sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'state':'FAILED','error':str(error),'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));raise SystemExit(0 if result.get('ok') else 2 if result.get('state')=='MISSING_DEPENDENCY' else 1)
