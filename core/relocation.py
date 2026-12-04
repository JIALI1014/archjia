"""Fail-closed, per-host attestation after a directory relocation.

The only pending-gate exception is a byte-exact, generated read-only probe.
It cannot execute arbitrary reviewed scripts, mutate geometry, or certify a
different process. This is local setup integrity, not a code sandbox.
"""
from __future__ import annotations
import copy,hashlib,json,os,re,uuid
from pathlib import Path

SCHEMA='archjia-relocation-gate/1'
HOSTS=('sketchup','rhino','blender','cad','revit')
def digest(raw):return hashlib.sha256(raw).hexdigest()
def encoded(value):return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def primary_gate_path(root):return Path(root)/'state/native/relocation-gate.json'
def recovery_path(root):return Path(root)/'state/native/relocation-recovery.json'
def present(path):return path.exists() or path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction())
def gate_path(root):return recovery_path(root) if present(recovery_path(root)) else primary_gate_path(root)
def key(path):return os.path.normcase(os.path.realpath(path))
def _local(path):
    path=Path(path).absolute()
    for part in [*path.parents,path]:
        if part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction()):raise ValueError('Linked relocation state is refused')
    return path
def initial(root,previous,migration_id,config_raw):
    return {'schema_version':SCHEMA,'migration_id':migration_id,'root':str(Path(root).resolve()),'from_root':str(Path(previous).absolute()),
            'config_sha256':digest(config_raw),'hosts':{host:{'state':'pending'} for host in HOSTS},
            'scope':'Current native host configuration identity; historical jobs and bindings are not migrated or replayed.'}
def status(root,host,identity=None):
    path=gate_path(root)
    if not path.exists() and not path.is_symlink() and not (hasattr(path,'is_junction') and path.is_junction()):return {'required':False,'state':'not_required','host':host}
    try:
        _local(path);data=read(path)
        if data.get('schema_version')!=SCHEMA or not re.fullmatch('[0-9a-f]{32}',data.get('migration_id','')):raise ValueError('Invalid migration gate identity')
        if data.get('recovery_required') is True:return {'required':True,'state':'recovery_required','host':host,'recovery_marker':str(path)}
        if key(data.get('root',''))!=key(root):raise ValueError('Invalid migration gate root; restore the expected directory before attestation')
        if digest((Path(root)/'state/native/bridge.json').read_bytes())!=data['config_sha256']:raise ValueError('Configuration changed after relocation; a new reviewed migration is required')
        row=data['hosts'][host]
        if row.get('state') not in ('pending','verified'):raise ValueError('Invalid migration host state')
        if row['state']=='verified':
            proof=_local(Path(row['proof_path']))
            expected=Path(root)/'state/relocations'/data['migration_id']/'verify'
            if not proof.is_relative_to(expected) or digest(proof.read_bytes())!=row['proof_sha256']:raise ValueError('Attestation receipt changed')
            evidence=read(proof)
            if evidence.get('schema_version')!='archjia-relocation-proof/1' or evidence.get('ok') is not True or evidence.get('host')!=host or evidence.get('process_id')!=row['process_id'] or evidence.get('config_sha256')!=data['config_sha256']:raise ValueError('Attestation receipt identity invalid')
            attempt=_local(evidence['attempt'])
            if attempt.parent!=proof.parent:raise ValueError('Attestation attempt leaves its receipt folder')
            requested=_attempt(root,attempt);runtime=evidence['proof']
            script=attempt.parent/('read-only-proof'+('.rb' if host=='sketchup' else '.py'))
            raw=proof_source(requested).encode('utf-8')
            if requested['host']!=host or requested.get('phase')!='submitted' or script.read_bytes()!=raw or evidence['script_sha256']!=digest(raw) or requested['script_sha256']!=digest(raw):raise ValueError('Attested script bytes changed')
            if runtime.get('nonce')!=requested['nonce'] or runtime.get('host')!=host or runtime.get('process_id')!=row['process_id'] or runtime.get('document_key')!=requested['expected']['document_key'] or runtime.get('runtime_root_verified') is not True or runtime.get('credential_matches') is not True:raise ValueError('Attestation body invalid')
            if identity is None or identity.get('process_id')==row['process_id']:
                return {'required':False,'state':'verified','host':host,'process_id':row['process_id'],'migration_id':data['migration_id']}
            return {'required':True,'state':'new_process_requires_attestation','host':host,'migration_id':data['migration_id']}
        return {'required':True,'state':'pending','host':host,'migration_id':data['migration_id']}
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        return {'required':True,'state':'invalid_gate','host':host,'error':str(error)}

