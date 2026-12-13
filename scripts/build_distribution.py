"""Build and verify a clean ArchJIA recipient bundle from an explicit allowlist.

No developer state, host application, Autodesk SDK or user model is copied.
The manifest authenticates bytes against a separately supplied checksum, not
publisher identity. Installation creates new machine-local configuration.
"""
from __future__ import annotations
import argparse,base64,collections,csv,email.parser,hashlib,io,json,os,re,shutil,stat,subprocess,sys,uuid,zipfile,zlib
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import package_layout
SOURCE_DIRS=('core','extensions','mcp','scripts','skills','docs','assets')
RUNTIME_DIRS=('python','site-packages','interop-site','backends-site','backend-licenses','pascal','provider-artifacts','node')
PRESENTATION_FILES=frozenset(('package.json','package-lock.json','source-lock.json','LICENSE-PptxGenJS.txt','build.cjs'))
ADAPTED_SKILLS=('archjia-sketchup-design','archjia-blender-visuals','archjia-slide-design')
ROOT_FILES=('AGENTS.md','README.md','LICENSE','NOTICE','THIRD_PARTY_NOTICES.md','requirements.optional.lock.txt','ArchJIA.Setup.ps1','ArchJIA.AutoConfigure.ps1')
SKIP_PARTS=frozenset(('.git','.svn','__pycache__','.pytest_cache','.mypy_cache','node_cache','.agents','_audit','jobs','state'))
SKILL_AUDITS=frozenset(('validation.json','quick-validation.json','behavior-validation.json'))
MANIFEST='package-manifest.json';CHECKSUMS='checksums.sha256';SBOM='sbom.spdx.json'
META=frozenset((MANIFEST,CHECKSUMS))
FORBIDDEN_HOSTS=frozenset(('acad.exe','accoreconsole.exe','rhino.exe','sketchup.exe','revit.exe','blender.exe','revitapi.dll','revitapiui.dll'))
TEXT_SUFFIXES=frozenset(('.py','.rb','.cs','.ps1','.cmd','.json','.md','.txt','.toml','.xml','.addin','.csproj','.html','.yaml','.yml','.pth','.lock','.js','.mjs','.cjs'))

def digest(data):return hashlib.sha256(data).hexdigest()
def read_json(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def encoded(data):return (json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+'\n').encode('utf-8')
def linked(path):
 try:s=path.lstat()
 except FileNotFoundError:return False
 return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0)&0x400)
