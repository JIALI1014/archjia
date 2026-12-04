"""Image-tool/API handoff, immutable results and explicit design-image review.

No image provider is called here. The selected agent image tool or configured
image API performs generation; model files are never uploaded by this module.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib, json, re, shutil
from pathlib import Path
from core.task_jobs import new_job, job_path, ordinary

SCHEMA='archjia-ai-render-job/1'
CHECKS=('massing','floor_count','openings','balconies','camera','materials')
PROVIDERS=('agent-image-tool','image-api')

def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def read(path):
    path=ordinary(Path(path).absolute())
    if path.stat().st_size>4*1024*1024:raise ValueError('Render metadata exceeds 4 MiB')
    def pairs(items):
        obj={}
        for k,v in items:
            if k in obj:raise ValueError('Duplicate render metadata field')
            obj[k]=v
        return obj
    return json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=pairs,
                      parse_constant=lambda x:(_ for _ in ()).throw(ValueError('Non-finite metadata')))

def write(path,data):
    with Path(path).open('x',encoding='utf-8') as stream:
        json.dump(data,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')

def text(value,label,limit=300):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(ord(c)<32 and c not in '\n\t' for c in value):raise ValueError('Invalid '+label)
    return value

def ref(path):
    p=ordinary(Path(path).absolute())
    if not p.is_file():raise ValueError('Missing render source: '+str(p))
    return {'path':str(p),'sha256':sha(p)}

def check_ref(value):
    if not isinstance(value,dict) or set(value)!={'path','sha256'} or not re.fullmatch('[a-f0-9]{64}',str(value.get('sha256',''))):raise ValueError('Use an exact path/SHA-256 reference')
    p=ordinary(Path(value['path']).absolute())
    if not Path(value['path']).is_absolute() or not p.is_file() or sha(p)!=value['sha256']:raise ValueError('Render source or evidence changed: '+str(p))
    return p

def image(path):
    from scripts.presentation_workflow import image_info
    return image_info(path)

def preflight(provider='agent-image-tool'):
    if provider not in PROVIDERS:raise ValueError('Select an agent image tool or image API')
    return {'ok':True,'state':'EXTERNAL_GENERATOR_REQUIRED','provider':provider,
            'local_handoff_ready':True,'provider_generation_verified':False,'network_requests':0,
            'next_action':'Use the current agent image-edit tool with the prepared reference image.' if provider=='agent-image-tool' else 'Configure a real image-edit API in the executing client; use its response image and request ID. A text-only model API is insufficient.',
            'd5_role':'live-preview-only','final_ppt_render_source':'ai-image'}

def prepare(root,source_image,model_path,revision,view,style,design_constraints,provider='agent-image-tool',confirmed=False):
    if confirmed is not True:raise ValueError('Preparing new render files requires confirmed=true')
    text(revision,'revision',80);text(view,'view',120);text(style,'style',2000)
    if provider not in PROVIDERS:raise ValueError('Unsupported image generator route')
    if not isinstance(design_constraints,list) or not 1<=len(design_constraints)<=30:raise ValueError('Provide 1..30 design constraints')
    for rule in design_constraints:text(rule,'design constraint',400)
    source=ref(source_image);image(source['path']);model=ref(model_path)
    folder=new_job(root,'ai-render');dest=folder/('reference'+Path(source['path']).suffix.lower())
    shutil.copyfile(source['path'],dest)
    if sha(dest)!=source['sha256']:raise ValueError('Reference changed while copying')
    prompt=('Create an architectural presentation image from the attached native model view. '
            'Preserve its camera, composition, silhouette, floor count, structural grid, openings, '
            'balcony dimensions and roof profile. Do not invent extra floors, buildings or openings. '
            'Treat this as the same design revision, not a redesign. Visual direction: '+style+'\n'
            'Project constraints:\n'+'\n'.join('- '+r for r in design_constraints))
    data={'schema_version':SCHEMA,'created_at':datetime.now(timezone.utc).isoformat(),
          'revision':revision,'view':view,'style':style,'provider':provider,
          'model':model,'source_image':source,'reference_image':ref(dest),
          'design_constraints':design_constraints,'prompt':prompt,
          'output_role':'final-presentation-ai-image','d5_role':'live-preview-only',
          'model_upload_authorized_by_this_file':False,'provider_submitted':False}
    for r in (source,model):check_ref(r)
    write(folder/'job.json',data);(folder/'prompt.txt').write_text(prompt,encoding='utf-8')
    return {'ok':True,'state':'AWAITING_EXTERNAL_GENERATION','job_path':str(folder/'job.json'),
            'reference_image':str(dest),'prompt_path':str(folder/'prompt.txt'),'prompt':prompt,
            'provider_submitted':False,'image_generated':False,'network_requests':0}

def job(root,path):
    path=job_path(root,path)
    if path.name!='job.json':raise ValueError('Select a generated render job.json')
    data=read(path)
    if data.get('schema_version')!=SCHEMA or data.get('provider') not in PROVIDERS:raise ValueError('Invalid AI render job')
    for key in ('model','source_image','reference_image'):check_ref(data[key])
    return path,data

def record(root,job_path,result_image,provider_name,request_id,confirmed=False):
    if confirmed is not True:raise ValueError('Recording a generated image requires confirmed=true')
    path,data=job(root,job_path);text(provider_name,'provider name',120);text(request_id,'provider request ID',200)
    if (path.parent/'generation.json').exists() or (path.parent/'generation-started.json').exists():raise ValueError('A result/attempt already exists; preserve it and prepare a new attempt')
    result=ref(result_image);info=image(result['path'])
    if result['sha256'] in (data['source_image']['sha256'],data['reference_image']['sha256']):raise ValueError('A native viewport is not an AI-generated image')
    write(path.parent/'generation-started.json',{'input_image':result,'job':ref(path),'automatic_replay':False})
    dest=path.parent/('result'+Path(result['path']).suffix.lower())
    with Path(result['path']).open('rb') as source,dest.open('xb') as target:shutil.copyfileobj(source,target)
    if sha(dest)!=result['sha256']:raise ValueError('Generated image changed while copying')
    for key in ('model','source_image','reference_image'):check_ref(data[key])
    receipt={'schema_version':'archjia-ai-render-generation/1','job':ref(path),'revision':data['revision'],
             'image':ref(dest),'image_info':info,'provider_type':data['provider'],'provider_name':provider_name,
             'request_id':request_id,'recorded_at':datetime.now(timezone.utc).isoformat(),
             'provenance_basis':'Declared result of the named external image tool/API; not cryptographically authenticated provider execution.',
             'provider_execution_authenticated':False,'geometry_review_passed':False}
    write(path.parent/'generation.json',receipt)
    return {'ok':True,'state':'IMAGE_AWAITING_DESIGN_REVIEW','generation_path':str(path.parent/'generation.json'),'image_path':str(dest),'image_sha256':result['sha256']}

def review(root,job_path,image_sha256,reviewer,checks,statement,confirmed=False):
    if confirmed is not True:raise ValueError('Review requires actual comparison and confirmed=true')
    path,data=job(root,job_path);text(reviewer,'reviewer',120);text(statement,'review statement',2000)
    if not isinstance(checks,dict) or set(checks)!=set(CHECKS) or any(type(v) is not bool for v in checks.values()):raise ValueError('Review massing, floor_count, openings, balconies, camera and materials explicitly')
    generated=read(path.parent/'generation.json');check_ref(generated['job']);p=check_ref(generated['image'])
    if image_sha256!=generated['image']['sha256']:raise ValueError('Review does not bind the current generated image')
    if (path.parent/'review.json').exists():raise ValueError('Review already recorded; prepare a new attempt for changes')
    passed=all(checks.values())
    receipt={'schema_version':'archjia-ai-render-review/1','job':ref(path),'generation':ref(path.parent/'generation.json'),
             'revision':data['revision'],'image':ref(p),'reviewer':reviewer,'checks':checks,'statement':statement,
             'reviewed_at':datetime.now(timezone.utc).isoformat(),'geometry_review_passed':passed,
             'review_basis':'Explicit operator/agent visual comparison; not a native geometry measurement or authenticated provider response.'}
    write(path.parent/'review.json',receipt)
    return {'ok':passed,'state':'APPROVED_FOR_PRESENTATION' if passed else 'REJECTED_DESIGN_MISMATCH','review_path':str(path.parent/'review.json'),'review_sha256':sha(path.parent/'review.json')}

def validate_review(receipt_ref,image_path,revision):
    """Revalidate the complete hash chain at presentation plan/build time."""
    path=check_ref(receipt_ref);data=read(path)
    if data.get('schema_version')!='archjia-ai-render-review/1' or data.get('revision')!=revision or data.get('geometry_review_passed') is not True:raise ValueError('An approved AI image of this revision is required')
    if set(data.get('checks',{}))!=set(CHECKS) or any(v is not True for v in data['checks'].values()):raise ValueError('AI geometry review is incomplete')
    text(data.get('reviewer'),'reviewer',120);text(data.get('statement'),'statement',2000)
    jp=check_ref(data['job']);original=read(jp)
    if original.get('schema_version')!=SCHEMA or original.get('revision')!=revision:raise ValueError('AI render source revision differs')
    for key in ('model','source_image','reference_image'):check_ref(original[key])
    gp=check_ref(data['generation']);generation=read(gp)
    if generation.get('schema_version')!='archjia-ai-render-generation/1' or generation.get('revision')!=revision or generation.get('provider_type') not in PROVIDERS or generation.get('job')!=data['job'] or generation.get('image')!=data['image']:raise ValueError('AI generation/source chain differs')
    check_ref(generation['job']);check_ref(data['image'])
    if sha(image_path)!=data['image']['sha256']:raise ValueError('Presentation image differs from reviewed AI result')
    if data['image']['sha256']==original['source_image']['sha256']:raise ValueError('A source capture cannot be a generated result')
    return {'provider':generation['provider_name'],'request_id':generation['request_id'],'revision':revision,'reviewer':data['reviewer'],'provider_execution_authenticated':False}