def mask(root,host,method,reply):
    path=gate_path(root)
    if not present(path) and not present(recovery_path(root)):return reply
    if not isinstance(reply,dict):return reply
    info=reply.get('result');identity=info if isinstance(info,dict) and 'process_id' in info else info.get('document') if isinstance(info,dict) and isinstance(info.get('document'),dict) else None
    state=status(root,host,identity)
    if isinstance(info,dict):
        info=dict(info);info['relocation']=state
        if state['required']:
            info.update(mutation_ready=False,script_execution_ready=False,modeling_ready=False,relocation_verification_required=True)
            if isinstance(info.get('document'),dict):info['document']=dict(info['document'],mutation_ready=False,script_execution_ready=False,modeling_ready=False,relocation_verification_required=True)
        reply=dict(reply,result=info)
    return reply

def proof_source(spec):
    """The source is a pure runtime/config read; no host-model setter is used."""
    host=spec['host'];root=Path(spec['root']);expected=spec['expected'];token_hash=spec['credential_sha256']
    common={'nonce':spec['nonce'],'host':host,'expected_pid':expected['process_id'],'expected_document_key':expected['document_key'],
            'root':str(root),'config_file':str(root/'state/native/bridge.json'),'token_file':str(root/'state/native/bridge-token'),
            'credential_sha256':token_hash,'bridge_file':str(root/'bridges'/host/'bridge.py'),'transport_file':str(root/'bridges/python_transport.py')}
    if host=='blender':common['semantic_file']=str(root/'bridges/blender/semantic.py')
    if host=='sketchup':
        common['bridge_sha256']=digest((root/'bridges/sketchup/bridge.rb').read_bytes())
        import base64
        payload=base64.b64encode(json.dumps(common).encode()).decode()
        return """# Generated by ArchJIA
require 'json'
require 'base64'
require 'digest'
s=JSON.parse(Base64.strict_decode64('PAYLOAD'))
b=ArchJIA::SketchUpBridge
d=b.document_info(Sketchup.active_model)
raise 'Relocation proof document changed' unless Process.pid==s['expected_pid'] && d['document_key']==s['expected_document_key']
normalize=lambda{|p|File.realpath(p).tr('\\\\','/').downcase}
config=b.configuration_path
raise 'Old in-memory bridge configuration preserved' unless normalize.call(config)==normalize.call(s['config_file'])
raise 'Old bridge credential' unless Digest::SHA256.hexdigest(b.instance_variable_get(:@token))==s['credential_sha256']
source=b.method(:start).source_location[0]
raise 'Installed bridge source differs' unless Digest::SHA256.file(source).hexdigest==s['bridge_sha256']
roots=b.instance_variable_get(:@roots)
configured=JSON.parse(File.read(s['config_file'],encoding:'UTF-8').sub(/\\A\\uFEFF/,''))
raise 'Old runtime credential path' unless normalize.call(configured['token_file'])==normalize.call(s['token_file'])
raise 'Runtime script roots differ from migrated configuration' unless roots.map{|p|normalize.call(p)}.sort==configured['script_roots'].map{|p|normalize.call(p)}.sort
raise 'New root is outside runtime script roots' unless roots.any?{|p|normalize.call(s['root'])==normalize.call(p) || normalize.call(s['root']).start_with?(normalize.call(p)+'/')}
{'nonce'=>s['nonce'],'host'=>s['host'],'process_id'=>Process.pid,'document_key'=>d['document_key'],'config_file'=>config,'bridge_source'=>source,'credential_matches'=>true,'runtime_root_verified'=>true}
""".replace('PAYLOAD',payload)
    if host not in ('rhino','blender'):raise ValueError('This host has no read-only native script attestation')
    import base64
    payload=base64.b64encode(json.dumps(common).encode()).decode()
    source="""# Generated by ArchJIA
import os,sys,json,hashlib,base64
s=json.loads(base64.b64decode('PAYLOAD').decode('utf-8'))
def normalized(path):return os.path.normcase(os.path.realpath(path))
HOST_MODULE
if module is None or getattr(module,'_server',None) is None:raise RuntimeError('Owned runtime module missing')
identity=module.identity()
if os.getpid()!=s['expected_pid'] or identity['document_key']!=s['expected_document_key']:raise RuntimeError('Relocation proof document changed')
if normalized(module.__file__)!=normalized(s['bridge_file']) or normalized(module.dispatch.__code__.co_filename)!=normalized(s['bridge_file']):raise RuntimeError('Old in-memory bridge source preserved')
transport=sys.modules.get('python_transport')
if transport is None or normalized(transport.__file__)!=normalized(s['transport_file']):raise RuntimeError('Old in-memory transport preserved')
SEMANTIC_PROOF
runtime=module._server.config
if normalized(runtime.get('token_file',''))!=normalized(s['token_file']):raise RuntimeError('Old in-memory configuration preserved')
if hashlib.sha256(module._server.token.encode('ascii')).hexdigest()!=s['credential_sha256']:raise RuntimeError('Old in-memory credential')
with open(s['config_file'],'rb') as stream:configured=json.loads(stream.read().decode('utf-8-sig'))
if runtime!=configured:raise RuntimeError('Runtime and migrated configuration differ')
ARCHJIA_RESULT={'nonce':s['nonce'],'host':s['host'],'process_id':os.getpid(),'document_key':identity['document_key'],'bridge_source':module.__file__,'transport_source':transport.__file__,'credential_matches':True,'runtime_root_verified':True}
""".replace('PAYLOAD',payload)
    body="import scriptcontext\nmodule=scriptcontext.sticky.get('ArchJIA.Native.Rhino')" if host=='rhino' else "import bpy\nmodule=bpy.app.driver_namespace.get('ArchJIA.Native.Blender')"
    semantic="if normalized(module.compile_model.__code__.co_filename)!=normalized(s['semantic_file']) or normalized(module.prism_mesh.__code__.co_filename)!=normalized(s['semantic_file']):raise RuntimeError('Old in-memory semantic source preserved')" if host=='blender' else ''
    return source.replace('HOST_MODULE',body).replace('SEMANTIC_PROOF',semantic)

