"""Build a self-contained SketchUp bridge and declare private local pairing.

The RBZ contains bridge code and notices, never credentials or fixed project
paths. Pairing is a separate, reviewable JSON pointer on the local machine.
"""
from __future__ import annotations
import argparse,hashlib,io,json,os,re,sys,uuid,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def digest(raw):return hashlib.sha256(raw).hexdigest()

def pairing_path():
    override=os.environ.get('ARCHJIA_SKETCHUP_PAIRING_FILE')
    if override:return Path(override).expanduser().absolute()
    if sys.platform=='darwin':base=Path.home()/'Library/Application Support'
    elif os.name=='nt':base=Path(os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA') or Path.home()/'AppData/Local')
    else:base=Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')
    return base/'ArchJIA/sketchup-pairing.json'

def package_members(root=ROOT):
    root=Path(root).resolve();bridge=root/'bridges/sketchup'
    members={'archjia_bridge.rb':(bridge/'extension_loader.rb').read_bytes(),
        'archjia_startup.rb':(bridge/'default_startup.rb').read_bytes(),
        'archjia_bridge/main.rb':(bridge/'extension_main.rb').read_bytes(),
        'archjia_bridge/bridge.rb':(bridge/'bridge.rb').read_bytes(),
        'archjia_bridge/pairing.rb':(bridge/'pairing.rb').read_bytes(),
        'archjia_bridge/workbench.rb':(bridge/'workbench.rb').read_bytes(),
        'archjia_bridge/workbench.html':(root/'assets/workbench/index.html').read_bytes(),
        'archjia_bridge/LICENSE':(root/'LICENSE').read_bytes(),
        'archjia_bridge/NOTICE':(root/'NOTICE').read_bytes(),
        'archjia_bridge/THIRD_PARTY_NOTICES.md':(root/'THIRD_PARTY_NOTICES.md').read_bytes()}
    manifest={'schema_version':'archjia-sketchup-package/1','protocol':'archjia.bridge/1','credential_bundled':False,
        'pairing_schema':'archjia-sketchup-pairing/1','files':{p:digest(raw) for p,raw in members.items()}}
    members['archjia_bridge/package.json']=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode('utf-8')
    return members

def archive_bytes(root=ROOT):
    """Same deterministic bytes for release attachment and standalone builder."""
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(package_members(root).items()):
            member=zipfile.ZipInfo(name,date_time=(2020,1,1,0,0,0));member.compress_type=zipfile.ZIP_DEFLATED;member.external_attr=0o100644<<16
            archive.writestr(member,data)
    return stream.getvalue()

def build(version,output,root=ROOT):
    if not str(version).isdigit() or not 2020<=int(version)<=2099:raise ValueError('Invalid SketchUp profile version')
    output=Path(output)
    if not output.is_absolute() or output.suffix.lower()!='.rbz' or not output.parent.is_dir():raise ValueError('Use a new absolute RBZ in an existing directory')
    members=package_members(root)
    with output.open('xb') as stream:stream.write(archive_bytes(root))
    with zipfile.ZipFile(output) as archive:
        if set(archive.namelist())!=set(members) or any(archive.read(name)!=raw for name,raw in members.items()):raise ValueError('RBZ readback differs')
    return {'ok':True,'output_path':str(output),'sha256':digest(output.read_bytes()),'member_count':len(members),
        'files':{name:digest(raw) for name,raw in members.items()},'self_contained_distribution':True,
        'requires_fixed_project_root':False,'credential_bundled':False,'pairing_required':True,'host_document_changed':False,'live_connection_verified':False}

def _json(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def _owned_write(path,data,kind):
    path=Path(path);raw=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):raise ValueError('Pairing/config links are not rewritten')
    old=path.read_bytes() if path.is_file() else None
    if old==raw:return {'changed':False,'path':str(path),'sha256':digest(raw)}
    if old is not None:
        existing=_json(path)
        if existing.get('schema_version')!=kind and not (kind=='archjia.bridge/1' and existing.get('protocol')==kind):raise ValueError('Existing file is not an owned pairing/config file')
    path.parent.mkdir(parents=True,exist_ok=True);backup=None
    if old is not None:
        backup=path.with_name(path.name+'.backup-'+uuid.uuid4().hex)
        with backup.open('xb') as stream:stream.write(old)
    temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    with temp.open('xb') as stream:stream.write(raw)
    temp.replace(path)
    return {'changed':True,'path':str(path),'sha256':digest(raw),'backup_path':str(backup) if backup else None}

def pair(project_root,pair_file=None,migrate_from=None,confirmed=False):
    if migrate_from is not None:
        raise ValueError('RELOCATION_REQUIRED: --migrate-from is retained only for argument compatibility and performs no writes. Use scripts/relocate.py plan and apply for a reviewed, gated directory migration.')
    project=Path(project_root).resolve()
    if not project.is_dir() or project==Path(project.anchor):raise ValueError('Choose an existing ArchJIA project directory')
    settings=project/'config/archjia.json';config_path=project/'state/native/bridge.json';token_path=project/'state/native/bridge-token'
    if _json(settings).get('product')!='ArchJIA':raise ValueError('Project identity is not ArchJIA')
    config=_json(config_path)
    if config.get('protocol')!='archjia.bridge/1':raise ValueError('Native configuration has an incompatible protocol')
    copy_config=json.loads(json.dumps(config));migration=None
    if Path(copy_config.get('token_file','')).resolve()!=token_path:raise ValueError('RELOCATION_REQUIRED: Token file is outside this project; use scripts/relocate.py plan and apply for directory migration')
    credential=token_path.read_text(encoding='utf-8-sig').strip()
    if not re.fullmatch('[0-9a-fA-F]{64}',credential):raise ValueError('Private native credential is invalid; existing file preserved')
    endpoint=copy_config.get('endpoints',{}).get('sketchup',{})
    if endpoint.get('host')!='127.0.0.1' or type(endpoint.get('port')) is not int or not 1024<=endpoint['port']<=65535:raise ValueError('Expected a loopback SketchUp endpoint')
    roots=copy_config.get('script_roots')
    if not isinstance(roots,list) or not roots or any(not Path(p).is_absolute() or not Path(p).is_dir() for p in roots):raise ValueError('Declared script roots must exist; migrate a moved project explicitly')
    destination=Path(pair_file).expanduser().absolute() if pair_file else pairing_path()
    if destination.is_symlink() or (hasattr(destination,'is_junction') and destination.is_junction()):raise ValueError('Pairing links are not rewritten')
    if destination.is_file() and _json(destination).get('schema_version')!='archjia-sketchup-pairing/1':raise ValueError('Existing pairing file is not an owned pairing format')
    pointer={'schema_version':'archjia-sketchup-pairing/1','protocol':'archjia.bridge/1','config_file':str(config_path),'project_root':str(project)}
    result={'ok':True,'dry_run':not confirmed,'pairing_file':str(destination),'config_file':str(config_path),'credential_bundled':False,
        'migration':migration,'project_mcp_refresh_required':bool(migration),'host_document_changed':False,'live_connection_verified':False}
    if confirmed:
        result['pairing_write']=_owned_write(destination,pointer,'archjia-sketchup-pairing/1')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--version',default='2025');p.add_argument('--output',type=Path)
    p.add_argument('--pair',type=Path);p.add_argument('--pair-file',type=Path);p.add_argument('--migrate-from',type=Path,help='Deprecated: refuses all writes; use scripts/relocate.py plan/apply');p.add_argument('--confirmed',action='store_true');a=p.parse_args();sys.stdout.reconfigure(encoding='utf-8')
    try:
        if a.migrate_from is not None:raise ValueError('RELOCATION_REQUIRED: --migrate-from performs no writes; use scripts/relocate.py plan and apply')
        if a.pair:r=pair(a.pair,a.pair_file,a.migrate_from,a.confirmed)
        elif a.output:r=build(a.version,a.output)
        else:raise ValueError('Set --output for a new self-contained RBZ or --pair for declarative local pairing')
    except Exception as e:r={'ok':False,'error':str(e)}
    print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(int(not r['ok']))
