"""Actual Ruby workbench behavior against an isolated, explicit SDK double.

These tests never load or edit a live SketchUp document.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
if __package__:
    from . import test_native_sketchup as ruby
else:
    import test_native_sketchup as ruby

ROOT=Path(__file__).resolve().parents[1]

SDK=r'''
require 'json'
module Geom
 class Point3d
  attr_reader :x,:y,:z
  def initialize(x=0,y=0,z=0);@x,@y,@z=x.to_f,y.to_f,z.to_f;end
  def to_a;[@x,@y,@z];end
  def transform(t);a=t.to_a;Point3d.new(a[0]*x+a[4]*y+a[8]*z+a[12],a[1]*x+a[5]*y+a[9]*z+a[13],a[2]*x+a[6]*y+a[10]*z+a[14]);end
 end
 class Transformation
  def initialize(a=nil);@a=a||[1.0,0,0,0,0,1.0,0,0,0,0,1.0,0,0,0,0,1.0];end
  def to_a;@a.dup;end
  def self.translation(v);a=new.to_a;a[12,3]=v;new(a);end
  def self.scaling(p,x,y,z);a=new.to_a;a[0]=x;a[5]=y;a[10]=z;a[12]=p.x*(1-x);a[13]=p.y*(1-y);a[14]=p.z*(1-z);new(a);end
  def self.rotation(p,axis,r);a=new.to_a;a[0]=Math.cos(r);a[1]=Math.sin(r);a[4]=-Math.sin(r);a[5]=Math.cos(r);a[12]=p.x-a[0]*p.x-a[4]*p.y;a[13]=p.y-a[1]*p.x-a[5]*p.y;new(a);end
  def *(other);b=other.to_a;c=Array.new(16,0.0);4.times{|col|4.times{|row|4.times{|k|c[col*4+row]+=@a[k*4+row]*b[col*4+k]}}};Transformation.new(c);end
 end
 class BoundingBox
  def initialize;@points=[];end
  def add(value);if value.is_a?(BoundingBox);@points.concat(value.points);elsif value.is_a?(Array);value.each{|v|add(v)};else;@points<<value;end;self;end
  def points;@points;end
  def valid?;!@points.empty?;end
  def min;Point3d.new(*3.times.map{|i|@points.map{|p|p.to_a[i]}.min});end
  def max;Point3d.new(*3.times.map{|i|@points.map{|p|p.to_a[i]}.max});end
  def center;Point3d.new(*3.times.map{|i|a=@points.map{|p|p.to_a[i]};(a.min+a.max)/2});end
 end
end
module Sketchup
 class Overlay
  attr_accessor :enabled
  def initialize(*a);@enabled=false;end
  def enabled?;@enabled;end
 end
 class Face;end
 class Layer
  def persistent_id;1;end
  def name;'Default';end
  def visible?;true;end
  def attribute_dictionaries;nil;end
 end
 class Material
  attr_reader :persistent_id,:name,:color
  def initialize(id,name);@persistent_id,@name=id,name;self.color='#888888';end
  def color=(value);@color=Color.new(value.is_a?(String) ? value.delete('#').scan(/../).map{|x|x.to_i(16)} : value);end
  def alpha;1.0;end
  def texture;nil;end
  def attribute_dictionaries;nil;end
 end
 class Color
  def initialize(value);@value=value;end
  def to_a;@value;end
 end
 class Vertex
  attr_reader :position
  def initialize(value);@position=value;end
 end
 class Materials < Array
  def add(name);m=Material.new(500+length,name);self<<m;m;end
 end
 class Edge
  attr_reader :start,:end
  def initialize(id,a,b);@id=id;@start=Vertex.new(a);@end=Vertex.new(b);end
  def persistent_id;@id;end
  def typename;'Edge';end
  def hidden?;false;end
  def layer;Layer.new;end
  def material;nil;end
  def attribute_dictionaries;nil;end
  def soft?;false;end
  def smooth?;false;end
 end
 class Definition
  attr_accessor :name,:entities
  def initialize;@name='Shared prototype';@entities=[Edge.new(10,Geom::Point3d.new,Geom::Point3d.new(10,10,5))];end
  def persistent_id;100;end
  def attribute_dictionaries;nil;end
 end
 class Group
  attr_accessor :name,:transformation,:material
  attr_reader :definition
  def initialize(id,definition,x);@id,@definition=id,definition;@name='Object '+id.to_s;@transformation=Geom::Transformation.translation([x,0,0]);end
  def persistent_id;@id;end
  def typename;'Group';end
  def valid?;true;end
  def locked?;false;end
  def hidden?;false;end
  def layer;Layer.new;end
  def attribute_dictionaries;nil;end
  def bounds;b=Geom::BoundingBox.new;definition.entities.each{|e|b.add(e.start.position.transform(transformation));b.add(e.end.position.transform(transformation))};b;end
  def transform!(t);@transformation=t*@transformation;if $mutate_peer;$mutate_peer.transformation=Geom::Transformation.translation([999,0,0]);end;end
 end
 class ComponentInstance < Group;def typename;'ComponentInstance';end;end
 class Overlays < Array
  def add(o);self<<o;true;end
  def remove(o);delete(o);true;end
 end
 class View
  def invalidate;end
 end
 class Model
  attr_accessor :entities,:definitions,:materials,:selection,:path
  attr_reader :commits,:aborts,:overlays
  def initialize
   d=Definition.new;@definitions=[d];@entities=[ComponentInstance.new(1,d,0),ComponentInstance.new(2,d,20)];@materials=Materials.new;@selection=[@entities[0]];@overlays=Overlays.new;@commits=@aborts=0;@path='test.skp';
  end
  def active_path;nil;end
  def options;{'UnitsOptions'=>{'LengthUnit'=>2}};end
  def layers;[Layer.new];end
  def attribute_dictionaries;nil;end
  def active_view;View.new;end
  def start_operation(*a);@backup=Marshal.dump([@entities,@definitions,@materials]);true;end
  def commit_operation;@commits+=1;$mutate_commit.name='changed by commit observer' if $mutate_commit;true;end
  def abort_operation;@entities,@definitions,@materials=Marshal.load(@backup);@selection=[@entities[0]];@aborts+=1;end
 end
 def self.active_model;@model;end
 def self.active_model=(value);@model=value;end
end
module ArchJIA
 module SketchUpBridge
  class Fault < StandardError
   attr_reader :code
   def initialize(code,message);@code=code;super(message);end
  end
  def self.document_key(model);Digest::SHA256.hexdigest(model.object_id.to_s+'|'+model.path);end
  def self.configuration_path;$test_config;end
 end
end
Sketchup.active_model=Sketchup::Model.new
'''


class WorkbenchSketchUpTests(unittest.TestCase):
    def run_case(self,body):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)/'project';(base/'state/native').mkdir(parents=True);(base/'config').mkdir()
            config=base/'state/native/bridge.json';config.write_text('{}')
            (base/'config/archjia.json').write_text('{"product":"ArchJIA"}')
            code=SDK+'\n$test_config='+json.dumps(config.as_posix())+';\nload '+json.dumps((ROOT/'bridges/sketchup/workbench.rb').as_posix())+'\nw=ArchJIA::LocalWorkbench;m=Sketchup.active_model;\n'+body
            ruby.run_ruby(code,Path(folder))

    def test_frozen_union_bounds_are_mm_and_do_not_follow_current_selection(self):
        self.run_case(r'''
m.selection=m.entities.dup;s=w.freeze_scope;scope=s['scope']
raise 'Wrong frozen union bounds' unless scope['bounds_mm']=={'min'=>[0.0,0.0,0.0],'max'=>[762.0,254.0,127.0]}
raise 'Wrong frozen dimensions' unless scope['dimensions_mm']==[762.0,254.0,127.0]
m.selection=[m.entities[0]];current=w.status
raise 'Scope followed live selection' unless current['scope']['bounds_mm']==scope['bounds_mm'] && current['scope']['dimensions_mm']==scope['dimensions_mm'] && current['scope']['count']==2
raise 'Live selection not reported' unless current['selection_count']==1
''')

    def test_preview_has_real_transformed_edges_and_no_model_edits(self):
        self.run_case(r'''
before=w.snapshot(m);s=w.freeze_scope;scope=s['scope']['scope_id'];r=w.preview({'scope_id'=>scope,'changes'=>{'translation_mm'=>[25.4,0,0]}})
raise 'Model changed during preview' unless w.snapshot(m)==before
raise 'No native overlay' unless m.overlays.length==1 && r['preview_visible']
raise 'No real edge preview' unless r['plan']['preview_edge_count']==1
point=m.overlays[0].instance_variable_get(:@points)[0];raise 'Incorrect mm conversion' unless (point.x-1).abs<1e-10
raise 'Operation used during preview' unless m.commits==0 && m.aborts==0
''')

    def test_apply_only_changes_selected_instance_and_is_not_replayed(self):
        self.run_case(r'''
s=w.freeze_scope;before=w.snapshot(m);scope=s['scope']['scope_id'];r=w.preview({'scope_id'=>scope,'changes'=>{'translation_mm'=>[25.4,0,0],'scale'=>[1.2,1,1],'color'=>'#D9B777'}})
id=r['plan']['plan_id'];result=w.apply({'plan_id'=>id});after=w.snapshot(m)
raise 'Shared definition changed' unless before['definitions']==after['definitions']
raise 'Protected instance changed' unless before['roots']['2']==after['roots']['2']
raise 'Target unchanged' if before['roots']['1']==after['roots']['1']
raise 'Missing verified result' unless result['protected_region_verified'] && m.commits==1 && m.overlays.empty?
begin;w.apply({'plan_id'=>id});raise 'Replayed plan';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='PLAN_ALREADY_ATTEMPTED';end
''')

    def test_edit_during_ai_wait_invalidates_frozen_scope_before_operation(self):
        self.run_case(r'''
s=w.freeze_scope;scope=s['scope']['scope_id'];r=w.preview({'scope_id'=>scope,'changes'=>{'translation_mm'=>[25.4,0,0]}})
m.entities[1].name='manual edit'
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Stale plan applied';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='MODEL_CHANGED';end
raise 'Native operation started for stale plan' unless m.commits==0 && m.aborts==0
''')

    def test_observer_side_effect_aborts_native_operation(self):
        self.run_case(r'''
s=w.freeze_scope;before=w.snapshot(m);r=w.preview({'scope_id'=>s['scope']['scope_id'],'changes'=>{'translation_mm'=>[25.4,0,0]}})
$mutate_peer=m.entities[1]
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Outside edit accepted';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='PROTECTED_REGION_CHANGED';end
raise 'Did not abort' unless m.aborts==1 && m.commits==0
raise 'Rollback differs' unless w.snapshot(m)==before
raise 'Recovery scope not blocked' unless w.status['scope']['requires_refreeze']
''')

    def test_submit_records_prompt_without_sending_or_mutating(self):
        self.run_case(r'''
s=w.freeze_scope;before=w.snapshot(m);r=w.handle('workbench_submit',{'scope_id'=>s['scope']['scope_id'],'prompt'=>'Modify only this balcony'})
raise 'Pretended to send chat' unless r['request_sent_to_chat']==false
raise 'No pending prompt' unless r['scope']['pending_request']['delivery']=='pending_external_client_read'
raise 'Prompt mutated model' unless before==w.snapshot(m)
w.handle('workbench_cancel');raise 'Cancellation modified model' unless before==w.snapshot(m)
''')

    def test_bare_geometry_and_changed_document_are_refused(self):
        self.run_case(r'''
m.selection=[m.definitions[0].entities[0]]
begin;w.freeze_scope;raise 'Accepted edge selection';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='WHOLE_OBJECTS_REQUIRED';end
m.selection=[m.entities[0]];s=w.freeze_scope;m.path='other.skp'
begin;w.preview({'scope_id'=>s['scope']['scope_id'],'changes'=>{'translation_mm'=>[1,0,0]}});raise 'Changed doc accepted';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='DOCUMENT_CHANGED';end
''')

    def test_commit_observer_changes_are_reported_uncertain_without_false_abort(self):
        self.run_case(r'''
s=w.freeze_scope;r=w.preview({'scope_id'=>s['scope']['scope_id'],'changes'=>{'translation_mm'=>[25.4,0,0]}})
$mutate_commit=m.entities[1]
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Commit observer edit reported success';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='COMMITTED_OUTCOME_REQUIRES_REVIEW';end
raise 'Pretended rollback' unless m.commits==1 && m.aborts==0
state=w.status;raise 'Missing uncertain plan status' unless state['plan']['state']=='committed_requires_review' && state['plan']['outcome_requires_review']
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Uncertain plan replayed';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='PLAN_ALREADY_ATTEMPTED';end
''')

    def test_native_panel_path_cannot_bypass_maintenance_barriers(self):
        self.run_case(r'''
root=File.expand_path('../..',File.dirname($test_config));s=w.freeze_scope;r=w.preview({'scope_id'=>s['scope']['scope_id'],'changes'=>{'translation_mm'=>[25.4,0,0]}})
File.write(File.join(root,'managed-slot.json'),'{}')
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Managed gate bypassed';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='MANAGED_WORKBENCH_NOT_SUPPORTED';end
File.delete(File.join(root,'managed-slot.json'));File.write(File.join(root,'state/native/relocation-gate.json'),'{}')
begin;w.apply({'plan_id'=>r['plan']['plan_id']});raise 'Migration gate bypassed';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='RELOCATION_WORKBENCH_NOT_SUPPORTED';end
raise 'Operation started despite gate' unless m.commits==0 && m.aborts==0
''')

    def test_untyped_or_nonfinite_changes_do_not_create_preview(self):
        self.run_case(r'''
s=w.freeze_scope
[{'arbitrary_script'=>'erase everything'}, {'scale'=>[-1,1,1]}, {'translation_mm'=>[Float::NAN,0,0]}, {'color'=>'javascript:bad'}].each do |change|
 begin;w.preview({'scope_id'=>s['scope']['scope_id'],'changes'=>change});raise 'Invalid operation accepted';rescue ArchJIA::SketchUpBridge::Fault=>e;raise unless e.code=='ARGUMENTS';end
end
raise 'Invalid previews touched model' unless m.commits==0 && m.overlays.empty?
''')


if __name__=='__main__':unittest.main()