def _attempt(root,path):
    path=_local(path);base=Path(root)/'state/relocations'
    if not path.is_relative_to(base) or path.name!='attempt.json' or path.parent.parent.name!='verify':raise ValueError('Invalid verification attempt location')
    value=read(path);gate=read(gate_path(root))
    if gate.get('schema_version')!=SCHEMA or key(gate.get('root',''))!=key(root):raise ValueError('Migration gate identity changed')
    if value.get('schema_version')!='archjia-relocation-proof-attempt/1' or value['migration_id']!=gate['migration_id'] or path.parent.parent.parent.name!=gate['migration_id'] or key(value['root'])!=key(root):raise ValueError('Attempt identity differs from migration')
    if value['config_sha256']!=digest((Path(root)/'state/native/bridge.json').read_bytes()):raise ValueError('Configuration changed during proof')
    if value['config_sha256']!=gate['config_sha256']:raise ValueError('Attempt configuration differs from reviewed migration')
    if value['credential_sha256']!=digest((Path(root)/'state/native/bridge-token').read_bytes().strip()):raise ValueError('Credential changed during proof')
    return value

def allowed_proof(root,host,method,params,expected):
    """A queued mutation cannot opt out of the gate with a flag or task name."""
    if method!='run_script' or host not in ('sketchup','rhino','blender'):return False
    try:
        if read(gate_path(root)).get('recovery_required') is True:return False
        script=_local(params['script_path']);attempt=script.parent/'attempt.json';value=_attempt(root,attempt)
        suffix='.rb' if host=='sketchup' else '.py'
        if script.name!='read-only-proof'+suffix or value['host']!=host or value.get('phase')!='submitted' or (script.parent/'proof.json').exists():return False
        raw=proof_source(value).encode('utf-8')
        if script.read_bytes()!=raw or params.get('sha256')!=digest(raw) or value['script_sha256']!=digest(raw):return False
        identity=value['expected']
        return params.get('confirmed') is True and params.get('task_id')==value['task_id'] and expected=={'process_id':identity['process_id'],'document_key':identity['document_key']} and params.get('expected_process_id')==identity['process_id'] and params.get('expected_document_key')==identity['document_key']
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return False

def guard(root,host,method,params,expected,read_methods):
    if method in read_methods:return
    state=status(root,host,expected)
    if state['required'] and not allowed_proof(root,host,method,params,expected):
        from core.native import NativeError
        raise NativeError('RELOCATION_VERIFICATION_REQUIRED','New directory has not attested this host process; run the read-only relocation verification. '+state['state'])

