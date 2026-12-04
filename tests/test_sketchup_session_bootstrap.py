"""Exercise the real session entry with a real listener and no model SDK access."""
import json, os, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'tests')]
import build_sketchup_rbz as package
from test_native_sketchup import run_ruby
from test_portable_sketchup import project


class SketchUpSessionBootstrapTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory(prefix='archjia-session-');self.folder=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def test_repeated_entry_preserves_running_listener_and_request_history(self):
        import socket
        probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
        root=self.folder/'project';project(root,port);pointer=self.folder/'pairing.json';package.pair(root,pointer,confirmed=True)
        source=f'''
require 'json'
module UI
 def self.start_timer(*args,&block);@callbacks||=[];@callbacks<<block;@callbacks.length;end
 def self.stop_timer(id);end
end
module Sketchup
 def self.active_model;raise 'Bootstrap must never inspect or change geometry';end
end
ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']={json.dumps(str(pointer).replace(chr(92),'/'))}
entry={json.dumps(str(ROOT/'bridges/sketchup/start.rb').replace(chr(92),'/'))}
load entry;load entry
raise 'Duplicate pending start timer' unless UI.instance_variable_get(:@callbacks).length==1
UI.instance_variable_get(:@callbacks).first.call
b=ArchJIA::SketchUpBridge;s=ArchJIA::SketchUpSessionBootstrap
raise 'Listener did not start' unless b.running? && s.last_state['state']=='STARTED'
server=b.instance_variable_get(:@server);worker=b.instance_variable_get(:@acceptor);config=b.configuration_path
b.instance_variable_get(:@seen)['retained_request_000001']=true
load entry
UI.instance_variable_get(:@callbacks).last.call
raise 'Existing listener was reset' unless b.running? && b.instance_variable_get(:@server).equal?(server) && b.instance_variable_get(:@acceptor).equal?(worker)
raise 'Configuration was replaced' unless b.configuration_path==config
raise 'Request history lost' unless b.instance_variable_get(:@seen).key?('retained_request_000001')
raise 'Existing listener state inaccurate' unless s.last_state['state']=='ALREADY_RUNNING'
b.stop
File.write({json.dumps(str(self.folder/'result.json').replace(chr(92),'/'))},JSON.generate({{'ok'=>true,'model_accessed'=>false,'listener_preserved'=>true}}))
'''
        run_ruby(source,self.folder);self.assertTrue(json.loads((self.folder/'result.json').read_text())['listener_preserved'])

    def test_unpaired_and_invalid_pairing_preserve_geometry_and_configuration(self):
        pointer=self.folder/'missing-pairing.json'
        source=f'''
require 'json'
module UI
 def self.start_timer(*args,&block);@callback=block;1;end
 def self.stop_timer(id);end
end
module Sketchup
 def self.active_model;raise 'Bootstrap must never access geometry';end
end
ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']={json.dumps(str(pointer).replace(chr(92),'/'))}
entry={json.dumps(str(ROOT/'bridges/sketchup/start.rb').replace(chr(92),'/'))}
load entry;UI.instance_variable_get(:@callback).call
raise 'Unexpected listener' if ArchJIA::SketchUpBridge.running?
raise 'Unpaired state inaccurate' unless ArchJIA::SketchUpSessionBootstrap.last_state['state']=='UNPAIRED'
raise 'Unpaired bootstrap wrote a config' if File.exist?(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'])
File.write(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'],'{{"schema_version":"foreign"}}')
before=File.binread(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'])
load entry;UI.instance_variable_get(:@callback).call
state=ArchJIA::SketchUpSessionBootstrap.last_state
raise 'Invalid pairing falsely succeeded' unless state['state']=='FAILED' && state['message'].include?('Unsupported pairing schema')
raise 'Unexpected listener after failure' if ArchJIA::SketchUpBridge.running?
raise 'Existing config changed' unless before==File.binread(ENV['ARCHJIA_SKETCHUP_PAIRING_FILE'])
File.write({json.dumps(str(self.folder/'result.json').replace(chr(92),'/'))},JSON.generate({{'ok'=>true,'model_accessed'=>false,'config_preserved'=>true}}))
'''
        run_ruby(source,self.folder);self.assertTrue(json.loads((self.folder/'result.json').read_text())['config_preserved'])


if __name__=='__main__':unittest.main()
