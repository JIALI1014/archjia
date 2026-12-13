"""Initialize only ArchJIA-owned state and project configuration."""
import argparse,hashlib,json,os,secrets,sys,re,shutil,tomllib
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RELEASE_VERSION=json.loads((ROOT/'release-config.json').read_text(encoding='utf-8-sig')).get('version','0.10.0-preview') if (ROOT/'release-config.json').is_file() else '0.10.0-preview'
def save(path,text):
    if path.exists() and path.read_text(encoding='utf-8')==text:return
    if path.exists():
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
        backup=ROOT/'_audit/setup-backups'/stamp/path.relative_to(ROOT)
        backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,backup)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(text,encoding='utf-8')
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    save(path,json.dumps(value,ensure_ascii=False,indent=2)+'\n')

def toml_line_state(line,quote=None):
    """Find comments/headers without treating multiline string contents as TOML."""
    index=0
    while index<len(line):
        if quote:
            if '"' in quote and line[index]=='\\':index+=2;continue
            if line.startswith(quote,index):
                end=index+len(quote)
                if len(quote)==3:
                    while end<len(line) and line[end]==quote[0]:end+=1
                index=end;quote=None
            else:index+=1
        elif line[index]=='#':return quote,index
        elif line[index] in ('"',"'"):
            quote=line[index]*3 if line.startswith(line[index]*3,index) else line[index];index+=len(quote)
        else:index+=1
    return quote,None

def toml_table_bounds(text,name):
    headers=[];quote=None;offset=0
    for line in text.splitlines(keepends=True):
        if quote is None and re.match(r'^[ \t]*\[',line):headers.append((offset,offset+len(line),line))
        quote,_=toml_line_state(line,quote);offset+=len(line)
    pattern=r'\['+re.escape(name)+r'\][ \t]*(?:#[^\r\n]*)?(?:\r?\n)?'
    for index,(start,end,line) in enumerate(headers):
        if re.fullmatch(pattern,line):return end,headers[index+1][0] if index+1<len(headers) else len(text)
    return None

def merge_toml_block(block,values,current):
    for key,value in values.items():
        # Equivalent existing values keep their quoting, spacing and comments.
        expected=json.loads(value)
        if key in current and type(current[key]) is type(expected) and current[key]==expected:continue
        expression=r'(?m)^[ \t]*(?:'+re.escape(key)+'|"'+re.escape(key)+'"|\''+re.escape(key)+r"')[ \t]*=([^\r\n]*)"
        def replacement(match):
            raw=match.group(1);_,comment=toml_line_state(raw);suffix=''
            if comment is not None:
                while comment and raw[comment-1] in ' \t':comment-=1
                suffix=raw[comment:]
            return key+' = '+value+suffix
        if re.search(expression,block):block=re.sub(expression,replacement,block)
        else:block+=('' if not block or block.endswith('\n') else '\n')+key+' = '+value+'\n'
    return block

def append_toml_table(text,name,body):
    if text and not text.endswith('\n'):text+='\n'
    if text and not text.endswith('\n\n'):text+='\n'
    return text+'['+name+']\n'+body

def preflight_native(root):
    """Do not pair a freshly extracted/moved project with another copy's token."""
    root=Path(root).resolve();native=root/'state/native';token=native/'bridge-token';path=native/'bridge.json'
    if token.exists() and not re.fullmatch(r'[0-9a-fA-F]{64}',token.read_text(encoding='utf-8-sig').strip()):raise ValueError('Invalid native credential; existing file preserved')
    if not path.exists():return
    value=json.loads(path.read_text(encoding='utf-8-sig'))
    if value.get('protocol')!='archjia.bridge/1':raise ValueError('NATIVE_CONFIG_PROTOCOL: existing configuration preserved')
    reference=Path(value.get('token_file',''))
    if not reference.is_absolute() or reference.resolve()!=token.resolve():raise ValueError('NATIVE_CONFIG_RELOCATION_REQUIRED: this copy references another project; use the explicit reviewed directory migration, or extract a clean distribution')
    if not token.is_file():raise ValueError('NATIVE_CREDENTIAL_MISSING: existing configuration preserved; do not generate a replacement silently')
    endpoints=value.get('endpoints',{})
    for host,endpoint in endpoints.items():
        if host not in ('sketchup','rhino','blender','revit') or not isinstance(endpoint,dict) or endpoint.get('host')!='127.0.0.1' or type(endpoint.get('port')) is not int or not 1024<=endpoint['port']<=65535:raise ValueError('NATIVE_CONFIG_ENDPOINT: expected owned loopback endpoints')
    if set(endpoints)!=set(('sketchup','rhino','blender','revit')):raise ValueError('NATIVE_CONFIG_ENDPOINT: one endpoint per native host is required')