def verify(root,host,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit intent is required to run a read-only native configuration proof')
    root=_local(root).resolve();path=_local(gate_path(root));gate=read(path)
    if gate.get('recovery_required') is True:raise ValueError('RELOCATION_RECOVERY_REQUIRED: incomplete reference recovery must be reviewed before any host can be attested')
    if gate.get('schema_version')!=SCHEMA or key(gate['root'])!=key(root):raise ValueError('Invalid migration gate')
    if digest((root/'state/native/bridge.json').read_bytes())!=gate['config_sha256']:raise ValueError('Configuration changed after migration; prepare a new reviewed migration')
    if host not in ('sketchup','rhino','blender'):raise ValueError('RELOCATION_PROOF_UNSUPPORTED: this host stays pending; no manual clearance is provided')
    from core.native import NativeClient
    client=NativeClient(root,host);identity=client.call('get_document_info',{'timeout_seconds':15})['result']
    if type(identity.get('process_id')) is not int or not re.fullmatch('[0-9a-fA-F]{64}',identity.get('document_key','')):raise ValueError('Native document identity missing')
    if status(root,host,identity)['state']=='verified':return {'ok':True,'already_verified':True,'host':host,'process_id':identity['process_id']}
    identifier=uuid.uuid4().hex;folder=root/'state/relocations'/gate['migration_id']/'verify'/identifier;_local(folder);folder.mkdir(parents=True)
    value={'schema_version':'archjia-relocation-proof-attempt/1','migration_id':gate['migration_id'],'root':str(root),'host':host,'expected':identity,'nonce':uuid.uuid4().hex,
           'credential_sha256':digest((root/'state/native/bridge-token').read_bytes().strip()),'config_sha256':digest((root/'state/native/bridge.json').read_bytes()),'phase':'prepared','task_id':'relocation-proof-'+identifier}
    script=folder/('read-only-proof'+('.rb' if host=='sketchup' else '.py'));raw=proof_source(value).encode('utf-8');script.write_bytes(raw);value['script_sha256']=digest(raw)
    attempt=folder/'attempt.json';attempt.write_bytes(encoded(value));before_gate=path.read_bytes()
    params={'script_path':str(script),'sha256':digest(raw),'confirmed':True,'task_id':value['task_id'],'expected_process_id':identity['process_id'],'expected_document_key':identity['document_key'],'timeout_seconds':30}
    if host=='rhino':params.update(expected_document_path=identity['path'],expected_document_runtime_serial_number=identity['document_runtime_serial_number'])
    value['phase']='submitted';attempt.write_bytes(encoded(value))
    try:
        reply=client.call('run_script',params)['result'];proof=reply.get('value') if host=='sketchup' else reply.get('result')
        if not isinstance(proof,dict) or proof.get('nonce')!=value['nonce'] or proof.get('host')!=host or proof.get('process_id')!=identity['process_id'] or proof.get('document_key')!=identity['document_key'] or proof.get('runtime_root_verified') is not True or proof.get('credential_matches') is not True:raise ValueError('Runtime proof did not attest the new root')
        after=client.call('get_document_info',{'timeout_seconds':15})['result']
        if after['process_id']!=identity['process_id'] or after['document_key']!=identity['document_key']:raise ValueError('Document changed during verification')
        evidence={'schema_version':'archjia-relocation-proof/1','ok':True,'host':host,'process_id':identity['process_id'],'document_key':identity['document_key'],'proof':proof,'config_sha256':value['config_sha256'],'script_sha256':value['script_sha256'],'attempt':str(attempt),'model_modified_by_proof':False}
        proof_path=folder/'proof.json';proof_path.write_bytes(encoded(evidence))
        if path.read_bytes()!=before_gate:raise ValueError('Migration gate changed concurrently; proof retained without clearance')
        gate['hosts'][host]={'state':'verified','process_id':identity['process_id'],'proof_path':str(proof_path),'proof_sha256':digest(proof_path.read_bytes())}
        temporary=_local(path.with_name('.relocation-gate-'+identifier+'.tmp'))
        with temporary.open('xb') as output:output.write(encoded(gate))
        os.replace(temporary,path)
        return {'ok':True,'host':host,'process_id':identity['process_id'],'proof_path':str(proof_path),'model_modified_by_proof':False,'remaining_pending_hosts':[h for h in HOSTS if gate['hosts'][h]['state']!='verified']}
    except Exception as error:
        value.update(phase='failed_or_unproven',error=str(error),automatic_replay=False);attempt.write_bytes(encoded(value));raise

def verified_successor(root,current_raw,initial_raw):
    """Allow rollback after legitimate per-host proof transitions, not edits."""
    try:
        current=json.loads(current_raw);original=json.loads(initial_raw)
        if {k:v for k,v in current.items() if k!='hosts'}!={k:v for k,v in original.items() if k!='hosts'}:return False
        for host in HOSTS:
            if current['hosts'][host]==original['hosts'][host]:continue
            if original['hosts'][host]!={'state':'pending'} or status(root,host).get('state')!='verified':return False
        return True
    except (ValueError,KeyError,TypeError,AttributeError):return False
