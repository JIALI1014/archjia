"""Exercise the actual bridge identity with isolated Ruby SDK lifecycle doubles."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from test_native_sketchup import run_ruby

PRELUDE=r'''
require 'json'
module Sketchup
  class IdentityModel
    include IsolatedModelObservers
    attr_accessor :path, :guid
    def initialize(path=''); @path=path; @guid='saved-revision-0'; @save_number=0; end
    def title; 'Identity SDK double'; end
    def modified?; false; end
    def active_path; nil; end
    def entities; []; end
    def save(path=@path)
      @path=path; @save_number+=1; @guid="saved-revision-#{@save_number}"
      (@isolated_observers||[]).dup.each do |observer|
        observer.onSaveModel(self) if observer.respond_to?(:onSaveModel)
        observer.onPostSaveModel(self) if observer.respond_to?(:onPostSaveModel)
      end
      true
    end
  end
end
b=ArchJIA::SketchUpBridge
def binding(bridge,model,key)
  bridge.assert_binding({'params'=>{'confirmed'=>true},'expected'=>{'process_id'=>Process.pid,'document_key'=>key}},model)
end
def must_reject_binding(bridge,model,key)
  begin
    binding(bridge,model,key)
  rescue ArchJIA::SketchUpBridge::Fault => error
    raise unless error.code=='DOCUMENT_CHANGED'
    return true
  end
  raise 'Stale or unrelated document binding was accepted'
end
'''


class SketchupDocumentIdentityTests(unittest.TestCase):
    def ruby(self,body):
        with tempfile.TemporaryDirectory(prefix='archjia-su-identity-') as directory:
            source='load '+json.dumps(str(ROOT/'bridges/sketchup/bridge.rb').replace('\\','/'))+'\n'+PRELUDE+'\n'+body
            run_ruby(source,Path(directory))

    def test_modified_saved_guid_is_revision_information_not_session_identity(self):
        self.ruby(r'''
m=Sketchup::IdentityModel.new('C:/project/current.skp')
first=b.document_info(m);m.save;after=b.document_info(m)
raise 'Saved revision GUID did not change in fixture' if first['model_guid']==after['model_guid']
raise 'Normal model Save invalidated its binding' unless first['document_key']==after['document_key']
binding(b,m,first['document_key'])
raise 'Missing identity contract version' unless after['document_key_scheme']=='archjia-sketchup-open-session/2'
''')

    def test_save_as_rekeys_and_returning_to_old_path_does_not_revive_old_key(self):
        self.ruby(r'''
m=Sketchup::IdentityModel.new('C:/project/a.skp');a=b.document_key(m)
m.save('C:/project/b.skp');different=b.document_key(m)
raise 'SaveAs failed to change document binding' if a==different
must_reject_binding(b,m,a)
# Both saves occur without a bridge query between them.
before=b.document_key(m);m.save('C:/project/c.skp');m.save('C:/project/b.skp')
raise 'Path roundtrip revived stale key' if before==b.document_key(m)
must_reject_binding(b,m,before)
''')

    def test_reopen_same_model_wrapper_and_same_path_invalidates_old_binding(self):
        self.ruby(r'''
m=Sketchup::IdentityModel.new('C:/project/current.skp');before=b.document_key(m)
observer=Sketchup.instance_variable_get(:@isolated_app_observers).first
raise 'Startup model notifications disabled' unless observer.expectsStartupModelNotifications
observer.onOpenModel(m)
raise 'Reopening same wrapper/path reused old session' if before==b.document_key(m)
must_reject_binding(b,m,before)
''')

    def test_new_model_event_rotates_even_if_sdk_reuses_wrapper_and_empty_path(self):
        self.ruby(r'''
m=Sketchup::IdentityModel.new;before=b.document_key(m)
Sketchup.instance_variable_get(:@isolated_app_observers).first.onNewModel(m)
raise 'New document reused prior blank document identity' if before==b.document_key(m)
must_reject_binding(b,m,before)
''')

    def test_unrelated_models_cannot_collide_even_with_equal_guids_paths_and_object_ids(self):
        self.ruby(r'''
first=Sketchup::IdentityModel.new('C:/project/shared.skp');other=Sketchup::IdentityModel.new(first.path)
first.define_singleton_method(:object_id){80};other.define_singleton_method(:object_id){80}
first_key=b.document_key(first);other_key=b.document_key(other)
raise 'Different model objects shared a session' if first_key==other_key
must_reject_binding(b,other,first_key)
# Activating an existing document is not a new/open event.
Sketchup.instance_variable_get(:@isolated_app_observers).first.onActivateModel(first)
raise 'Activation spuriously changed original document identity' unless first_key==b.document_key(first)
''')

    def test_path_normalization_and_observer_registration_are_stable(self):
        self.ruby(r'''
m=Sketchup::IdentityModel.new('C:/project/nested/../current.skp');before=b.document_key(m)
m.save('C:/project/current.skp')
raise 'Equivalent canonical path invalidated binding' unless before==b.document_key(m)
if RUBY_PLATFORM.match?(/mswin|mingw/i)
  m.save('c:\\PROJECT\\CURRENT.skp')
  raise 'Windows path case/slashes invalidated binding' unless before==b.document_key(m)
end
10.times{b.document_info(m)}
raise 'Duplicate global lifecycle observers' unless Sketchup.instance_variable_get(:@isolated_app_observers).length==1
raise 'Duplicate save observers' unless m.instance_variable_get(:@isolated_observers).length==1
b.stop
raise 'Stop retained a global observer' unless Sketchup.instance_variable_get(:@isolated_app_observers).empty?
raise 'Stop retained a model observer' unless m.instance_variable_get(:@isolated_observers).empty?
''')

    def test_fresh_process_has_a_distinct_binding_without_persisting_nonce(self):
        with tempfile.TemporaryDirectory(prefix='archjia-su-process-identity-') as directory:
            rows=[]
            for index in range(2):
                output=Path(directory)/('result-'+str(index)+'.json')
                source='load '+json.dumps(str(ROOT/'bridges/sketchup/bridge.rb').replace('\\','/'))+'\n'+PRELUDE
                source+='\nm=Sketchup::IdentityModel.new("C:/project/current.skp");m.define_singleton_method(:object_id){80}\n'
                source+='File.write('+json.dumps(str(output).replace('\\','/'))+',JSON.generate(b.document_info(m)))\n'
                run_ruby(source,Path(directory));rows.append(json.loads(output.read_text(encoding='utf-8')))
            self.assertNotEqual(rows[0]['process_id'],rows[1]['process_id'])
            self.assertNotEqual(rows[0]['document_key'],rows[1]['document_key'])
            self.assertNotIn('nonce',rows[0])


if __name__=='__main__':unittest.main()