def relative(value):
 p=PurePosixPath(value)
 if not value or p.is_absolute() or p.as_posix()!=value or '\\' in value or any(x in ('.','..') or re.search(r'[<>:"|?*\x00-\x1f]',x) or re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',x,re.I) or x.endswith((' ','.')) for x in p.parts):raise ValueError('Unsafe package path: '+value)
 return p
def under(root,value):
 p=root
 for item in relative(value).parts:
  p=p/item
  if linked(p):raise ValueError('Package links/reparse points are refused: '+value)
 if not p.resolve().is_relative_to(root.resolve()):raise ValueError('Package path escapes root')
 return p
def iter_files(root):
 if linked(root):raise ValueError('Source root is linked: '+str(root))
 if not root.is_dir():return
 for parent,dirs,files in os.walk(root,followlinks=False):
  parent=Path(parent)
  for d in list(dirs):
   if d in SKIP_PARTS:dirs.remove(d);continue
   if linked(parent/d):raise ValueError('Included source contains a linked directory: '+str(parent/d))
  dirs.sort()
  for name in sorted(files):
   p=parent/name
   if linked(p):raise ValueError('Included source contains a linked file: '+str(p))
   if p.suffix.casefold() in ('.pyc','.pyo','.log','.bak','.skb','.3dmbak','.blend1','.pdb') or name.endswith(('.incomplete','.part','.tmp')):continue
   yield p

def _relativize(value,source):
 """Metadata-only path conversion; executable source is never blanket replaced."""
 if isinstance(value,dict):return {k:_relativize(v,source) for k,v in value.items()}
 if isinstance(value,list):return [_relativize(v,source) for v in value]
 if isinstance(value,str):
  normalized=value.replace('\\','/');prefix=str(source).replace('\\','/').rstrip('/')
  if normalized.casefold().startswith(prefix.casefold()+'/'):return normalized[len(prefix)+1:]
 return value

def _inventory(root,version,flavor):
 python=root/'runtime/python/python.exe'
 response=subprocess.run([str(python),'-B',str(root/'scripts/archjia.py'),'--list-tools'],cwd=str(root),capture_output=True,timeout=45,
  env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1'},creationflags=0x08000000 if os.name=='nt' else 0)
 if response.returncode:raise ValueError('Live catalog failed; no release documentation generated')
 tools=json.loads(response.stdout.decode('utf-8-sig'))['tools'];names=sorted(row['name'] for row in tools)
 if len(set(names))!=len(names):raise ValueError('Duplicate live tool names')
 skills=sorted(p.name for p in (root/'skills').iterdir() if (p/'SKILL.md').is_file())
 return {'schema_version':'archjia-build-inventory/1','product':'ArchJIA','version':version,'flavor':flavor,'tool_count':len(names),
  'skill_count':len(skills),'tool_names':names,'skill_names':skills,'optional_groups_bundled':list(package_layout.flavor_groups(flavor)),
  'catalog_sha256':digest(encoded(sorted(tools,key=lambda row:row['name']))),'scope':'Static catalog and packaged components; not native host readiness.'}

def _release_metadata(version,flavor):
 return {'schema_version':'archjia-release/1','product':'ArchJIA','name':'ArchJIA 新手小白配置包','version':version,'platform':'windows-x64',
  'channel':'developer-preview','flavor':flavor,'portable_initialization':not flavor.startswith('optional-'),'credentials_included':False,
  'developer_models_included':False,'host_applications_included':False,'requires_host_document_handshake':True,
  'bridge_protocol':'archjia.bridge/1','project_config_contract':'archjia-project-config/1','managed_layout_version':1,
  'python_abi':package_layout.ABI,'runtime_cohort':'code-python-node-native-slot/1','native_document_handshake_required':True}

def _python_info(root):
 response=subprocess.run([str(root/'runtime/python/python.exe'),'-B','-c','import sys,zlib,json;print(json.dumps({"version":sys.version.split()[0],"zlib":zlib.ZLIB_RUNTIME_VERSION,"abi":sys.implementation.cache_tag}))'],capture_output=True,timeout=15,creationflags=0x08000000 if os.name=='nt' else 0)
 if response.returncode:raise ValueError('Bundled Python build probe failed')
 info=json.loads(response.stdout.decode('utf-8-sig'))
 if info['version']!=sys.version.split()[0] or info['zlib']!=zlib.ZLIB_RUNTIME_VERSION or info['abi']!='cpython-313':raise ValueError('Build with this source bundle Python/zlib toolchain for reproducible archives')
 return info

def select_files(root=ROOT,overlay=None,version='0.10.0-preview',include_runtime=True,flavor='full',release_evidence=None):
 if flavor not in package_layout.FLAVORS:raise ValueError('Unknown release flavor')
 root=Path(root).resolve();selected={}
 if overlay is None and (root/'assets/distribution').is_dir():overlay=root/'assets/distribution'
 def put(path,data=None):
  rel=path.relative_to(root).as_posix();relative(rel)
  selected[rel]=path if data is None else data
 for directory in SOURCE_DIRS:
  for p in iter_files(root/directory):
   rel=p.relative_to(root).as_posix()
   if rel.startswith('assets/distribution/') or p.name in SKILL_AUDITS or p.name=='direct_url.json':continue
   put(p)
 for p in root.glob('*.cmd'):put(p)
 for name in ROOT_FILES:
  p=root/name
  if p.is_file():put(p)
 # Bridges excluding generated reference trees; only known own build artifacts
 # are added below. Never infer ownership from an arbitrary .dll extension.
 for p in iter_files(root/'bridges'):
  rel=p.relative_to(root).as_posix()
  if rel.startswith(('bridges/revit/reference-builds/','bridges/revit/deployment/')):continue
  if p.suffix.lower() in ('.cs','.py','.ps1','.rb','.md','.csproj','.addin','.json'):put(p)
 for base in ('bridges/revit/reference-builds','bridges/revit/deployment'):
  for receipt in sorted((root/base).glob('*/build-receipt.json')):
   info=read_json(receipt);directory=receipt.parent
   assemblies=[p for p in (directory/'bin/ArchJIA.Revit.dll',directory/'ArchJIA.Revit.dll') if p.is_file()]
   if not assemblies:continue
   assembly=assemblies[0]
   if info.get('assembly_sha256')!=digest(assembly.read_bytes()):raise ValueError('Revit build receipt does not match assembly: '+str(receipt))
   kept={k:info[k] for k in ('compiled','ok','year','host_year','runtime','source_sha256','assembly_sha256','api_version','reference_version','status') if k in info}
   kept.update(assembly_relative=assembly.relative_to(directory).as_posix(),manifest_relative='ArchJIA.Revit.addin',host_loaded=False,live_verified=False)
   put(receipt,encoded(kept));put(assembly)
   deps=assembly.with_suffix('.deps.json')
   if deps.is_file():put(deps)
   template=directory/'ArchJIA.Revit.addin'
   if template.is_file():
    text=template.read_text(encoding='utf-8-sig');text=re.sub(r'<Assembly>.*?</Assembly>','<Assembly>'+assembly.relative_to(directory).as_posix()+'</Assembly>',text,flags=re.S)
    put(template,text.encode('utf-8'))
 # Public deterministic request examples only; generated models/screenshots
 # and the developer's design experiments are deliberately not part of release.
 for name in ('layout-request.json','task-layout-request.json'):
  if (root/'examples'/name).is_file():put(root/'examples'/name)
 # Maintained public presentation requests/illustrations only, not generated
 # decks, screenshots, models or private document manifests.
 for p in iter_files(root/'examples/presentation'):
  if p.suffix.casefold() in ('.json','.md','.svg') or p.relative_to(root/'examples/presentation').as_posix() in ('assets/layout-top.png','assets/layout-axon.png'):put(p)
 if include_runtime:
  for dirname in RUNTIME_DIRS:
   for p in iter_files(root/'runtime'/dirname):
    relative_runtime=p.relative_to(root/'runtime'/dirname)
    if dirname.endswith(('site','packages')) and (relative_runtime.parts[0]=='bin' or p.name=='direct_url.json'):continue
    if dirname=='provider-artifacts' and p.name=='manifest.json':
     metadata=_relativize(read_json(p),root)
     metadata.update(status='ARTIFACTS_INCLUDED_NOT_ACTIVATED',activated=False,rhinoai_required_host='Licensed compatible Rhino 8 or 9; inspect the recipient host separately.')
     put(p,encoded(metadata))
    else:put(p)
  for name in ('backends-lock.json','backends-requirements.lock.txt','interop-lock.json'):
   p=root/'runtime'/name
   if p.is_file():
    if p.suffix=='.json':
     metadata=_relativize(read_json(p),root)
     if name=='backends-lock.json':metadata['scope']='Isolated ArchJIA engineering dependencies; preserve unrelated application plugin files and configuration.'
     put(p,encoded(metadata))
    else:put(p)
  for p in iter_files(root/'tools/npm'):put(p)
  if (root/'tools/pip.pyz').is_file():put(root/'tools/pip.pyz')
  # This local npm provider belongs to the scene optional group. Only reviewed
  # entrypoints/pins and its installed dependency tree can enter a release.
  presentation=root/'providers/presentation'
  for p in iter_files(presentation):
   rel=p.relative_to(presentation).as_posix()
   if rel in PRESENTATION_FILES or rel.startswith('node_modules/'):put(p)
  # Copy verified pinned upstream ComfyUI source, never its current DB, inputs,
  # outputs, model weights, environment records or live process logs.
  source=root/'providers/comfyui';pin=source/'archjia-source.json'
  if pin.is_file():
   metadata=read_json(pin)
   for entry in metadata['files']:
    p=under(source,entry['path']);raw=p.read_bytes()
    if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=entry['git_blob_sha1']:raise ValueError('Provider source differs from reviewed pin: '+entry['path'])
    put(p)
   put(pin)
   for name in ('source-tree.json','resolved-wheels.json'):
    p=source/'.archjia'/name
    if p.is_file():put(p,encoded(_relativize(read_json(p),root)))
 # Fresh recipient configuration: credentials and all developer machine host
 # paths are omitted; setup fills root-relative machine state after extraction.
 selected['config/archjia.json']=encoded({'product':'ArchJIA','version':version,'bridge_mode':'native','protocol':'archjia.bridge/1','comfy_url':'http://127.0.0.1:8188','cad_backend':'auto'})
 for name in ('backends.example.json',):
  p=root/'config'/name
  if p.is_file():put(p)
 selected['.mcp.json']=encoded({'mcpServers':{},'archjia_setup_required':True})
 manifest=root/'.codex-plugin/plugin.json'
 if manifest.is_file():
  info=read_json(manifest);info['version']=version;selected['.codex-plugin/plugin.json']=encoded(info)
 if overlay:
  for p in iter_files(Path(overlay).resolve()):
   rel=p.relative_to(Path(overlay).resolve()).as_posix();relative(rel)
   if rel.split('/')[0] in ('state','jobs','runtime','.agents','_audit','providers') or rel in META or rel==SBOM:raise ValueError('Overlay cannot supply runtime/state/manifests: '+rel)
   selected[rel]=p
 if include_runtime:
  python_info=_python_info(root)
  selected['runtime/python/archjia-runtime.json']=encoded({'schema_version':'archjia-bundled-python/1',**python_info,'python_exe_sha256':digest(content(selected['runtime/python/python.exe']))})
  selected['release-config.json']=encoded(_release_metadata(version,flavor))
  if release_evidence is not None:selected['release-evidence.json']=encoded(release_evidence)
  if flavor=='core':selected={p:v for p,v in selected.items() if package_layout.group_for(p) is None}
  elif flavor.startswith('optional-'):
   group=flavor[9:]
   metadata={'release-config.json','release-contract.json','release-contract.schema.json','release-evidence.json','LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'}
   selected={p:v for p,v in selected.items() if package_layout.group_for(p)==group or p in metadata or p.startswith('licenses/')}
   selected['optional-pack.json']=encoded(package_layout.optional_metadata(group,version))
  if flavor in ('core','full'):
   from scripts.build_sketchup_rbz import archive_bytes,package_members
   rbz=archive_bytes(root);members=package_members(root);selected['assets/plugins/archjia_bridge.rbz']=rbz
   selected['assets/plugins/archjia_bridge.rbz.sha256']=(digest(rbz)+'  archjia_bridge.rbz\n').encode()
   selected['assets/plugins/archjia_bridge.json']=encoded({'schema_version':'archjia-rbz-attachment/1','sha256':digest(rbz),'member_count':len(members),'member_sha256':{p:digest(v) for p,v in members.items()},'signature_status':'UNSIGNED','credential_bundled':False,'fixed_project_root_bundled':False,'fresh_manual_gui_import_verified':False})
   inventory=_inventory(root,version,flavor);selected['docs/build-inventory.json']=encoded(inventory)
   from scripts.release_documents import generate
   previous=json.loads(content(selected['reports/ArchJIA-发布审查摘要.json']).decode('utf-8-sig')) if 'reports/ArchJIA-发布审查摘要.json' in selected else None
   for name,value in generate(version,flavor,inventory,release_evidence,previous).items():selected[name]=encoded(value) if isinstance(value,dict) else value.encode('utf-8')
   skills_doc=selected.get('docs/skills.md')
   if skills_doc:
    text=content(skills_doc).decode('utf-8-sig');text=re.sub(r'\d+\.\d+(?:\.\d+)?(?:-[a-z0-9.]+)? 当前(?:目录)?提供 \d+ 个公开工具',version+' 当前目录提供 '+str(inventory['tool_count'])+' 个公开工具',text,count=1)
    selected['docs/skills.md']=text.encode('utf-8')
   required=('runtime/python/python.exe','runtime/python/LICENSE.txt')
   if flavor=='full':required+=('runtime/node/node.exe','runtime/node/LICENSE','runtime/pascal/node_modules/@pascal-app/cli/LICENSE')
  else:required=()
  for path in required:
   if path not in selected:raise ValueError('Required portable runtime/license missing: '+path)
 return selected

def content(value):return value if isinstance(value,bytes) else value.read_bytes()

def adapted_skill_sources(selected):
 """Validate preserved upstream licenses without conflating adapted source hashes."""
 result=[]
 names=set(ADAPTED_SKILLS)
 names.update(PurePosixPath(path).parts[1] for path in selected
              if path.startswith('skills/') and len(PurePosixPath(path).parts)==3 and path.endswith('/UPSTREAM.json'))
 for name in sorted(names):
  prefix='skills/'+name+'/'
  if not any(path.startswith(prefix) for path in selected):continue
  metadata=prefix+'UPSTREAM.json';skill=prefix+'SKILL.md'
  if metadata not in selected or skill not in selected:raise ValueError('Adapted skill provenance/entrypoint missing: '+name)
  info=json.loads(content(selected[metadata]))
  if not isinstance(info,dict) or info.get('schema_version')!='archjia-adapted-skill-source/1' or info.get('skill')!=name or info.get('license')!='MIT' or info.get('license_file')!='LICENSE':raise ValueError('Adapted skill provenance metadata differs: '+name)
  repository=info.get('source_repository');commit=info.get('commit')
  if not isinstance(repository,str) or not re.fullmatch(r'https://github\.com/[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*',repository) or not isinstance(commit,str) or not re.fullmatch(r'[0-9a-f]{40}',commit):raise ValueError('Adapted skill needs a pinned GitHub source: '+name)
  origins=info.get('source_files');adapted=info.get('adapted_files');changes=info.get('changes')
  if not isinstance(origins,list) or not origins or not isinstance(adapted,list) or not adapted or any(not isinstance(path,str) for path in adapted) or len(set(adapted))!=len(adapted) or not isinstance(changes,list) or not changes or any(not isinstance(value,str) or not value.strip() for value in changes):raise ValueError('Adapted skill source/modification receipt incomplete: '+name)
  for path in adapted:
   relative(path)
   if prefix+path not in selected:raise ValueError('Adapted skill declared local member missing: '+prefix+path)
  indexed={}
  for row in origins:
   if not isinstance(row,dict) or not isinstance(row.get('path'),str):raise ValueError('Invalid adapted skill source record: '+name)
   path=relative(row['path']).as_posix()
   if path in indexed or not re.fullmatch(r'[0-9a-f]{64}',str(row.get('sha256',''))) or type(row.get('bytes')) is not int or row['bytes']<0 or row.get('url')!=repository+'/blob/'+commit+'/'+path:raise ValueError('Invalid/unpinned adapted skill source record: '+name)
   indexed[path]=row
  license_path=info['license_file'];license_key=prefix+license_path
  if license_path not in indexed or license_key not in selected:raise ValueError('Adapted skill original license missing: '+name)
  raw=content(selected[license_key]);origin=indexed[license_path]
  if len(raw)!=origin['bytes'] or digest(raw)!=origin['sha256']:raise ValueError('Adapted skill original license differs: '+name)
  result.append({'skill':name,'prefix':prefix,'metadata':info,'original_license_verified':True})
 return result

def presentation_npm_packages(selected):
 """Bind the offline provider's actual installed module metadata to its pin.

 npm's integrity field describes a registry tarball, not the installed files.
 Final member hashes bind the latter; this check does not claim a fresh npm
 tarball download/verification during each build.
 """
 prefix='providers/presentation/'
 if not any(path.startswith(prefix) for path in selected):return []
 def document(name):
  key=prefix+name
  if key not in selected:raise ValueError('Presentation npm lock/member missing: '+key)
  value=json.loads(content(selected[key]))
  if not isinstance(value,dict):raise ValueError('Presentation npm metadata must be an object: '+key)
  return value
 project=document('package.json');lock=document('package-lock.json')
 entries=lock.get('packages');dependencies=project.get('dependencies')
 if lock.get('lockfileVersion')!=3 or not isinstance(entries,dict) or not isinstance(entries.get(''),dict) or not isinstance(dependencies,dict) or not dependencies:raise ValueError('Presentation npm lock v3 with pinned dependencies required')
 initial=entries['']
 if any(initial.get(key)!=project.get(key) or lock.get(key)!=project.get(key) for key in ('name','version')) or initial.get('dependencies')!=dependencies:raise ValueError('Presentation npm root metadata/lock differs')
 for name,version in dependencies.items():
  if not isinstance(version,str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?',version):raise ValueError('Presentation direct npm dependency must be exactly pinned: '+name)
  if entries.get('node_modules/'+name,{}).get('version')!=version:raise ValueError('Presentation direct npm dependency differs from lock: '+name)
 rows=[];expected=set()
 for location,row in entries.items():
  if location=='':continue
  relative(location)
  if not location.startswith('node_modules/') or not isinstance(row,dict) or row.get('link') or not isinstance(row.get('version'),str) or not isinstance(row.get('integrity'),str) or not re.fullmatch(r'sha(?:256|384|512)-[A-Za-z0-9+/]+=*',row['integrity']):raise ValueError('Unsupported/unpinned presentation npm lock entry: '+location)
  algorithm,encoded_hash=row['integrity'].split('-',1)
  try:valid_integrity=len(base64.b64decode(encoded_hash,validate=True))==int(algorithm[3:])//8
  except ValueError:valid_integrity=False
  if not valid_integrity:raise ValueError('Invalid presentation npm tarball digest syntax: '+location)
  if not isinstance(row.get('resolved'),str) or not row['resolved'].startswith('https://registry.npmjs.org/'):raise ValueError('Presentation npm registry origin is not pinned: '+location)
  key=prefix+location+'/package.json';info=document(location+'/package.json');expected.add(key)
  if info.get('name')!=location.rsplit('node_modules/',1)[-1] or info.get('version')!=row['version']:raise ValueError('Presentation npm installed metadata differs from lock: '+location)
  if isinstance(row.get('license'),str) and info.get('license')!=row['license']:raise ValueError('Presentation npm license differs from lock: '+location)
  package_prefix=prefix+location+'/'
  notices=sorted(path for path in selected if path.startswith(package_prefix) and '/node_modules/' not in path[len(package_prefix):] and any(word in PurePosixPath(path).name.casefold() for word in ('license','copying','copyright','notice')))
  rows.append({'path':key,'package':info,'lock':row,'notice_files':notices})
 actual={path for path in selected if path.startswith(prefix) and re.fullmatch(r'(?:node_modules/(?:@[^/]+/)?[^/]+/)+package\.json',path[len(prefix):])}
 if actual!=expected:raise ValueError('Presentation npm installed module inventory differs from lock: '+repr(sorted(actual^expected)[:10]))
 source=document('source-lock.json');upstream=source.get('upstream',{});pinned=source.get('files')
 if source.get('schema_version')!='archjia-presentation-provider-lock/1' or source.get('name')!='PptxGenJS' or source.get('version')!=dependencies.get('pptxgenjs') or source.get('license')!='MIT' or not isinstance(upstream,dict) or upstream.get('repository')!='https://github.com/gitbrent/PptxGenJS' or not re.fullmatch(r'[0-9a-f]{40}',str(upstream.get('commit',''))) or upstream.get('ref')!='v'+source['version'] or not isinstance(pinned,dict):raise ValueError('Presentation provider source pin is missing or mismatched')
 expected_content={path[len(prefix):] for path in selected if path.startswith(prefix+'node_modules/') or path in (prefix+'package-lock.json',prefix+'LICENSE-PptxGenJS.txt')}
 if set(pinned)!=expected_content:raise ValueError('Presentation npm content inventory differs from source pin: '+repr(sorted(set(pinned)^expected_content)[:10]))
 for name,row in pinned.items():
  relative(name)
  if not isinstance(row,dict) or not re.fullmatch(r'[0-9a-f]{64}',str(row.get('sha256',''))) or type(row.get('bytes')) is not int:raise ValueError('Invalid presentation source content digest: '+name)
  raw=content(selected[prefix+name])
  if len(raw)!=row['bytes'] or digest(raw)!=row['sha256']:raise ValueError('Presentation npm pinned content differs: '+name)
 if content(selected[prefix+'LICENSE-PptxGenJS.txt'])!=content(selected[prefix+'node_modules/pptxgenjs/LICENSE']):raise ValueError('Presentation PptxGenJS original license copy differs')
 return rows

def validate_dependencies(selected):
 """Check packaged metadata/locks and wheel RECORD content, independently of SBOM counts."""
 normalize=lambda name:re.sub(r'[-_.]+','-',name).lower()
 distributions={};hashed=0;omitted=0
 for name,value in sorted(selected.items()):
  if not name.endswith('.dist-info/METADATA'):continue
  info=email.parser.Parser().parsestr(content(value).decode('utf-8'));site=name.split('/',2)[0]+'/'+name.split('/',2)[1];package=normalize(info['Name']);version=info['Version']
  distributions[(site,package)]=version
  record=name.rsplit('/',1)[0]+'/RECORD'
  if record not in selected:raise ValueError('Installed distribution RECORD missing: '+name)
  for relative_name,record_hash,record_size,*_ in csv.reader(io.StringIO(content(selected[record]).decode('utf-8'))):
   if not record_hash:continue
   if relative_name.startswith('../'):omitted+=1;continue
   member=site+'/'+relative_name
   # Pip-generated origin metadata and executable wrappers are deliberately excluded.
   if member not in selected:
    if relative_name.endswith(('direct_url.json','.pyc','.pyo')) or relative_name.startswith('bin/'):omitted+=1;continue
    raise ValueError('Wheel RECORD member missing from selected group: '+member)
   algorithm,separator,expected=record_hash.partition('=')
   if algorithm!='sha256' or not separator:raise ValueError('Unsupported wheel RECORD hash: '+record)
   raw=content(selected[member]);actual=base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b'=').decode()
   if actual!=expected or record_size and len(raw)!=int(record_size):raise ValueError('Wheel RECORD content differs: '+member)
   hashed+=1
 for lock,site in (('runtime/backends-lock.json','runtime/backends-site'),('runtime/interop-lock.json','runtime/interop-site')):
  if lock in selected:
   for row in json.loads(content(selected[lock]))['packages']:
    if distributions.get((site,normalize(row['name'])))!=row['version']:raise ValueError('Lock/version metadata differs: '+lock+' '+row['name'])
 if 'requirements.optional.lock.txt' in selected:
  for line in content(selected['requirements.optional.lock.txt']).decode('utf-8').splitlines():
   if not line.strip() or line.startswith('#'):continue
   name,version=line.split('==',1)
   if distributions.get(('runtime/site-packages',normalize(name)))!=version:raise ValueError('Core numerical/IFC lock differs: '+name)
 pin='providers/comfyui/archjia-source.json'
 if pin in selected:
  for row in json.loads(content(selected[pin]))['files']:
   key='providers/comfyui/'+relative(row['path']).as_posix()
   if key not in selected:raise ValueError('Pinned provider member missing: '+key)
   raw=content(selected[key])
   if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=row['git_blob_sha1']:raise ValueError('Pinned provider member differs: '+key)
 npm=presentation_npm_packages(selected)
 adapted=adapted_skill_sources(selected)
 return {'distributions':len(distributions),'wheel_records_hashed':hashed,'intentional_record_omissions':omitted,'locks_match_packaged_metadata':True,'presentation_npm_modules_checked':len(npm),'presentation_npm_pinned_content_verified':bool(npm),'npm_tarball_integrity_reverified':False,'adapted_skills_checked':len(adapted),'adapted_skill_original_licenses_verified':bool(adapted),'scope':'Installed file/lock metadata, pinned presentation vendor bytes, adapted skill origin/license receipts and final member hashes; npm tarball integrity is not reverified here. External simulators, publisher identity and host versions are separate.'}
def inspect_selection(selected):
 issues=[];total=0
 for path,value in sorted(selected.items()):
  relative(path);data=content(value);total+=len(data)
  parts=PurePosixPath(path).parts
  if parts[0] in ('state','jobs','_audit','.agents') or any(x in ('.git','__pycache__') for x in parts):issues.append({'path':path,'reason':'private/generated directory'})
  if PurePosixPath(path).name.casefold() in FORBIDDEN_HOSTS:issues.append({'path':path,'reason':'host or commercial SDK executable'})
  if path.startswith(('runtime/hosts/','runtime/sdk-references/','runtime/dotnet/')):issues.append({'path':path,'reason':'host/SDK development runtime'})
  if path.endswith(('.skp','.skb','.rvt','.3dm','.dwg','.blend','.db','.sqlite')):issues.append({'path':path,'reason':'user model or database'})
  if Path(path).suffix.lower() in TEXT_SUFFIXES:
   try:text=data.decode('utf-8-sig')
   except UnicodeDecodeError:
    if Path(path).suffix.lower()=='.json':issues.append({'path':path,'reason':'invalid included JSON encoding'})
    continue
   scanned=text
   if Path(path).suffix.lower()=='.json':
    from scripts.release_contract import decode_member
    try:scanned=json.dumps(decode_member(path,data),ensure_ascii=False).replace('\\\\','/')
    except ValueError:issues.append({'path':path,'reason':'invalid included JSON'})
   personal_prefix=str(Path.home()).replace('\\','/').rstrip('/')
   if personal_prefix.casefold() in scanned.replace('\\','/').casefold() or re.search(r'F:[/\\]ArchJIA(?:[/\\]|["\s])',scanned,re.I):
    # Source examples may document F:/ArchJIA as an example. Actual machine
    # paths in JSON/config/receipts are disallowed; generic docs are tracked.
    if Path(path).suffix.lower() in ('.json','.toml','.pth','.addin','.csproj'):issues.append({'path':path,'reason':'developer absolute configuration path'})
   if re.search(r'(?i)(?:api[_-]?key|access[_-]?token|password)\s*[=:]\s*["\'](?:sk-|ghp_|github_pat_)[A-Za-z0-9_\-]{12,}',text):issues.append({'path':path,'reason':'credential-like literal'})
 if issues:raise ValueError('Release privacy/ownership review failed: '+json.dumps(issues,ensure_ascii=False))
 return {'file_count':len(selected),'bytes':total,'excluded_runtime_categories':['host applications','Autodesk SDKs','.NET SDK','developer state and models','download caches'],'fresh_credentials_required':True}

def _sbom(selected,version):
 packages=[]
 for row in adapted_skill_sources(selected):
  origin=row['metadata']
  packages.append({'SPDXID':'SPDXRef-AdaptedSkill-'+hashlib.sha256(row['skill'].encode()).hexdigest()[:16],'name':row['skill']+' (adapted skill)','versionInfo':origin['commit'],'downloadLocation':origin['source_repository']+'/tree/'+origin['commit'],'licenseDeclared':origin['license'],'licenseConcluded':'NOASSERTION','filesAnalyzed':False,'sourceInfo':'Original source-file digests in '+row['prefix']+'UPSTREAM.json describe upstream files; local adapted members are bound separately by the release manifest.','comment':'Original license SHA-256/bytes verified at '+row['prefix']+origin['license_file']+'. Modifications recorded in UPSTREAM.json: '+' '.join(origin['changes'])})
 npm_pins={row['path']:row for row in presentation_npm_packages(selected)}
 provider='providers/presentation/package.json'
 if provider in selected:
  info=json.loads(content(selected[provider]))
  packages.append({'SPDXID':'SPDXRef-ArchJIAPresentationProvider','name':info['name'],'versionInfo':info['version'],'downloadLocation':'NOASSERTION','licenseDeclared':info.get('license','NOASSERTION'),'licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':'Local offline presentation entrypoint. npm modules and their original notices are inventoried separately; provider source pin and package-lock are retained.'})
 if 'licenses/baseline/NOTICE' in selected:
  packages.append({'SPDXID':'SPDXRef-Baseline','name':'Baseline licensed material','versionInfo':'0.3.1 developer preview','downloadLocation':'NOASSERTION','licenseDeclared':'Apache-2.0','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':'Unmodified source attribution and license retained under licenses/baseline; not a claim of exclusive ArchJIA ownership.'})
 if 'core/orthographic-notices/source.json' in selected:
  origin=json.loads(content(selected['core/orthographic-notices/source.json']))
  if 'core/orthographic.py' not in selected or digest(content(selected['core/orthographic.py']))!=origin['adapted_source_sha256']:raise ValueError('Annotated compiler source differs from its attributed source receipt')
  for name,expected in origin['notice_files'].items():
   key='core/orthographic-notices/'+name
   if key not in selected or digest(content(selected[key]))!=expected:raise ValueError('Annotated compiler original notice missing or changed: '+name)
  packages.append({'SPDXID':'SPDXRef-AnnotatedOrthographic','name':'Annotated orthographic compiler source','versionInfo':origin['upstream_source_sha256'],'downloadLocation':'NOASSERTION','licenseDeclared':'Apache-2.0','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'copyrightText':origin['copyright'],'comment':'Attributed source adapted for ArchJIA; original notices, upstream/adapted source hashes and modifications retained in core/orthographic-notices/.'})
 if 'runtime/python/LICENSE.txt' in selected:
  python_info=json.loads(content(selected['runtime/python/archjia-runtime.json'])) if 'runtime/python/archjia-runtime.json' in selected else {'version':'NOASSERTION'}
  packages.append({'SPDXID':'SPDXRef-CPython','name':'CPython Windows embedded runtime','versionInfo':python_info['version'],'downloadLocation':'https://www.python.org/','licenseDeclared':'Python-2.0','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':'Bundled embedded runtime and component notices retained under runtime/python; interpreter version rechecked in extraction acceptance.'})
 if 'runtime/node/source.json' in selected:
  node=json.loads(content(selected['runtime/node/source.json']))
  packages.append({'SPDXID':'SPDXRef-Node','name':'Node.js','versionInfo':node['version'],'downloadLocation':node['source_url'],'licenseDeclared':'MIT','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':'Embedded third-party licenses in runtime/node/LICENSE; official checksums and extracted-member hashes in source.json.'})
 if 'providers/comfyui/archjia-source.json' in selected:
  comfy=json.loads(content(selected['providers/comfyui/archjia-source.json']))
  packages.append({'SPDXID':'SPDXRef-ComfyUI','name':'ComfyUI runtime source','versionInfo':comfy['commit'],'downloadLocation':'https://github.com/'+comfy['repository']+'/tree/'+comfy['commit'],'licenseDeclared':'GPL-3.0-only','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':'Pinned runtime source and original LICENSE retained; models and optional dependency installation are separate.'})
 for path,value in sorted(selected.items()):
  if path.endswith('.dist-info/METADATA'):
   info=email.parser.Parser().parsestr(content(value).decode('utf-8',errors='replace'));name=info.get('Name');ver=info.get('Version')
   licenses=sorted(p for p in selected if p.startswith(path.rsplit('/',1)[0]+'/') and any(x in PurePosixPath(p).name.lower() for x in ('license','copying','copyright','notice')))
   packages.append({'SPDXID':'SPDXRef-Py-'+hashlib.sha256(path.encode()).hexdigest()[:16],'name':name,'versionInfo':ver,'downloadLocation':'https://pypi.org/project/'+str(name)+'/'+str(ver)+'/', 'licenseDeclared':info.get('License-Expression') or 'NOASSERTION','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'licenseInfoFromFiles':[], 'comment':'Original package metadata and license files retained. Locations: '+', '.join(licenses)})
  elif path.endswith('/package.json') and '/node_modules/' in path:
   try:info=json.loads(content(value))
   except (ValueError,UnicodeDecodeError):continue
   if info.get('name') and info.get('version'):
    pin=npm_pins.get(path);notices=pin['notice_files'] if pin else []
    packages.append({'SPDXID':'SPDXRef-Npm-'+hashlib.sha256(path.encode()).hexdigest()[:16],'name':info['name'],'versionInfo':info['version'],'downloadLocation':pin['lock']['resolved'] if pin else 'https://registry.npmjs.org/'+info['name'].replace('/','%2f')+'/'+info['version'],'licenseDeclared':info.get('license') if isinstance(info.get('license'),str) else 'NOASSERTION','licenseConcluded':'NOASSERTION','filesAnalyzed':False,'comment':('Version/license matched to providers/presentation/package-lock.json. Original notice files: '+', '.join(notices)+'. Registry tarball integrity is not reverified during release.') if pin else 'Original npm package metadata retained.'})
 # Stable document ID/date makes repeated builds of frozen source reproducible.
 return {'spdxVersion':'SPDX-2.3','dataLicense':'CC0-1.0','SPDXID':'SPDXRef-DOCUMENT','name':'ArchJIA '+version+' Windows recipient bundle','documentNamespace':'https://archjia.local/spdx/'+version+'/'+digest(encoded(sorted(selected)))[:24],'creationInfo':{'created':'2026-11-23T00:00:00Z','creators':['Tool: ArchJIA build_distribution.py']},'packages':sorted(packages,key=lambda row:row['SPDXID']),'comment':'Aggregate inventory, not a claim of exclusive ownership, host license entitlement or every optional engine being installed.'}

def plan(root=ROOT,overlay=None,version='0.10.0-preview',include_runtime=True,flavor='full',release_evidence=None):
 files=select_files(root,overlay,version,include_runtime,flavor,release_evidence)
 if include_runtime:
  from scripts.release_contract import validate_selection
  validate_selection(files,version,flavor,release_evidence)
 return {'ok':True,'version':version,'flavor':flavor,**inspect_selection(files),'paths':sorted(files),'all_host_behavior_verified':False}

def verify(directory,expected_manifest_sha256=None,allow_local_state=False):
 root=Path(directory).resolve();manifest_path=under(root,MANIFEST)
 if expected_manifest_sha256 and digest(manifest_path.read_bytes())!=expected_manifest_sha256:raise ValueError('Package manifest SHA-256 differs')
 info=read_json(manifest_path)
 if info.get('schema_version')!='archjia-distribution/1':raise ValueError('Unsupported package manifest')
 records=info['files'];seen=set()
 for item in records:
  path=item['path'];key=path.casefold()
  if key in seen:raise ValueError('Duplicate/case-colliding manifest entry')
  seen.add(key);p=under(root,path)
  if not p.is_file() or p.stat().st_size!=item['bytes'] or digest(p.read_bytes())!=item['sha256']:raise ValueError('Package file differs: '+path)
 actual=set()
 for parent,dirs,files in os.walk(root,followlinks=False):
  for name in dirs+files:
   p=Path(parent)/name
   if linked(p):raise ValueError('Unlisted linked package entry')
  actual.update((Path(parent)/name).relative_to(root).as_posix() for name in files)
 expected={x['path'] for x in records}|META
 if allow_local_state:actual={p for p in actual if p.split('/')[0] not in ('state','jobs','_audit','.agents','.codex')}
 if actual!=expected:raise ValueError('Package file inventory differs: '+repr(sorted(actual^expected)[:20]))
 # The checksum sidecar must itself describe the current manifest and files.
 expected_lines={x['sha256']+'  '+x['path'] for x in records}|{digest(manifest_path.read_bytes())+'  '+MANIFEST}
 if set((root/CHECKSUMS).read_text(encoding='utf-8').splitlines())!=expected_lines:raise ValueError('Checksum sidecar differs')
 return {'ok':True,'file_count':len(records),'manifest_sha256':digest(manifest_path.read_bytes()),'version':info['version'],'scope':'Package integrity only; no application startup or modeling-ready claim.'}

def extract_verified(archive,destination):
 archive=Path(archive);destination=Path(destination).absolute()
 if destination.exists():raise ValueError('Extraction destination must be new')
 with zipfile.ZipFile(archive) as z:
  seen=set()
  for member in z.infolist():
   p=relative(member.filename);key=p.as_posix().casefold()
   if key in seen or stat.S_ISLNK(member.external_attr>>16):raise ValueError('Duplicate/linked archive member')
   seen.add(key)
   if member.file_size>512*1024*1024 or member.flag_bits&1:raise ValueError('Unexpected package member')
  destination.mkdir(parents=True)
  for member in z.infolist():
   target=under(destination,member.filename);target.parent.mkdir(parents=True,exist_ok=True)
   with target.open('xb') as stream:stream.write(z.read(member))
 return verify(destination)

def build(output_dir,archive,root=ROOT,overlay=None,version='0.10.0-preview',include_runtime=True,flavor='full',release_evidence=None):
 destination=Path(output_dir).absolute();archive=Path(archive).absolute();source=Path(root).resolve()
 if destination.exists() or archive.exists():raise ValueError('Choose NEW output directory and ZIP; existing releases are preserved')
 if not destination.is_absolute() or destination.resolve().is_relative_to(source) or archive.resolve().is_relative_to(destination.resolve()):raise ValueError('Release must be outside source and ZIP outside release directory')
 selected=select_files(source,overlay,version,include_runtime,flavor,release_evidence);summary=inspect_selection(selected)
 contract_result=None
 if include_runtime:
  from scripts.release_contract import validate_selection
  contract_result=validate_selection(selected,version,flavor,release_evidence)
 dependency_result=validate_dependencies(selected) if include_runtime else None
 selected[SBOM]=encoded(_sbom(selected,version))
 destination.mkdir(parents=True)
 records=[]
 for path,value in sorted(selected.items()):
  data=content(value);target=under(destination,path);target.parent.mkdir(parents=True,exist_ok=True)
  with target.open('xb') as stream:stream.write(data)
  records.append({'path':path,'sha256':digest(data),'bytes':len(data)})
 manifest={'schema_version':'archjia-distribution/1','product':'ArchJIA','version':version,'platform':'Windows-x64','flavor':flavor,
  'managed_contract':'archjia-managed-runtime/1' if include_runtime and flavor in ('core','full') else None,
  'dependency_integrity':dependency_result,
  'release_contract_checked':contract_result is not None,'distributable_preview':contract_result is not None,'files':records,'fresh_machine_state':True,'host_software_bundled':False,'model_weights_bundled':False,'all_host_behavior_verified':False,'license_notices_required':True,'integrity_scope':'SHA256 checksums do not establish publisher authenticity.'}
 (destination/MANIFEST).write_bytes(encoded(manifest));manifest_hash=digest((destination/MANIFEST).read_bytes())
 checks=[x['sha256']+'  '+x['path'] for x in records]+[manifest_hash+'  '+MANIFEST]
 (destination/CHECKSUMS).write_text('\n'.join(sorted(checks))+'\n',encoding='utf-8',newline='\n')
 verified=verify(destination,manifest_hash);archive.parent.mkdir(parents=True,exist_ok=True)
 if include_runtime:
  from scripts.release_contract import verify_artifact
  contract_result=verify_artifact(destination,manifest_hash,release_evidence)
  validate_dependencies({row['path']:destination/row['path'] for row in records})
 with archive.open('xb') as stream,zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
  for p in sorted(iter_files(destination)):
   name=p.relative_to(destination).as_posix();member=zipfile.ZipInfo(name,(2026,11,23,0,0,0));member.compress_type=zipfile.ZIP_DEFLATED;member.external_attr=0o100644<<16
   z.writestr(member,p.read_bytes())
 with zipfile.ZipFile(archive) as z:
  if len(z.namelist())!=len(records)+len(META) or set(z.namelist())!={r['path'] for r in records}|META:raise ValueError('ZIP member inventory differs')
  if z.testzip():raise ValueError('ZIP CRC check failed')
  for record in records:
   if digest(z.read(record['path']))!=record['sha256']:raise ValueError('ZIP readback differs: '+record['path'])
 result={'ok':True,'directory':str(destination),'zip':str(archive),'zip_sha256':digest(archive.read_bytes()),'zip_bytes':archive.stat().st_size,**summary,'file_count':len(records),'verified':verified,'release_contract':contract_result,'flavor':flavor}
 archive.with_name(archive.name+'.sha256').write_text(result['zip_sha256']+'  '+archive.name+'\n',encoding='utf-8')
 return result

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['plan','build','verify','extract']);p.add_argument('--output-dir',type=Path);p.add_argument('--zip',type=Path);p.add_argument('--source',type=Path,default=ROOT);p.add_argument('--overlay',type=Path);p.add_argument('--version',default='0.10.0-preview');p.add_argument('--manifest-sha256');p.add_argument('--flavor',choices=package_layout.FLAVORS,default='full');p.add_argument('--evidence',type=Path);a=p.parse_args()
 evidence=read_json(a.evidence) if a.evidence else None
 if a.action=='plan':r=plan(a.source,a.overlay,a.version,flavor=a.flavor,release_evidence=evidence);r.pop('paths',None);return r
 if a.action=='build':return build(a.output_dir,a.zip,a.source,a.overlay,a.version,flavor=a.flavor,release_evidence=evidence)
 if a.action=='extract':return extract_verified(a.zip,a.output_dir)
 return verify(a.output_dir,a.manifest_sha256)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:result=main()
 except Exception as error:result={'ok':False,'error':type(error).__name__+': '+str(error)}
 print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(int(not result.get('ok')))