def skill_links(root,create=False):
    """Verify ownership/target before creating any project-local skill links."""
    root=Path(root).resolve();planned=[]
    for skill in (root/'skills').iterdir():
        if not (skill/'SKILL.md').is_file():continue
        destination=root/'.agents/skills'/skill.name
        for parent in (root/'.agents',root/'.agents/skills'):
            if parent.is_symlink() or (hasattr(parent,'is_junction') and parent.is_junction()):raise ValueError('SKILL_LINK_PARENT_CONFLICT: project skills parent redirects; preserved')
        linked=destination.is_symlink() or (hasattr(destination,'is_junction') and destination.is_junction())
        if linked:
            if destination.resolve(strict=False)!=skill.resolve():raise ValueError('SKILL_LINK_TARGET_CONFLICT: '+str(destination)+'; use the reviewed directory migration for an exact old-root link')
            continue
        if destination.exists():raise ValueError('SKILL_LINK_TARGET_CONFLICT: existing non-link entry preserved: '+str(destination))
        planned.append((destination,skill))
    if create:
        import subprocess
        for destination,skill in planned:
            destination.parent.mkdir(parents=True,exist_ok=True)
            if destination.exists() or destination.is_symlink() or (hasattr(destination,'is_junction') and destination.is_junction()):raise ValueError('Skill destination changed after preflight')
            if os.name!='nt':destination.symlink_to(skill,target_is_directory=True);continue
            q=lambda value:"'"+str(value).replace("'","''")+"'"
            command='New-Item -ItemType Junction -Path '+q(destination)+' -Target '+q(skill)+' | Out-Null'
            subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],check=True,capture_output=True)
    return {'links_to_create':len(planned),'external_links_replaced':False}
