"""Actual adapter window logic with isolated UI doubles; no live host edits."""
import json,sys,types,unittest
from unittest import mock
if __package__:
    from . import test_workbench_sketchup as su
    from . import test_workbench_rhino as rh
else:
    import test_workbench_sketchup as su
    import test_workbench_rhino as rh

URL='http://127.0.0.1:54321/#token='+'ab'*32
INVALID=[URL.replace('127.0.0.1','example.com'),URL.replace('http:','https:'),URL+'\n',URL+'&x=1',URL.replace(':54321/',':80/'),URL.replace('/#','/file#'),URL.replace('/#','/?x=1#'),'file:///C:/private.png']

class CanvasNativeTests(unittest.TestCase):
    def test_su_rejects_nonlocal_navigation_and_keeps_secret_out_of_reply(self):
        su.WorkbenchSketchUpTests().run_case(r'''
module UI
 class HtmlDialog
  STYLE_DIALOG=0
  attr_reader :url
  def initialize(**options);@visible=false;@options=options;end
  def visible?;@visible;end
  def set_on_closed(&b);@close=b;end
  def set_url(url);@url=url;end
  def show;@visible=true;end
  def bring_to_front;@front=true;end
 end
end
url='http://127.0.0.1:54321/#token='+'ab'*32
before=w.snapshot(m)
r=w.handle('workbench_canvas_open',{'url'=>url})
raise 'Not opened' unless r['canvas_panel_open'] && w.instance_variable_get(:@canvas_dialog).url==url
raise 'Secret returned' if JSON.generate(r).include?('token=') || JSON.generate(r).include?('ab'*32)
raise 'Model edited' unless w.snapshot(m)==before
bad=JSON.parse(INVALID_URLS)
bad.each do |value|
 begin;w.canvas_url!(value);raise 'Unsafe navigation accepted'
 rescue ArchJIA::SketchUpBridge::Fault => e;raise unless e.code=='CANVAS_URL_INVALID';end
end
'''.replace('INVALID_URLS',json.dumps(json.dumps(INVALID))))

    def test_rhino_url_allowlist_rejects_injection_and_remote_navigation(self):
        self.assertEqual(rh.w.canvas_url(URL),URL)
        for value in [None,1,*INVALID]:
            with self.subTest(value=value),self.assertRaises(rh.w.WorkbenchError):rh.w.canvas_url(value)

    def test_rhino_window_is_local_and_reply_has_no_token_or_model_change(self):
        class Event:
            def __iadd__(self,callback):self.callback=callback;return self
        class Form:
            def __init__(self):self.Closed=Event()
            def Show(self):self.shown=True
        class WebView:pass
        area=types.SimpleNamespace(X=-1280,Y=0,Width=1280,Height=720)
        owner=types.SimpleNamespace(Screen=types.SimpleNamespace(WorkingArea=area))
        sdk=types.SimpleNamespace(UI=types.SimpleNamespace(RhinoEtoApp=types.SimpleNamespace(MainWindowForDocument=lambda d:owner)))
        forms=types.ModuleType('Eto.Forms');forms.Form=Form;forms.WebView=WebView
        drawing=types.ModuleType('Eto.Drawing');drawing.Size=lambda w,h:(w,h);drawing.Point=lambda x,y:(x,y)
        eto=types.ModuleType('Eto');eto.Forms=forms;eto.Drawing=drawing
        system=types.ModuleType('System');system.Uri=lambda v:v
        doc=types.SimpleNamespace(RuntimeSerialNumber=99,Path='test.3dm')
        with mock.patch.dict(sys.modules,{'Eto':eto,'Eto.Forms':forms,'Eto.Drawing':drawing,'System':system}),mock.patch.object(rh.w,'_sdk',return_value=sdk),mock.patch.object(rh.w,'_canvas_panel',None),mock.patch.object(rh.w,'_canvas_view',None):
            result=rh.w.open_design_canvas(doc,{'url':URL})
            panel=rh.w._canvas_panel
            self.assertTrue(panel.shown);self.assertEqual(panel.Content.Url,URL)
            self.assertEqual(panel.Owner,owner);self.assertGreaterEqual(panel.Location[0],-1280)
            self.assertFalse(result['model_geometry_changed']);self.assertNotIn('token=',json.dumps(result))
            self.assertNotIn('ab'*32,json.dumps(result))

if __name__=='__main__':unittest.main()
