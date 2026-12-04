"""Execute the shipped panel JavaScript with delayed native callbacks.

The DOM double models disabled controls and native receipts, not SketchUp.
No live application or document is modified.
"""
import json
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
NODE = ROOT / "runtime/node/node.exe"
PANEL = ROOT / "assets/workbench/index.html"
HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const elements = {}, calls = [], timers = new Map();
let timerId = 0;
function element(id, value = '') {
  const listeners = {}, classes = new Set();
  return elements[id] = {
    id, value, checked: false, disabled: id === 'apply', textContent: '',
    classList: {add: name => classes.add(name), remove: name => classes.delete(name)},
    addEventListener(name, callback) {(listeners[name] ||= []).push(callback)},
    dispatch(name) {(listeners[name] || []).forEach(callback => callback())},
    getAttribute(name) {return this.attributes[name]}, attributes: {}, onclick: null
  };
}
['freeze', 'refresh', 'preview', 'apply', 'cancel', 'submit', 'scope', 'status', 'prompt'].forEach(id => element(id));
['tx', 'ty', 'tz', 'rz'].forEach(id => element(id, '0'));
['sx', 'sy', 'sz'].forEach(id => element(id, '1'));
element('useColor'); element('color', '#d4bd87');
const presets = ['move', 'scale', 'reset'].map(name => {
  const item = element('preset-' + name); item.attributes['data-preset'] = name; return item;
});
const controlIds = ['freeze','refresh','preview','apply','cancel','submit','prompt',
  'tx','ty','tz','sx','sy','sz','rz','useColor','color', ...presets.map(item => item.id)];
const controls = controlIds.map(id => elements[id]);
const window = {sketchup: {archjia_workbench_action: body => calls.push(JSON.parse(body))}};
const context = {
  window,
  document: {
    getElementById: id => elements[id],
    querySelectorAll: selector => selector === '[data-preset]' ? presets : controls
  },
  setTimeout(callback) {const id = ++timerId; timers.set(id, callback); return id},
  clearTimeout(id) {timers.delete(id)}
};
vm.runInNewContext(input.script, context, {filename: 'workbench-panel.js'});
function click(id) {if (!elements[id].disabled) elements[id].onclick()}
function forceClick(id) {elements[id].onclick()}
function receive(result) {return window.ArchJIAWorkbench.receive({ok: true, result})}
function previewState(id) {
  return {ok: true, source_current: true, scope_valid_for_document: true,
    scope: {scope_id: 'scope-1', requires_refreeze: false},
    plan: {plan_id: id, state: 'preview'}};
}
function frozen() {
  assert.equal(calls[0].action, 'status');
  assert.ok(controls.every(item => item.disabled), 'initial request did not lock controls');
  receive({ok: true, scope: null, plan: null});
  click('freeze');
  receive({ok: true, scope: {scope_id: 'scope-1'}, plan: null});
}
function preview(id = 'plan-1') {click('preview'); receive(previewState(id))}
function timeout() {
  const outstanding = Array.from(timers.entries());
  for (const [id, callback] of outstanding) {timers.delete(id); callback()}
}
eval(input.scenario);
"""


@unittest.skipUnless(NODE.is_file(), "The bundled Node runtime is required")
class WorkbenchPanelTests(unittest.TestCase):
    def run_js(self, scenario):
        html = PANEL.read_text(encoding="utf-8")
        script = re.search(r"<script>([\s\S]*?)</script>", html).group(1)
        result = subprocess.run(
            [str(NODE), "-e", HARNESS],
            input=json.dumps({"script": script, "scenario": scenario}),
            encoding="utf-8", capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_preview_in_flight_locks_fields_presets_and_native_operations(self):
        self.run_js(r"""
