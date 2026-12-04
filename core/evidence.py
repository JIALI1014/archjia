"""Hash-bound source evidence, with explicit authority metadata and no legal conclusions."""
from pathlib import Path
from datetime import datetime,timezone,date
import hashlib,json,mimetypes,re,urllib.parse,urllib.request,uuid

MAX_BYTES=50_000_000

def authority_url(url,selected_hosts=()):
    if not isinstance(url,str):return False
    parsed=urllib.parse.urlsplit(url);host=(parsed.hostname or '').lower()
    return bool(parsed.scheme=='https' and host and not parsed.username and not parsed.password and not parsed.fragment and
        (host in {str(h).lower() for h in selected_hosts} or host.endswith(('.go.jp','.lg.jp','.gov.cn','.gov'))))

def load(folder):return json.loads((Path(folder)/'evidence.json').read_text(encoding='utf-8'))
def write(folder,data):
    path=Path(folder)/'evidence.json';temp=path.with_name('evidence.'+uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)

def init(folder,jurisdiction,effective_date):
    if not isinstance(jurisdiction,str) or not jurisdiction.strip():raise ValueError('A project jurisdiction is required')
    date.fromisoformat(effective_date)
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    if (folder/'evidence.json').exists():raise ValueError('Evidence bundle already exists')
    data={'schema_version':'archjia-evidence/1','jurisdiction':jurisdiction,'design_effective_date':effective_date,
        'created_at':datetime.now(timezone.utc).isoformat(),'sources':[],'legal_compliance_verified':False,
        'unresolved':['Confirm current authority and applicable local rules; bind every design check to exact clauses/pages.']}
    write(folder,data);return data

def attach(folder,path,source_url,authority,locator,identifier=None,title=None,effective_date=None,version='current at retrieval',content_type=None,final_url=None,selected_hosts=()):
    folder=Path(folder).resolve();bundle=load(folder);source=Path(path).resolve()
    if not source.is_file() or source.stat().st_size>MAX_BYTES:raise ValueError('Evidence must be a local file at most 50,000,000 bytes')
    identifier=identifier or uuid.uuid4().hex
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',identifier):raise ValueError('Invalid evidence ID')
    if any(s['id']==identifier for s in bundle['sources']):raise ValueError('Duplicate evidence ID')
    if effective_date:date.fromisoformat(effective_date)
    data=source.read_bytes();extension=source.suffix.lower() if re.fullmatch(r'\.[a-z0-9]{1,8}',source.suffix.lower()) else '.bin'
    relative='sources/'+identifier+extension;target=folder/relative;target.parent.mkdir(exist_ok=True)
    with target.open('xb') as output:output.write(data)
    record={'id':identifier,'path':relative,'source_url':source_url,'authority':authority,'locator':locator,'title':title,'effective_date':effective_date,
        'version':version,'jurisdiction':bundle['jurisdiction'],'final_url':final_url or source_url,
        'content_type':content_type or mimetypes.guess_type(source.name)[0] or 'application/octet-stream',
        'selected_authority_hosts':list(selected_hosts),'retrieved_at':datetime.now(timezone.utc).isoformat(),'verification':'PENDING_HUMAN_REVIEW',
        'metadata_status':'COMPLETE_FOR_REVIEW' if all((source_url,authority,locator,title,effective_date)) else 'UNVERIFIED',
        'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'recorded_at':datetime.now(timezone.utc).isoformat()}
    bundle['sources'].append(record);write(folder,bundle);return record

def fetch(folder,url,authority,locator,allowed_hosts,identifier=None,title=None,effective_date=None,version='current at retrieval',timeout=30,max_bytes=MAX_BYTES):
    parsed=urllib.parse.urlsplit(url)
    hosts={str(x).lower() for x in allowed_hosts}
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.fragment or parsed.hostname not in hosts:raise ValueError('Evidence URL must use HTTPS on an explicitly selected authority host')
    if type(timeout) is not int or not 1<=timeout<=120 or type(max_bytes) is not int or not 1<=max_bytes<=MAX_BYTES:raise ValueError('Use timeout 1..120 seconds and max_bytes 1..50,000,000')
    class AuthorityRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,newurl):
            target=urllib.parse.urlsplit(newurl)
            if target.scheme!='https' or target.username or target.password or target.fragment or target.hostname not in hosts:raise ValueError('Redirect left the selected authority hosts')
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    opener=urllib.request.build_opener(AuthorityRedirect())
    with opener.open(urllib.request.Request(url,headers={'User-Agent':'ArchJIA-Evidence/0.4'}),timeout=timeout) as reply:
        data=reply.read(max_bytes+1);final_url=reply.geturl();content_type=reply.headers.get('Content-Type','application/octet-stream')
    if not authority_url(final_url,hosts):raise ValueError('Final URL left the selected authority hosts')
    if len(data)>max_bytes:raise ValueError('Evidence exceeds configured byte limit')
    suffix=mimetypes.guess_extension(content_type.split(';',1)[0].strip()) or Path(urllib.parse.urlsplit(final_url).path).suffix
    suffix=suffix if re.fullmatch(r'\.[a-zA-Z0-9]{1,8}',suffix or '') else '.bin'
    folder=Path(folder);temporary=folder/('download-'+uuid.uuid4().hex+suffix)
    temporary.write_bytes(data)
    try:return attach(folder,temporary,url,authority,locator,identifier,title,effective_date,version,content_type,final_url,sorted(hosts))
    finally:temporary.unlink(missing_ok=True)

def verify(folder):
    folder=Path(folder).resolve();bundle=load(folder);failures=[];issues=[];seen=set()
    if bundle.get('schema_version')!='archjia-evidence/1':issues.append('Unsupported evidence bundle schema')
    if not bundle.get('jurisdiction'):issues.append('Missing bundle jurisdiction')
    for i,record in enumerate(bundle['sources']):
        label='sources['+str(i)+']'
        for field in ('id','authority','title','effective_date','locator','source_url','path','sha256'):
            if not isinstance(record.get(field),str) or not record[field].strip():issues.append(label+'.'+field+' is missing')
        identifier=record.get('id')
        if identifier in seen:issues.append(label+' duplicates source ID')
        seen.add(identifier)
        try:date.fromisoformat(record.get('effective_date',''))
        except (ValueError,TypeError):issues.append(label+'.effective_date is invalid')
        if not authority_url(record.get('source_url'),record.get('selected_authority_hosts',[])):issues.append(label+'.source_url is not a recognized or explicitly selected authority HTTPS URL')
        if not authority_url(record.get('final_url',record.get('source_url')),record.get('selected_authority_hosts',[])):issues.append(label+'.final_url leaves selected authority hosts')
        path=(folder/str(record.get('path',''))).resolve()
        if not path.is_relative_to(folder) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record.get('sha256'):failures.append(identifier);issues.append(label+' source path/hash mismatch')
    return {'ok':not issues,'integrity_ok':not failures,'status':'INVALID' if issues else 'VALID' if bundle['sources'] else 'UNVERIFIED','source_count':len(bundle['sources']),'hash_failures':failures,'issues':issues,
        'legal_compliance_verified':False,'unresolved':bundle.get('unresolved',[]),'scope':'Source integrity and traceability; no current-law or design-compliance conclusion.'}
