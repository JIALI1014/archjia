"""Execute relocated archive code and verify credentials/config remain external."""
import hashlib,importlib.util,json,os,shutil,socket,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'tests'))
import build_sketchup_rbz as package
from test_native_sketchup import run_ruby


def project(root,port=19877):
    (root/'config').mkdir(parents=True);(root/'state/native').mkdir(parents=True)
    (root/'config/archjia.json').write_text(json.dumps({'product':'ArchJIA'}))
    (root/'state/native/bridge-token').write_text('ab'*32)
    config={'protocol':'archjia.bridge/1','token_file':str(root/'state/native/bridge-token'),'script_roots':[str(root)],'endpoints':{'sketchup':{'host':'127.0.0.1','port':port}}}
    (root/'state/native/bridge.json').write_text(json.dumps(config));return config


class PortableSketchUpTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory(prefix='archjia-portable-');self.folder=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def test_archive_self_contains_exact_code_not_pairing_or_credentials(self):
        first=package.build('2025',self.folder/'one.rbz');second=package.build('2024',self.folder/'two.rbz')
        self.assertTrue(first['self_contained_distribution']);self.assertFalse(first['requires_fixed_project_root'])
        self.assertEqual(first['sha256'],second['sha256'])
        with zipfile.ZipFile(self.folder/'one.rbz') as archive:
            self.assertEqual(set(archive.namelist()),set(package.package_members(ROOT)));manifest=json.loads(archive.read('archjia_bridge/package.json'))
            self.assertIn('archjia_bridge/workbench.rb',archive.namelist());self.assertIn('archjia_bridge/workbench.html',archive.namelist())
            for name,expected in manifest['files'].items():self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(),expected)
            for name in archive.namelist():
                self.assertNotIn('state/',name);self.assertNotIn(b'F:/ArchJIA',archive.read(name));self.assertNotIn(('ab'*32).encode(),archive.read(name))
        with self.assertRaises(FileExistsError):package.build('2025',self.folder/'one.rbz')

    def test_pairing_dry_run_and_move_preserve_source_and_local_secret(self):
        old=self.folder/'original';project(old)
        pointer=self.folder/'machine/pairing.json';review=package.pair(old,pointer)
        self.assertTrue(review['dry_run']);self.assertFalse(pointer.exists())
        paired=package.pair(old,pointer,confirmed=True);before=(old/'state/native/bridge.json').read_bytes();old_secret=(old/'state/native/bridge-token').read_bytes()
        moved=self.folder/'relocated';old.rename(moved)
        with self.assertRaises(ValueError):package.pair(moved,pointer,confirmed=True)
        pointer_before=pointer.read_bytes()
        with self.assertRaisesRegex(ValueError,'RELOCATION_REQUIRED'):package.pair(moved,pointer,migrate_from=old,confirmed=True)
        self.assertEqual((moved/'state/native/bridge.json').read_bytes(),before);self.assertEqual(pointer.read_bytes(),pointer_before)
        import relocate
        review=relocate.plan(moved,old,pointer);migrated=relocate.apply(review['plan_path'],review['sha256'],True)
        self.assertTrue(migrated['ok']);self.assertFalse(old.exists())
        self.assertEqual((moved/'state/native/bridge-token').read_bytes(),old_secret)
        after=json.loads((moved/'state/native/bridge.json').read_text());self.assertEqual(Path(after['token_file']),moved/'state/native/bridge-token')
        self.assertEqual(after['script_roots'],[str(moved)]);self.assertEqual(json.loads(pointer.read_text())['project_root'],str(moved))
        self.assertNotIn(old_secret,pointer.read_bytes())
        from core.relocation import status
        self.assertTrue(status(moved,'sketchup')['required'])

    def test_foreign_pairing_and_nonlocal_endpoint_are_refused(self):
        root=self.folder/'project';config=project(root);pointer=self.folder/'pairing.json';pointer.write_text('{"schema_version":"foreign"}')
        with self.assertRaises(ValueError):package.pair(root,pointer,confirmed=True)
        self.assertEqual(pointer.read_text(),'{"schema_version":"foreign"}')
        config['endpoints']['sketchup']['host']='0.0.0.0';(root/'state/native/bridge.json').write_text(json.dumps(config))
        with self.assertRaises(ValueError):package.pair(root,self.folder/'new-pointer.json',confirmed=True)

    def test_relocated_extracted_bridge_pairs_and_uses_real_socket(self):
        probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
        root=self.folder/'project with no bridge source';project(root,port)
        pointer=self.folder/'machine/pairing.json';package.pair(root,pointer,confirmed=True)
        package.build('2025',self.folder/'portable.rbz');plugins=self.folder/'different drive equivalent/Plugins'
        with zipfile.ZipFile(self.folder/'portable.rbz') as archive:archive.extractall(plugins)
        self.assertFalse((root/'bridges').exists())
        result=self.folder/'runtime-result.json'
        stubs=self.folder/'sdk-stubs';stubs.mkdir();(stubs/'sketchup.rb').write_text('');(stubs/'extensions.rb').write_text('')
        source=f'''
require 'json'
$LOAD_PATH.unshift({json.dumps(str(stubs).replace(chr(92),'/'))},{json.dumps(str(plugins).replace(chr(92),'/'))})
class SketchupExtension
  attr_reader :path
  attr_accessor :description,:version,:creator
  def initialize(name,path);@path=path;end
end
module UI
  def self.start_timer(*args,&block); @callbacks||=[];@callbacks<<block; @callbacks.length; end
  def self.stop_timer(id); end
  class Menu
    def add_submenu(name);self;end
    def add_item(name,&block);end
  end
  def self.menu(name);Menu.new;end
end
module Sketchup
  class Model
    def guid; 'portable-model'; end
    def path; ''; end
    def title; 'Portable adapter SDK double'; end
    def modified?; false; end
    def active_path; nil; end
    def entities; []; end
  end
  def self.active_model; @model ||= Model.new; end
  def self.register_extension(extension,enabled);@registrations=(@registrations||0)+1;require extension.path if enabled;end
end
ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']={json.dumps(str(pointer).replace(chr(92),'/'))}
load {json.dumps(str(plugins/'archjia_bridge.rb').replace(chr(92),'/'))}
load {json.dumps(str(plugins/'archjia_bridge.rb').replace(chr(92),'/'))}
raise 'Repeated extension registration' unless Sketchup.instance_variable_get(:@registrations)==1
UI.instance_variable_get(:@callbacks).dup.each {{ |callback| callback.call }}
p=ArchJIA::SketchUpPairing;b=ArchJIA::SketchUpBridge
raise 'Pairing did not start extracted code' unless b.running?
raise 'Duplicate start not detected' unless p.start_if_paired['state']=='ALREADY_RUNNING'
queue=Queue.new
worker=Thread.new do
  socket=TCPSocket.new('127.0.0.1',{port})
  socket.write(JSON.generate({{'protocol'=>b::PROTOCOL,'request_id'=>'portable_request_000001','token'=>'ab'*32,'method'=>'get_document_info','params'=>{{}}}})+"\\n")
  queue << JSON.parse(socket.gets);socket.close
end
deadline=b.monotonic+5
while queue.empty? && b.monotonic<deadline;b.pump;sleep(0.01);end
raise 'No native protocol response' if queue.empty?
reply=queue.pop;worker.join
raise 'Wrong document read' unless reply['ok'] && reply['result']['title']=='Portable adapter SDK double'
b.stop
File.write({json.dumps(str(result).replace(chr(92),'/'))},JSON.generate({{'ok'=>true,'protocol'=>reply['protocol'],'document_read'=>true,'source_code_outside_project'=>true}}))
'''
        run_ruby(source,self.folder);report=json.loads(result.read_text());self.assertTrue(report['ok']);self.assertTrue(report['document_read'])
        self.assertFalse((root/'bridges').exists())

    def test_ruby_unpaired_and_invalid_pairing_do_not_start_listener(self):
        root=self.folder/'project';project(root);pointer=self.folder/'pairing.json';result=self.folder/'unpaired.json'
        source=f'''
load {json.dumps(str(ROOT/'bridges/sketchup/bridge.rb').replace(chr(92),'/'))}
load {json.dumps(str(ROOT/'bridges/sketchup/pairing.rb').replace(chr(92),'/'))}
ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']={json.dumps(str(pointer).replace(chr(92),'/'))}
raise 'Unexpected auto pairing' unless ArchJIA::SketchUpPairing.start_if_paired['state']=='UNPAIRED'
raise 'Unexpected listener' if ArchJIA::SketchUpBridge.running?
File.write(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'],JSON.generate({{'schema_version'=>'foreign'}}))
begin
  ArchJIA::SketchUpPairing.start_if_paired
  raise 'Foreign pairing was accepted'
rescue RuntimeError => error
  raise unless error.message.include?('Unsupported pairing schema')
end
File.write({json.dumps(str(result).replace(chr(92),'/'))},JSON.generate({{'ok'=>true,'listener_started'=>ArchJIA::SketchUpBridge.running?}}))
'''
        run_ruby(source,self.folder);self.assertFalse(json.loads(result.read_text())['listener_started'])

    def test_ruby_repair_keeps_running_session_and_refuses_stale_moved_config(self):
        probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
        first=self.folder/'first';second=self.folder/'second';project(first,port);project(second,port)
        pointer=self.folder/'machine/pair.json';package.pair(first,pointer,confirmed=True);result=self.folder/'repair-result.json'
        source=f'''
require 'json'
module UI
  def self.start_timer(*args,&block);1;end
  def self.stop_timer(id);end
end
load {json.dumps(str(ROOT/'bridges/sketchup/bridge.rb').replace(chr(92),'/'))}
load {json.dumps(str(ROOT/'bridges/sketchup/pairing.rb').replace(chr(92),'/'))}
ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']={json.dumps(str(pointer).replace(chr(92),'/'))}
p=ArchJIA::SketchUpPairing;b=ArchJIA::SketchUpBridge
raise 'Did not start' unless p.start_if_paired['state']=='STARTED'
before=b.configuration_path
state=p.pair_project({json.dumps(str(second).replace(chr(92),'/'))})
raise 'Changed a running pairing without restart' unless state['state']=='RESTART_REQUIRED' && b.running? && b.configuration_path==before
pair_before=File.binread(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'])
cfg_path={json.dumps(str(second/'state/native/bridge.json').replace(chr(92),'/'))}
cfg=JSON.parse(File.read(cfg_path));cfg['token_file']={json.dumps(str(first/'state/native/bridge-token').replace(chr(92),'/'))}
File.write(cfg_path,JSON.generate(cfg))
begin
 p.pair_project({json.dumps(str(second).replace(chr(92),'/'))})
 raise 'Stale moved config was accepted'
rescue RuntimeError => error
 raise unless error.message.include?('Moved configuration')
end
raise 'Refusal rewrote pairing' unless File.binread(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'])==pair_before
b.stop
File.write({json.dumps(str(result).replace(chr(92),'/'))},JSON.generate({{'ok'=>true,'session_preserved'=>true,'moved_config_rejected'=>true}}))
'''
        run_ruby(source,self.folder);self.assertTrue(json.loads(result.read_text())['session_preserved'])


if __name__=='__main__':unittest.main()
