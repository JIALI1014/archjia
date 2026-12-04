"""Accept the installed default SketchUp extension, without RubyStartup or source injection.

Only new processes, private pairing, and a new copy of an explicitly saved seed
are used. This is the real local user profile, not a clean Windows environment.
"""
from __future__ import annotations
import argparse,base64,hashlib,json,os,secrets,shutil,socket,subprocess,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.native import NativeClient,NativeError
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,data):Path(p).parent.mkdir(parents=True,exist_ok=True);Path(p).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def profile_year(executable,explicit=None):
 sys.path.insert(0,str(ROOT/'scripts'));from connect_hosts import executable_major
 major=executable_major(executable)
 detected=major if major is not None and 2020<=major<=2099 else 2000+major if major is not None and 20<=major<=99 else None
 if explicit is not None and (type(explicit) is not int or not 2020<=explicit<=2099):raise ValueError('Invalid explicit SketchUp profile year')
 if detected is not None and explicit is not None and detected!=explicit:raise ValueError('SketchUp executable/profile year conflict')
 if detected is None and explicit is None:raise ValueError('SketchUp version could not be verified; provide --profile-year and verify native host version')
 return detected if detected is not None else explicit

class Acceptance:
 def __init__(self,exe,seed,default_pairing=False,year=None):
  self.year=profile_year(exe,year)
  self.exe=exe;self.seed=seed;self.job=ROOT/'jobs/phase2-default-startup'/uuid.uuid4().hex;self.job.mkdir(parents=True)
  self.model=self.job/'ArchJIA-default-startup.skp';shutil.copy2(seed,self.model)
  self.project=self.job/'private-project';native=self.project/'state/native';native.mkdir(parents=True)
  (self.project/'config').mkdir();write(self.project/'config/archjia.json',{'product':'ArchJIA'})
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
  (native/'bridge-token').write_text(secrets.token_hex(32),encoding='utf-8')
  write(native/'bridge.json',{'protocol':'archjia.bridge/1','token_file':str(native/'bridge-token'),'endpoints':{'sketchup':{'host':'127.0.0.1','port':port}},'script_roots':[str(self.job)]})
  self.pairing=self.project/'pairing.json';write(self.pairing,{'schema_version':'archjia-sketchup-pairing/1','protocol':'archjia.bridge/1','config_file':str(native/'bridge.json'),'project_root':str(self.project)})
  self.default_pairing=default_pairing
  if default_pairing:
   sys.path.insert(0,str(ROOT/'scripts'));from build_sketchup_rbz import pairing_path
   self.pairing=pairing_path();pointer=json.loads(self.pairing.read_text(encoding='utf-8-sig'))
   if Path(pointer['project_root']).resolve()!=ROOT or Path(pointer['config_file']).resolve()!=ROOT/'state/native/bridge.json':raise RuntimeError('Default machine pairing belongs to another project; preserve it')
   self.project=ROOT
  self.client=NativeClient(self.project,'sketchup');self.pid=None;self.process=None;self.step=0
  self.plugins=(Path(os.environ['APPDATA'])/('SketchUp/SketchUp '+str(self.year)+'/SketchUp/Plugins')).resolve()
  self.foreign_before=self.foreign_plugins()
  self.report={'schema_version':'archjia-default-startup-acceptance/1','ok':False,'checks':[],'calls':[],'sessions':[],
   'job':str(self.job),'seed':str(seed),'seed_sha256':sha(seed),'model':str(self.model),'profile':str(self.plugins),'profile_year':self.year,'default_profile_scanner':True,
   'startup_injection':False,'default_machine_pairing':default_pairing,'pairing_override_scope':'None; actual machine pairing.' if default_pairing else 'Only the test process environment; no RubyStartup/RUBYLIB/RUBYOPT change.',
   'foreign_plugins_before':self.foreign_before,'clean_windows_verified':False}
  self.persist()
 def persist(self):write(self.job/'acceptance.json',self.report)
 def check(self,name,value,**data):
  self.report['checks'].append({'name':name,'passed':bool(value),**data});self.persist()
  if not value:raise AssertionError(name)
 def foreign_plugins(self):
  return {p.relative_to(self.plugins).as_posix():sha(p) for p in self.plugins.rglob('*') if p.is_file() and p.relative_to(self.plugins).parts[0] not in ('archjia_bridge','archjia_bridge.rb','archjia_startup.rb')}
 def read(self):
  result=self.client.call('get_document_info',{'timeout_seconds':10})['result']
  if result['process_id']!=self.pid or Path(result['path']).resolve()!=self.model.resolve():raise RuntimeError('Wrong private process/document')
  return result
 def launch(self):
  env=os.environ.copy()
  if self.default_pairing:env.pop('ARCHJIA_SKETCHUP_PAIRING_FILE',None)
  else:env['ARCHJIA_SKETCHUP_PAIRING_FILE']=str(self.pairing)
  command=[str(self.exe),str(self.model)]
  self.process=subprocess.Popen(command,cwd=str(self.job),env=env,creationflags=0x00000200 if os.name=='nt' else 0);self.pid=self.process.pid
  row={'process_id':self.pid,'command':command,'ruby_startup_present':False};self.report['sessions'].append(row);self.persist()
  deadline=time.monotonic()+120;last=None
  while time.monotonic()<deadline:
   if self.process.poll() is not None:raise RuntimeError('New private SketchUp exited: '+str(self.process.returncode))
   try:
    value=self.read();row['document']=value;self.persist();return value
   except (NativeError,RuntimeError) as error:last=str(error)
   time.sleep(1)
  raise RuntimeError('Default scanner did not establish private handshake: '+str(last))
 def call(self,method,params):
  info=self.read();self.step+=1;params=dict(params,confirmed=True,expected_process_id=self.pid,expected_document_key=info['document_key'],expected_document_path=info['path'],task_id='default-startup-'+self.job.name+'-'+str(self.step),timeout_seconds=45)
  request=self.job/('%03d-%s-request.json'%(self.step,method));write(request,{'method':method,'params':params,'identity':info,'submitted_once':True})
  row={'method':method,'request':str(request),'status':'SUBMITTED'};self.report['calls'].append(row);self.persist()
  try:result=self.client.call(method,params)['result']
  except NativeError as error:row.update(status='OUTCOME_UNCERTAIN' if error.code in ('EXECUTION_UNCERTAIN','UNKNOWN_OUTCOME') else 'ERROR_REPLIED',code=error.code,message=str(error));self.persist();raise
  write(request.with_name(request.stem.replace('-request','-result')+'.json'),result);row['status']='REPLIED';self.persist();return result
 def script(self,label,body):
  spec={'pid':self.pid,'path':str(self.model),'receipt':str(self.job/(label+'-receipt.json'))}
  encoded=base64.b64encode(json.dumps(spec).encode()).decode();path=self.job/(label+'.rb')
  if path.exists():raise RuntimeError('Script already attempted')
  source="# Generated by ArchJIA\nrequire 'json'\nrequire 'digest'\nrequire 'base64'\ns=JSON.parse(Base64.strict_decode64('"+encoded+"'))\nm=Sketchup.active_model\nraise 'Wrong PID' unless Process.pid==s['pid']\nraise 'Wrong private model' unless File.expand_path(m.path).tr('\\\\','/').downcase==File.expand_path(s['path']).tr('\\\\','/').downcase\nout={'process_id'=>Process.pid,'path'=>m.path}\n"+body+"\nFile.open(s['receipt'],File::WRONLY|File::CREAT|File::EXCL){|f|f.write(JSON.generate(out))}\nout\n"
  path.write_text(source,encoding='utf-8');reply=self.call('run_script',{'script_path':str(path),'sha256':sha(path)})
  if not Path(spec['receipt']).is_file():raise RuntimeError('No script receipt; inspect before recovery')
  return json.loads(Path(spec['receipt']).read_text(encoding='utf-8'))
 def loaded(self,label):
  result=self.script(label,"source=ArchJIA::SketchUpBridge.method(:start).source_location[0]\nout['bridge_source']=source\nout['bridge_sha256']=Digest::SHA256.file(source).hexdigest\nout['config_path']=ArchJIA::SketchUpBridge.configuration_path\nout['loaded_features']=$LOADED_FEATURES.grep(/archjia_bridge/)\nout['top_ids']=m.entities.map(&:persistent_id).sort\nout['modified']=m.modified?\nout['host_version']=Sketchup.version.to_s")
  self.check('default installed source loaded '+label,Path(result['bridge_source']).resolve()==self.plugins/'archjia_bridge/bridge.rb' and result['bridge_sha256']==sha(ROOT/'bridges/sketchup/bridge.rb') and Path(result['config_path']).resolve()==self.project/'state/native/bridge.json',evidence=result)
  if result['host_version'].split('.')[0]!=str(self.year-2000):raise RuntimeError('Native SketchUp version does not match the selected profile; preserve test model')
  return result
 def run(self):
  initial=self.launch();self.check('normal startup reads exact saved copy',not initial['modified'],identity=initial)
  first=self.loaded('first-normal-start')
  box=self.call('create_box',{'name':'ArchJIA default startup QA','position_mm':[12000,0,0],'dimensions_mm':[100,200,300],'tag':'ArchJIA default startup QA'})
  self.check('default loaded bridge creates native closed box',abs(box['volume_mm3']-6e6)<1,result=box)
  save=self.script('save-test-model',"out['saved']=m.save\nout['modified']=m.modified?\nout['top_ids']=m.entities.map(&:persistent_id).sort")
  self.check('native test saved without removing prior objects',save['saved'] and not save['modified'] and set(first['top_ids']).issubset(save['top_ids']) and len(save['top_ids'])==len(first['top_ids'])+1,evidence=save)
  first_pid=self.pid
  self.script('quit-saved-owned-test',"raise 'Unsaved test preserved' if m.modified?\nout['quit_scheduled']=true\nUI.start_timer(0.5,false){Sketchup.quit}")
  deadline=time.monotonic()+20
  while time.monotonic()<deadline and self.process.poll() is None:time.sleep(.25)
  self.check('saved owned first process exits normally',self.process.poll() is not None)
  second=self.launch();self.check('second normal startup uses new PID and saved model',self.pid!=first_pid and not second['modified'],identity=second)
  second_meta=self.loaded('second-normal-start')
  self.check('native IDs survive default restart',second_meta['top_ids']==save['top_ids'],evidence=second_meta)
  self.check('original saved seed unchanged',sha(self.seed)==self.report['seed_sha256'])
  after=self.foreign_plugins();self.check('unrelated plugin files unchanged during normal-start acceptance',after==self.foreign_before)
  self.report.update(ok=True,check_count=len(self.report['checks']),foreign_plugins_after=after,model_sha256=sha(self.model),scope='Installed SketchUp '+first['host_version']+' on this user profile, current source; not all versions or clean Windows.')
  self.persist();return self.report

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',type=Path,required=True);p.add_argument('--seed',type=Path,required=True);p.add_argument('--confirmed',action='store_true');p.add_argument('--default-pairing',action='store_true');p.add_argument('--profile-year',type=int);args=p.parse_args()
 if not args.confirmed:p.error('--confirmed is required for private native QA edits')
 if not args.executable.is_file() or not args.seed.is_file() or args.seed.suffix.lower()!='.skp':p.error('Explicit existing SketchUp executable and saved seed required')
 value=Acceptance(args.executable.resolve(),args.seed.resolve(),args.default_pairing,args.profile_year)
 try:result=value.run()
 except Exception as error:value.report.update(error=str(error),error_type=type(error).__name__,automatic_replay=False);value.persist();print(json.dumps({'ok':False,'report':str(value.job/'acceptance.json'),'error':str(error)}));return 1
 print(json.dumps({'ok':True,'checks':result['check_count'],'report':str(value.job/'acceptance.json')}));return 0
if __name__=='__main__':raise SystemExit(main())
