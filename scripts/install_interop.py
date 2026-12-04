"""Install hash-verified wheels for the tested offline DXF/IDS core only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib,json,stat,sys,urllib.request,zipfile
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
PINS={'ezdxf':'1.4.5','ifctester':'0.9.0'}
CORE=('ezdxf','ifctester','fonttools','xmlschema','elementpath','pytest','iniconfig','packaging','pluggy','pygments','colorama','pypdf')

def fetch(url,limit):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ArchJIA-Interop/0.4'}),timeout=25) as response:data=response.read(limit+1)
    if len(data)>limit:raise RuntimeError('Artifact exceeds size limit')
    return data

def package(name):
    suffix=('/'+PINS[name]) if name in PINS else ''
    meta=json.loads(fetch('https://pypi.org/pypi/'+name+suffix+'/json',8*1024*1024))
    wheels=[x for x in meta['urls'] if x['filename'].endswith('.whl') and not x.get('yanked')]
    choices=[x for x in wheels if 'cp313-cp313-win_amd64' in x['filename']]
    if not choices:choices=[x for x in wheels if x['filename'].endswith(('py3-none-any.whl','py2.py3-none-any.whl'))]
    if not choices:raise RuntimeError('No supported wheel: '+name)
    artifact=sorted(choices,key=lambda x:x['filename'])[0]
    archive=ROOT/'tools/packages/interop'/artifact['filename'];archive.parent.mkdir(parents=True,exist_ok=True)
    data=archive.read_bytes() if archive.exists() else fetch(artifact['url'],25*1024*1024)
    if hashlib.sha256(data).hexdigest()!=artifact['digests']['sha256']:raise RuntimeError('Wheel digest mismatch: '+name)
    if not archive.exists():archive.write_bytes(data)
    return {'name':name,'version':meta['info']['version'],'url':artifact['url'],'sha256':artifact['digests']['sha256'],
        'wheel':str(archive),'license':meta['info'].get('license_expression') or meta['info'].get('license'),
        'requires_dist':meta['info'].get('requires_dist',[])}

def main():
    target=ROOT/'runtime/interop-site';target.mkdir(parents=True,exist_ok=True)
    lock=ROOT/'runtime/interop-lock.json'
    if lock.is_file():
        PINS.update({item['name']:item['version'] for item in json.loads(lock.read_text(encoding='utf-8'))['packages']})
    with ThreadPoolExecutor(max_workers=4) as pool:records=list(pool.map(package,CORE))
    for record in records:
        with zipfile.ZipFile(record['wheel']) as wheel:
            for member in wheel.infolist():
                rel=PurePosixPath(member.filename)
                if rel.is_absolute() or '..' in rel.parts or '\\' in member.filename or stat.S_ISLNK(member.external_attr>>16):raise RuntimeError('Unsafe wheel entry')
                path=target.joinpath(*rel.parts)
                if not path.resolve().is_relative_to(target.resolve()):raise RuntimeError('Wheel entry escaped target')
                if member.is_dir():path.mkdir(parents=True,exist_ok=True);continue
                raw=wheel.read(member)
                if path.exists() and path.read_bytes()!=raw:raise RuntimeError('Different existing package file preserved: '+str(rel))
                path.parent.mkdir(parents=True,exist_ok=True)
                if not path.exists():path.write_bytes(raw)
    result={'scope':'Tested DXF and IDS Python core; optional web/BCF/ODS applications and their dependencies are not installed',
        'recorded_at':datetime.now(timezone.utc).isoformat(),'site':str(target),'packages':records,
        'existing_runtime_dependencies':['ifcopenshell','numpy','shapely','python-dateutil','typing_extensions','pyparsing'],
        'wheel_integrity':'SHA-256 verified against HTTPS PyPI metadata','host_applications_modified':False}
    (ROOT/'runtime/interop-lock.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'packages':[{k:x[k] for k in ('name','version','sha256')} for x in records]}))
if __name__=='__main__':main()
