import json,sys,tempfile,unittest
from unittest import mock
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'tests')]
from test_native_sketchup import run_ruby

class DefaultStartupTests(unittest.TestCase):
 def test_acceptance_selects_exact_host_profile_and_refuses_conflict(self):
  sys.path.insert(0,str(ROOT/'scripts'));import accept_sketchup_startup as acceptance,connect_hosts
  with mock.patch.object(connect_hosts,'executable_major',return_value=26):
   self.assertEqual(acceptance.profile_year('never executed'),2026)
   with self.assertRaisesRegex(ValueError,'conflict'):acceptance.profile_year('never executed',2025)
  with mock.patch.object(connect_hosts,'executable_major',return_value=None):
   with self.assertRaises(ValueError):acceptance.profile_year('never executed')
   self.assertEqual(acceptance.profile_year('never executed',2026),2026)
 def exercise(self,registered=False,missing=False):
  with tempfile.TemporaryDirectory(prefix='archjia-startup-') as folder:
   base=Path(folder);stubs=base/'stubs';stubs.mkdir()
   (stubs/'sketchup.rb').write_text('');(stubs/'extensions.rb').write_text('')
   loader=base/'archjia_bridge.rb';loader.write_text("$standard_loads=($standard_loads||0)+1\nmodule ArchJIA;PORTABLE_EXTENSION_REGISTERED=true;end\n")
   out=base/'result.json'
   source="require 'json'\n$LOAD_PATH.unshift("+json.dumps(str(stubs).replace('\\','/'))+")\nENV['LOCALAPPDATA']="+json.dumps(str(base/'local').replace('\\','/'))+"\n"
   source+="module UI;def self.start_timer(*args,&block);@calls||=[];@calls<<block;end;end\nmodule Sketchup;def self.find_support_file(*args);"+('nil' if missing else json.dumps(str(loader).replace('\\','/')))+";end;end\n"
   if registered:source+="module ArchJIA;PORTABLE_EXTENSION_REGISTERED=true;end\n"
   entry=json.dumps(str(ROOT/'bridges/sketchup/default_startup.rb').replace('\\','/'))
   source+="load "+entry+"\nload "+entry+"\ncallbacks=UI.instance_variable_get(:@calls);raise 'Duplicate schedule' unless callbacks.length==1\ncallbacks.first.call\n"
   source+="record=JSON.parse(File.read(Dir[File.join(ENV['LOCALAPPDATA'],'ArchJIA/diagnostics/*.json')].first))\nFile.write("+json.dumps(str(out).replace('\\','/'))+",JSON.generate({loads:$standard_loads||0,record:record}))\n"
   run_ruby(source,base);return json.loads(out.read_text(encoding='utf-8'))
 def test_skipped_native_scanner_recovers_only_standard_loader(self):
  r=self.exercise();self.assertEqual(r['loads'],1);self.assertEqual(r['record']['state'],'STANDARD_LOADER_RECOVERED');self.assertIs(r['record']['direct_main_load'],False)
 def test_registered_extension_is_preserved_including_disabled_registration(self):
  r=self.exercise(registered=True);self.assertEqual(r['loads'],0);self.assertEqual(r['record']['state'],'STANDARD_LOADER_ALREADY_REGISTERED')
 def test_unavailable_standard_loader_fails_without_loading_other_files(self):
  r=self.exercise(missing=True);self.assertEqual(r['loads'],0);self.assertEqual(r['record']['state'],'DEFAULT_START_FAILED')
if __name__=='__main__':unittest.main()