frozen(); click('preview');
assert.ok(controls.every(item => item.disabled), 'preview left editable controls');
const sent = calls.length;
for (const id of ['freeze','refresh','preview','apply','cancel','submit','preset-move']) forceClick(id);
assert.equal(calls.length, sent, 'second operation submitted while preview pending');
assert.equal(elements.tx.value, '0', 'preset changed the pending form');
receive(previewState('plan-1'));
assert.equal(elements.apply.disabled, false);
""")

    def test_late_preview_cannot_apply_form_changed_with_an_input_event(self):
        self.run_js(r"""
frozen(); click('preview');
// Even synthetic events from code/accessibility cannot revive stale preview A.
elements.tx.value = '900'; elements.tx.dispatch('input');
receive(previewState('plan-A'));
assert.equal(elements.apply.disabled, true, 'late preview enabled apply for changed form');
forceClick('apply');
assert.equal(calls.filter(item => item.action === 'apply').length, 0);
assert.match(elements.status.textContent, /参数已变化/);
click('refresh'); receive(previewState('plan-A'));
assert.equal(elements.apply.disabled, true, 'refresh revived stale preview A');
click('preview');
assert.equal(calls.at(-1).params.changes.translation_mm[0], 900);
receive(previewState('plan-B'));
assert.equal(elements.apply.disabled, false, 'fresh preview B was not accepted');
""")

    def test_late_preview_also_rejects_programmatic_change_without_an_event(self):
        self.run_js(r"""
frozen(); click('preview'); elements.sx.value = '2';
receive(previewState('plan-A'));
assert.equal(elements.apply.disabled, true);
forceClick('apply');
assert.equal(calls.filter(item => item.action === 'apply').length, 0);
""")

    def test_editing_a_ready_preview_cannot_revive_it_through_refresh(self):
        self.run_js(r"""
frozen(); preview('plan-A');
elements.tx.value = '120'; elements.tx.dispatch('input');
assert.equal(elements.apply.disabled, true);
click('refresh'); receive(previewState('plan-A'));
assert.equal(elements.apply.disabled, true, 'status revived preview invalidated by editing');
forceClick('apply');
assert.equal(calls.filter(item => item.action === 'apply').length, 0);
""")

    def test_apply_is_consumed_once_timeout_does_not_unlock_and_late_receipt_settles(self):
        self.run_js(r"""
frozen(); preview(); click('apply');
assert.equal(calls.filter(item => item.action === 'apply').length, 1);
assert.equal(elements.apply.disabled, true, 'apply did not consume local plan immediately');
forceClick('apply'); timeout();
assert.ok(controls.every(item => item.disabled), 'timeout unlocked uncertain native request');
assert.match(elements.status.textContent, /不要重复应用/);
for (const id of ['apply','refresh','preview','cancel','freeze']) forceClick(id);
assert.equal(calls.filter(item => item.action === 'apply').length, 1);
assert.equal(calls.at(-1).action, 'apply');
const applied = previewState('plan-1'); applied.plan.state = 'applied';
receive(applied);
assert.equal(elements.preview.disabled, false, 'real late receipt did not release controls');
assert.equal(elements.apply.disabled, true, 'applied plan remained actionable');
assert.equal(receive(previewState('plan-1')), false, 'duplicate receipt accepted without a request');
click('refresh'); receive(previewState('plan-1'));
assert.equal(elements.apply.disabled, true, 'refresh revived consumed plan');
forceClick('apply');
assert.equal(calls.filter(item => item.action === 'apply').length, 1);
""")

    def test_malformed_receipt_keeps_uncertain_apply_locked(self):
        self.run_js(r"""
frozen(); preview(); click('apply');
window.ArchJIAWorkbench.receive('not a JSON receipt');
assert.ok(controls.every(item => item.disabled));
forceClick('apply'); timeout();
assert.equal(calls.filter(item => item.action === 'apply').length, 1);
const applied = previewState('plan-1'); applied.plan.state = 'applied';
receive(applied); assert.equal(elements.apply.disabled, true);
""")


if __name__ == "__main__":
    unittest.main()