def main():
    p=argparse.ArgumentParser();p.add_argument('--skills',action='store_true');p.add_argument('--tool-profile',choices=['discovery','all'],default='discovery');a=p.parse_args()
    preflight_native(ROOT)
    if a.skills:skill_links(ROOT)
    config=ROOT/'config/archjia.json'
    if not config.exists():write(config,{'product':'ArchJIA','version':RELEASE_VERSION,'bridge_mode':'native','protocol':'archjia.bridge/1','cad_backend':'auto','comfy_url':'http://127.0.0.1:8188','optional_providers':{'comfyui':'probe-before-use','ifcopenshell':'probe-before-use','pascal':'optional','rhinoai':'requires-compatible-rhino','speckle':'optional','honeybee':'optional'}})
    settings=json.loads(config.read_text(encoding='utf-8-sig'))
    if settings.get('product')!='ArchJIA' or settings.get('protocol')!='archjia.bridge/1':raise ValueError('Project configuration identity is not ArchJIA; existing file preserved')
    settings.setdefault('version',RELEASE_VERSION);write(config,settings)
    (ROOT/'state').mkdir(exist_ok=True)
    native=ROOT/'state/native';native.mkdir(parents=True,exist_ok=True)
    token=native/'bridge-token'
    if not token.exists():
        with token.open('x',encoding='utf-8') as f:f.write(secrets.token_hex(32))
    credential=token.read_text(encoding='utf-8-sig').strip()
    if not re.fullmatch(r'[0-9a-fA-F]{64}',credential):raise ValueError('Invalid native credential; existing file preserved')
    native_config=native/'bridge.json'
    if not native_config.exists():
        write(native_config,{'protocol':'archjia.bridge/1','token_file':str(token).replace(chr(92),'/'),
            'script_roots':[str(ROOT).replace(chr(92),'/')],
            'endpoints':{app:{'host':'127.0.0.1','port':port} for app,port in [('sketchup',19877),('rhino',19878),('blender',19879),('revit',19880)]}})
    py=str(ROOT/'runtime/python/python.exe') if os.name=='nt' else sys.executable
    cli=str(ROOT/'scripts/archjia.py')
    mcp={'mcpServers':{'archjia':{'title':'ArchJIA','command':py,'args':['-B',cli,'--serve'],'cwd':str(ROOT),'disabled':False,'env':{'PYTHONDONTWRITEBYTECODE':'1'}}}}
    existing=json.loads((ROOT/'.mcp.json').read_text(encoding='utf-8')) if (ROOT/'.mcp.json').exists() else {}
    if not isinstance(existing,dict) or not isinstance(existing.get('mcpServers',{}),dict):raise ValueError('Existing .mcp.json has invalid structure; preserved without changes')
    servers=existing.setdefault('mcpServers',{})
    owned=servers.setdefault('archjia',{})
    preserved_env=owned.get('env',{})
    if not isinstance(preserved_env,dict):raise ValueError('ArchJIA env must be an object; existing configuration preserved')
    owned.update(mcp['mcpServers']['archjia'])
    owned['env']={**preserved_env,**mcp['mcpServers']['archjia']['env']}
    owned['env']['ARCHJIA_TOOL_PROFILE']=a.tool_profile
    write(ROOT/'.mcp.json',existing)
    # Scope discovery to this project; never edit user config or original marketplace.
    (ROOT/'.codex').mkdir(exist_ok=True)
    (ROOT/'.codex-plugin').mkdir(exist_ok=True)
    path=ROOT/'.codex/config.toml'
    text=path.read_text(encoding='utf-8') if path.exists() else ''
    parsed=tomllib.loads(text)
    bounds=toml_table_bounds(text,'mcp_servers.archjia')
    if not bounds and 'archjia' in parsed.get('mcp_servers',{}):raise ValueError('Nonstandard existing ArchJIA TOML table; preserved without changes')
    values={'command':json.dumps(py),'args':json.dumps(['-B',cli,'--serve']),'cwd':json.dumps(str(ROOT)),'startup_timeout_sec':'30','enabled':'true'}
    if bounds:
        start,stop=bounds;block=merge_toml_block(text[start:stop],values,parsed['mcp_servers']['archjia'])
        text=text[:start]+('' if text[:start].endswith('\n') else '\n')+block+text[stop:]
    else:text=append_toml_table(text,'mcp_servers.archjia',''.join(key+' = '+value+'\n' for key,value in values.items()))
    bounds=toml_table_bounds(text,'mcp_servers.archjia.env')
    env_values={key:json.dumps(value) for key,value in {'ARCHJIA_TOOL_PROFILE':a.tool_profile,'PYTHONDONTWRITEBYTECODE':'1'}.items()}
    if bounds:
        start,stop=bounds;block=merge_toml_block(text[start:stop],env_values,parsed.get('mcp_servers',{}).get('archjia',{}).get('env',{}))
        text=text[:start]+('' if text[:start].endswith('\n') else '\n')+block+text[stop:]
    else:
        if parsed.get('mcp_servers',{}).get('archjia',{}).get('env') is not None:
            raise ValueError('Nonstandard inline ArchJIA env table; preserved for review')
        text=append_toml_table(text,'mcp_servers.archjia.env',''.join(key+' = '+value+'\n' for key,value in env_values.items()))
    tomllib.loads(text)
    save(path,text)
    manifest={'name':'archjia','version':RELEASE_VERSION,'description':'ArchJIA native architectural AI modeling, scheme reporting and modular extensions.','author':{'name':'ArchJIA'},'license':'Apache-2.0','skills':'./skills/','mcpServers':'./.mcp.json','requires_local_executor':True,'interface':{'displayName':'ArchJIA','shortDescription':'Architectural modeling, design reporting and verified local workflows.','developerName':'ArchJIA','category':'Productivity','defaultPrompt':['Use ArchJIA to inspect the active model, model my design and verify the result.']}}
    manifest['version']=settings['version'];write(ROOT/'.codex-plugin/plugin.json',manifest)
    if a.skills:
        skill_links(ROOT,create=True)
    print(json.dumps({'ok':True,'product':'ArchJIA','project':str(ROOT),'original_configuration_changed':False,'project_mcp_configured':True,'global_config_changed':False,'project_trust_changed':False,'mcp_loaded_in_ai_client':False,'next_action':'Open this directory in your AI client and approve its ordinary project trust/loading prompt if required. Installation is separate from live host document readiness.'},ensure_ascii=False))
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:code=main()
    except Exception as error:
        print(json.dumps({'ok':False,'error':str(error),'global_config_changed':False,'host_documents_changed':False},ensure_ascii=False));code=1
    raise SystemExit(code)
