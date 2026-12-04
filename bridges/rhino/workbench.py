# -*- coding: utf-8 -*-
"""Native Rhino local-edit workbench. No network model/API calls.

Whole, ordinary document objects only. Preview duplicates never enter ObjectTable.
All entrypoints run on Rhino's UI thread through the existing bridge or Eto UI.
"""
from __future__ import absolute_import
import hashlib
import json
import math
import os
import re
import uuid

_state = None
_panel = None
_canvas_panel = None
_canvas_view = None
_canvas_url = None
_preview = None
MAX_OBJECTS = 20000
MAX_SELECTED = 200
VERSION = '1.0-preview'
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _file_sha(path):
    with open(path, 'rb') as stream:
        return hashlib.sha256(stream.read()).hexdigest()


SOURCE_SHA256 = _file_sha(__file__)


def _maintenance_guard(root=None):
    root = os.path.abspath(root or _ROOT)
    if os.path.normcase(os.path.realpath(root)) != os.path.normcase(root):
        fail('WORKBENCH_LINKED_ROOT', 'Use an ordinary portable project path for native workbench writes.')
    if any(os.path.exists(os.path.join(root, name)) for name in ('managed-slot.json', 'managed-data.json')):
        fail('WORKBENCH_MANAGED_UNSUPPORTED', 'This workbench version supports portable projects; managed slots need a separate native acceptance.')
    if os.path.basename(os.path.dirname(root)).lower() == 'versions' and os.path.isfile(os.path.join(os.path.dirname(os.path.dirname(root)), 'managed.json')):
        fail('WORKBENCH_MANAGED_UNSUPPORTED', 'Native panel writes do not bypass the managed installation controller.')
    native = os.path.join(root, 'state', 'native')
    # Do not recreate, reinterpret or clear the existing migration proof. The
    # initial direct-panel route conservatively refuses any relocation marker.
    if any(os.path.lexists(os.path.join(native, name)) for name in ('relocation-gate.json', 'relocation-recovery.json')):
        fail('WORKBENCH_RELOCATION_UNSUPPORTED', 'Resolve the project relocation through its documented workflow. This initial direct-panel route does not clear or bypass migration evidence.')
    if _file_sha(__file__) != SOURCE_SHA256:
        fail('WORKBENCH_SOURCE_CHANGED', 'Workbench source changed after loading. Reload the native bridge before preparing another edit.')


def _write_readiness():
    try:
        _maintenance_guard()
        return {'allowed': True, 'mode': 'portable'}
    except Exception as error:
        return {'allowed': False, 'code': getattr(error, 'code', 'WORKBENCH_MAINTENANCE_ERROR'), 'reason': str(error)}


class WorkbenchError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


def fail(code, message):
    raise WorkbenchError(code, message)


def _sdk():
    import Rhino
    return Rhino


def _doc():
    doc = _sdk().RhinoDoc.ActiveDoc
    if doc is None:
        fail('DOCUMENT_REQUIRED', 'Open the intended Rhino document.')
    return doc


def _identity(doc):
    from python_transport import document_key
    return {'process_id': os.getpid(),
            'document_key': document_key((os.getpid(), int(doc.RuntimeSerialNumber), doc.Path or '')),
            'document_runtime_serial_number': int(doc.RuntimeSerialNumber), 'path': doc.Path or ''}


def _objects(doc):
    rows = [o for o in doc.Objects.GetObjectList(_sdk().DocObjects.ObjectType.AnyObject) if not o.IsDeleted]
    if len(rows) > MAX_OBJECTS:
        fail('MODEL_TOO_LARGE', 'Select a document with at most 20,000 active objects for this workbench version.')
    return rows


def _stamp(value):
    crc = getattr(value, 'DataCRC', None)
    if crc is not None:
        return int(crc(0))
    # ObjectAttributes inherits CommonObject but does not expose DataCRC in
    # RhinoCommon 8. Serialize its native archive (including user data) instead.
    serialize = getattr(value, 'ToJSON', None)
    if serialize is not None:
        options = _sdk().FileIO.SerializationOptions()
        options.WriteUserData = True
        encoded = serialize(options)
        if encoded:
            return 'archive-sha256:' + hashlib.sha256(encoded.encode('utf-8')).hexdigest()
    fail('FINGERPRINT_UNSUPPORTED', 'The native object does not expose DataCRC or archive serialization; no edits were made.')


def _selection_bounds(doc, originals):
    boxes = [row['geometry'].GetBoundingBox(True) for row in originals.values()]
    low = [min(getattr(b.Min, axis) for b in boxes) for axis in ('X', 'Y', 'Z')]
    high = [max(getattr(b.Max, axis) for b in boxes) for axis in ('X', 'Y', 'Z')]
    factor = _sdk().RhinoMath.UnitScale(doc.ModelUnitSystem, _sdk().UnitSystem.Millimeters)
    return {'min': [value * factor for value in low], 'max': [value * factor for value in high]}, [
        (high[i] - low[i]) * factor for i in range(3)]


def _snapshot(doc):
    rows = {}
    for obj in _objects(doc):
        rows[str(obj.Id)] = [_stamp(obj.Geometry), _stamp(obj.Attributes),
                             bool(obj.IsLocked), bool(obj.IsReference), bool(obj.IsHidden)]
    context = {'units': str(doc.ModelUnitSystem), 'tolerance': float(doc.ModelAbsoluteTolerance),
               'angle_tolerance': float(doc.ModelAngleToleranceRadians)}
    for name in ('Layers', 'Materials', 'Groups', 'InstanceDefinitions', 'Linetypes', 'HatchPatterns'):
        table = getattr(doc, name)
        entries = []
        for value in table:
            if getattr(value, 'IsDeleted', False):
                continue
            row = [str(getattr(value, 'Id', '')), _stamp(value)]
            if name == 'InstanceDefinitions':
                row.append(sorted((str(o.Id), _stamp(o.Geometry), _stamp(o.Attributes)) for o in value.GetObjects()))
            entries.append(row)
        context[name] = entries
    raw = json.dumps({'objects': rows, 'context': context}, sort_keys=True, separators=(',', ':'))
    return {'objects': rows, 'context': context, 'sha256': hashlib.sha256(raw.encode('utf-8')).hexdigest()}


def _copy_geometry(geometry):
    result = geometry.Duplicate()
    if result is None:
        fail('DUPLICATE_FAILED', 'Rhino could not duplicate the selected native geometry.')
    return result


def _dispose(value):
    try:
        value.Dispose()
    except Exception:
        pass


def _hide_preview():
    global _preview
    if _preview is not None:
        _preview.Enabled = False
        _preview = None


def _clear():
    global _state
    _hide_preview()
    if _state:
        for row in _state.get('originals', {}).values():
            _dispose(row['geometry']); _dispose(row['attributes'])
        for geometry in _state.get('preview_geometry', {}).values():
            _dispose(geometry)
    _state = None


def _bound(doc):
    if _state is None:
        fail('SCOPE_REQUIRED', 'Freeze the current object selection first.')
    if _identity(doc) != _state['identity']:
        fail('DOCUMENT_CHANGED', 'The current process, saved path or document changed. Freeze a new selection.')
    return _state


def _unchanged(doc):
    state = _bound(doc)
    if (state.get('last_result') or {}).get('outcome_requires_review'):
        fail('OUTCOME_REQUIRES_REVIEW', 'Inspect the previous incomplete recovery before freezing a new scope; this scope cannot be reused.')
    if _snapshot(doc)['sha256'] != state['baseline']['sha256']:
        fail('MODEL_CHANGED', 'Geometry, attributes or shared document tables changed after freezing. Inspect and freeze again.')
    return state


def freeze(doc):
    Rhino = _sdk()
    selected = list(doc.Objects.GetSelectedObjects(False, False))
    if not 1 <= len(selected) <= MAX_SELECTED:
        fail('SELECTION_REQUIRED', 'Select 1..200 complete ordinary curves, meshes, Breps or extrusions.')
    supported = (Rhino.Geometry.Curve, Rhino.Geometry.Mesh, Rhino.Geometry.Brep, Rhino.Geometry.Extrusion)
    for obj in selected:
        sub = obj.GetSelectedSubObjects()
        if sub is not None and len(sub):
            fail('SUBOBJECT_UNSUPPORTED', 'Select whole objects; Brep faces/edges are not supported in this version.')
        if obj.IsLocked or obj.IsReference or not isinstance(obj.Geometry, supported):
            fail('OBJECT_UNSUPPORTED', 'Blocks, locked/reference objects and nonordinary geometry are not supported.')
        if not obj.Geometry.IsValid:
            fail('INVALID_GEOMETRY', 'Repair invalid geometry before local editing.')
    baseline = _snapshot(doc)
    originals = {}
    try:
        for obj in selected:
            originals[str(obj.Id)] = {'id': obj.Id, 'geometry': _copy_geometry(obj.Geometry),
                                     'attributes': obj.Attributes.Duplicate()}
    except Exception:
        for row in originals.values():
            _dispose(row['geometry']); _dispose(row['attributes'])
        raise
    _clear()
    global _state
    bounds_mm, dimensions_mm = _selection_bounds(doc, originals)
    _state = {'scope_id': uuid.uuid4().hex, 'identity': _identity(doc), 'baseline': baseline,
              'originals': originals, 'plan': None, 'preview_geometry': {}, 'pending_request': None,
              'last_result': None, 'bounds_mm': bounds_mm, 'dimensions_mm': dimensions_mm}
    doc.Views.Redraw()
    return status(doc)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail('INVALID_CHANGES', 'Use finite numeric changes.')
    result = float(value)
    if math.isnan(result) or math.isinf(result):
        fail('INVALID_CHANGES', 'Use finite numeric changes.')
    return result


def _changes(value):
    if not isinstance(value, dict) or set(value) - set(('translation_mm', 'scale', 'rotation_z_deg', 'color')) or not value:
        fail('INVALID_CHANGES', 'Use translation_mm, scale, rotation_z_deg or object color only.')
    result = {}
    for name, default in (('translation_mm', [0, 0, 0]), ('scale', [1, 1, 1])):
        items = value.get(name, default)
        if not isinstance(items, (list, tuple)) or len(items) != 3:
            fail('INVALID_CHANGES', name + ' needs three numbers.')
        values = [_number(item) for item in items]
        if name == 'scale' and any(item < 0.01 or item > 10 for item in values):
            fail('INVALID_CHANGES', 'Scale factors must be 0.01..10.')
        if name == 'translation_mm' and any(abs(item) > 1000000 for item in values):
            fail('INVALID_CHANGES', 'Translation must be within one million millimetres.')
        result[name] = values
    result['rotation_z_deg'] = _number(value.get('rotation_z_deg', 0))
    if abs(result['rotation_z_deg']) > 3600:
        fail('INVALID_CHANGES', 'Rotation must be within +/-3600 degrees.')
    if 'color' in value:
        if not isinstance(value['color'], (type(''), type(u''))) or re.match(r'^#[0-9a-fA-F]{6}\Z', value['color']) is None:
            fail('INVALID_CHANGES', 'Use #RRGGBB object color.')
        result['color'] = value['color'].upper()
    return result


def _transform(doc, state, changes):
    Rhino = _sdk()
    boxes = [row['geometry'].GetBoundingBox(True) for row in state['originals'].values()]
    low = [min(getattr(b.Min, axis) for b in boxes) for axis in ('X', 'Y', 'Z')]
    high = [max(getattr(b.Max, axis) for b in boxes) for axis in ('X', 'Y', 'Z')]
    center = Rhino.Geometry.Point3d(*[(low[i] + high[i]) / 2.0 for i in range(3)])
    plane = Rhino.Geometry.Plane(center, Rhino.Geometry.Vector3d.ZAxis)
    scale = Rhino.Geometry.Transform.Scale(plane, *changes['scale'])
    rotate = Rhino.Geometry.Transform.Rotation(math.radians(changes['rotation_z_deg']), Rhino.Geometry.Vector3d.ZAxis, center)
    factor = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, doc.ModelUnitSystem)
    translate = Rhino.Geometry.Transform.Translation(*[item * factor for item in changes['translation_mm']])
    return translate * rotate * scale


def _show_preview(doc, geometries):
    Rhino = _sdk()
    import System.Drawing
    color = System.Drawing.Color.FromArgb(224, 192, 132)
    serial = int(doc.RuntimeSerialNumber)
    path = doc.Path or ''
    class PreviewConduit(Rhino.Display.DisplayConduit):
        def CalculateBoundingBox(self, event):
            if Rhino.RhinoDoc.ActiveDoc is None or int(Rhino.RhinoDoc.ActiveDoc.RuntimeSerialNumber) != serial or (Rhino.RhinoDoc.ActiveDoc.Path or '') != path:
                return
            for geometry in geometries:
                event.IncludeBoundingBox(geometry.GetBoundingBox(True))
        def PostDrawObjects(self, event):
            if Rhino.RhinoDoc.ActiveDoc is None or int(Rhino.RhinoDoc.ActiveDoc.RuntimeSerialNumber) != serial or (Rhino.RhinoDoc.ActiveDoc.Path or '') != path:
                return
            for geometry in geometries:
                if isinstance(geometry, Rhino.Geometry.Mesh):
                    event.Display.DrawMeshWires(geometry, color, 2)
                elif isinstance(geometry, Rhino.Geometry.Curve):
                    event.Display.DrawCurve(geometry, color, 2)
                elif isinstance(geometry, Rhino.Geometry.Extrusion):
                    brep = geometry.ToBrep()
                    try:
                        event.Display.DrawBrepWires(brep, color, 2)
                    finally:
                        _dispose(brep)
                else:
                    event.Display.DrawBrepWires(geometry, color, 2)
    global _preview
    _hide_preview()
    _preview = PreviewConduit(); _preview.Enabled = True


def preview(doc, params):
    state = _unchanged(doc)
    if params.get('scope_id') != state['scope_id']:
        fail('SCOPE_CHANGED', 'The requested selection scope is stale.')
    changes = _changes(params.get('changes'))
    transform = _transform(doc, state, changes)
    geometries = {}
    try:
        for key, row in state['originals'].items():
            geometry = _copy_geometry(row['geometry'])
            if not geometry.Transform(transform) or not geometry.IsValid:
                _dispose(geometry)
                fail('PREVIEW_INVALID', 'The requested change did not produce valid geometry.')
            geometries[key] = geometry
        _show_preview(doc, list(geometries.values()))
    except Exception:
        for geometry in geometries.values():
            _dispose(geometry)
        raise
    for old in state['preview_geometry'].values():
        _dispose(old)
    state['preview_geometry'] = geometries
    state['plan'] = {'plan_id': uuid.uuid4().hex, 'changes': changes, 'attempted': False, 'state': 'preview'}
    doc.Views.Redraw()
    return status(doc)


def _backup(doc):
    saved = {}
    try:
        for obj in _objects(doc):
            saved[str(obj.Id)] = {'id': obj.Id, 'object': obj, 'geometry': _copy_geometry(obj.Geometry),
                                  'attributes': obj.Attributes.Duplicate()}
        return saved
    except Exception:
        for row in saved.values():
            _dispose(row['geometry']); _dispose(row['attributes'])
        raise


def _restore(doc, saved, baseline):
    errors = []
    # This operation never adds objects. Synchronous host event additions are
    # removed on failed application; unknown failures remain explicit below.
    for obj in _objects(doc):
        if str(obj.Id) not in saved:
            try:
                if not doc.Objects.Delete(obj.Id, True):
                    errors.append('Could not remove newly added object ' + str(obj.Id))
            except Exception as error:
                errors.append(str(error))
    current = _snapshot(doc)
    for key, row in saved.items():
        if current['objects'].get(key) == baseline['objects'].get(key):
            continue
        try:
            obj = doc.Objects.FindId(row['id'])
            if obj is None:
                if not doc.Objects.Undelete(row['object']):
                    raise ValueError('Deleted original object could not be undeleted')
            if not doc.Objects.Replace(row['id'], row['geometry']):
                raise ValueError('Original geometry could not be restored')
            if not doc.Objects.ModifyAttributes(row['id'], row['attributes'], True):
                raise ValueError('Original attributes could not be restored')
        except Exception as error:
            errors.append(key + ': ' + str(error))
    if _snapshot(doc)['sha256'] != baseline['sha256']:
        errors.append('The complete pre-operation fingerprint was not restored')
    return errors


def apply(doc, params):
    _maintenance_guard()
    state = _unchanged(doc)
    plan = state.get('plan')
    if plan is None or params.get('plan_id') != plan['plan_id']:
        fail('PLAN_REQUIRED', 'Preview the intended local change first.')
    if plan['attempted']:
        fail('PLAN_ALREADY_ATTEMPTED', 'This plan was already attempted. Inspect the result; do not replay.')
    saved = _backup(doc)
    plan['attempted'] = True
    modified = bool(doc.Modified)
    record = 0
    record_open = False
    closure_uncertain = False
    try:
        record = doc.BeginUndoRecord('ArchJIA local workbench')
        if not record:
            fail('UNDO_RECORD_REQUIRED', 'Rhino could not begin a separate Undo record. No edit was submitted.')
        record_open = True
        expected_attributes = {}
        for key, row in state['originals'].items():
            if not doc.Objects.Replace(row['id'], state['preview_geometry'][key]):
                fail('REPLACE_FAILED', 'Rhino rejected the selected object replacement.')
            expected_attributes[key] = _stamp(row['attributes'])
            if 'color' in plan['changes']:
                import System.Drawing
                color = plan['changes']['color']; attrs = row['attributes'].Duplicate()
                try:
                    attrs.ObjectColor = System.Drawing.Color.FromArgb(int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))
                    attrs.ColorSource = _sdk().DocObjects.ObjectColorSource.ColorFromObject
                    if not doc.Objects.ModifyAttributes(row['id'], attrs, True):
                        fail('ATTRIBUTE_FAILED', 'Rhino rejected the selected object color.')
                    expected_attributes[key] = _stamp(attrs)
                finally:
                    _dispose(attrs)
        # EndUndoRecord can itself notify native observers. Final evidence is
        # collected after that notification rather than prematurely succeeding.
        record_open = False
        closure_uncertain = True
        ended = doc.EndUndoRecord(record)
        if ended is False:
            fail('UNDO_RECORD_END_FAILED', 'Rhino did not close the native Undo record.')
        closure_uncertain = False
        after = _snapshot(doc)
        selected = set(state['originals'])
        if after['context'] != state['baseline']['context'] or set(after['objects']) != set(state['baseline']['objects']):
            fail('OUTSIDE_SCOPE_CHANGED', 'Shared tables or the active object set changed during application.')
        for key, stamp in state['baseline']['objects'].items():
            if key not in selected and after['objects'].get(key) != stamp:
                fail('OUTSIDE_SCOPE_CHANGED', 'An object outside the frozen selection changed.')
        for key, geometry in state['preview_geometry'].items():
            if after['objects'][key][0] != _stamp(geometry):
                fail('NATIVE_READBACK_FAILED', 'Native geometry differs from the preview.')
            if after['objects'][key][1] != expected_attributes[key] or after['objects'][key][2:] != state['baseline']['objects'][key][2:]:
                fail('NATIVE_ATTRIBUTE_READBACK_FAILED', 'Native attributes differ from the permitted local edit.')
        plan['state'] = 'applied'
        state['last_result'] = {'ok': True, 'applied': True, 'plan_id': plan['plan_id'],
            'selected_ids': sorted(selected), 'outside_scope_unchanged': True,
            'before_sha256': state['baseline']['sha256'], 'after_sha256': after['sha256'],
            'undo_record': int(record), 'automatic_replay': False}
    except Exception as error:
        restore_errors = []
        recovery_record = 0
        try:
            if record:
                if not record_open and not closure_uncertain:
                    recovery_record = doc.BeginUndoRecord('ArchJIA failed local edit recovery')
                restore_errors = _restore(doc, saved, state['baseline'])
        except Exception as restore_error:
            restore_errors.append(str(restore_error))
        finally:
            try:
                if record_open:
                    record_open = False
                    if doc.EndUndoRecord(record) is False:
                        restore_errors.append('The original Undo record did not close')
                elif recovery_record:
                    if doc.EndUndoRecord(recovery_record) is False:
                        restore_errors.append('The recovery Undo record did not close')
            except Exception as restore_error:
                restore_errors.append('Undo completion: ' + str(restore_error))
        if closure_uncertain:
            restore_errors.append('The native Undo record closure has an uncertain outcome')
        try:
            if _snapshot(doc)['sha256'] != state['baseline']['sha256']:
                restore_errors.append('Final post-Undo recovery fingerprint differs from the original')
            elif not restore_errors:
                doc.Modified = modified
        except Exception as restore_error:
            restore_errors.append(str(restore_error))
        plan['state'] = 'failed' if not restore_errors else 'outcome_requires_review'
        state['last_result'] = {'ok': False, 'code': 'RECOVERY_INCOMPLETE' if restore_errors else getattr(error, 'code', 'LOCAL_EDIT_FAILED'),
            'error': str(error), 'restored': not restore_errors, 'recovery_errors': restore_errors,
            'outcome_requires_review': bool(restore_errors), 'automatic_replay': False, 'plan_id': plan['plan_id']}
    finally:
        if record_open:
            doc.EndUndoRecord(record)
        _hide_preview()
        for row in saved.values():
            _dispose(row['geometry']); _dispose(row['attributes'])
        doc.Views.Redraw()
    return dict(state['last_result'], workbench=status(doc))


def cancel(doc):
    state = _bound(doc)
    _hide_preview()
    for geometry in state['preview_geometry'].values():
        _dispose(geometry)
    state['preview_geometry'] = {}
    if state['plan'] is not None and not state['plan']['attempted']:
        state['plan']['state'] = 'cancelled'
    state['plan'] = None
    doc.Views.Redraw()
    return status(doc)


def submit(doc, prompt):
    state = _unchanged(doc)
    if not isinstance(prompt, (type(''), type(u''))) or not prompt.strip() or len(prompt) > 4000:
        fail('PROMPT_REQUIRED', 'Enter a request of at most 4,000 characters.')
    state['pending_request'] = {'request_id': uuid.uuid4().hex, 'scope_id': state['scope_id'], 'prompt': prompt.strip(),
        'delivery': 'local-inbox', 'automatically_sent_to_chat': False}
    return status(doc)


def status(doc):
    result = {'ok': True, 'application': 'rhino', 'identity': _identity(doc),
              'version': VERSION, 'source_sha256': SOURCE_SHA256, 'write_readiness': _write_readiness(),
              'preview_changes_model': False, 'object_color_only': True,
              'fingerprint_method': 'RhinoCommon DataCRC geometry/shared tables and native archive SHA256 attributes',
              'supported': 'Whole ordinary curves, meshes, Breps and extrusions; no blocks or subobjects.',
              'scope_id': None, 'plan_id': None, 'pending_request': None,
              'panel_open': _panel is not None, 'automatic_chat_delivery': False}
    if _state is not None:
        same = _identity(doc) == _state['identity']
        result.update(scope_id=_state['scope_id'], document_matches=same,
                      selected_ids=sorted(_state['originals']), baseline_sha256=_state['baseline']['sha256'],
                      bounds_mm=_state['bounds_mm'], dimensions_mm=_state['dimensions_mm'],
                      pending_request=_state['pending_request'], last_result=_state['last_result'])
        plan = _state['plan']
        if plan:
            result.update(plan_id=plan['plan_id'], plan_state=plan['state'], changes=plan['changes'],
                          plan_attempted=plan['attempted'])
    return result


def _panel_inputs(values):
    """Normalize the displayed controls through the same typed edit rules."""
    try:
        changes = {'translation_mm': [float(s.strip()) for s in values[0].split(',')],
                   'scale': [float(s.strip()) for s in values[1].split(',')],
                   'rotation_z_deg': float(values[2])}
        if values[3].strip():
            changes['color'] = values[3].strip()
    except (ValueError, TypeError, IndexError, AttributeError):
        fail('INVALID_CHANGES', 'Enter three comma-separated numbers for translation and scale, and one rotation angle.')
    return _changes(changes)


def _panel_apply(doc, values):
    # Eto callbacks are synchronous, but the controls can change after a
    # preview, or an external MCP client can prepare a different native plan.
    # Never accept a plan that differs from what this panel is showing.
    changes = _panel_inputs(values)
    state = _bound(doc)
    plan = state['plan']
    if plan is None or plan['state'] != 'preview' or plan['attempted']:
        fail('PANEL_PREVIEW_REQUIRED', 'Preview the current panel parameters before accepting.')
    if changes != plan['changes']:
        fail('PANEL_INPUT_CHANGED', 'Panel parameters differ from the native preview. Preview the current parameters again before accepting.')
    return apply(doc, {'plan_id': plan['plan_id']})


def _panel_geometry(area):
    """Keep the initial frame inside one monitor's logical working area."""
    values = [float(getattr(area, name)) for name in ('X', 'Y', 'Width', 'Height')]
    if any(math.isnan(value) or math.isinf(value) for value in values) or values[2] < 160 or values[3] < 180:
        fail('PANEL_SCREEN_UNAVAILABLE', 'A usable native display working area is required.')
    # Reserve room for the native title bar, frame, taskbar and outer margins.
    # A scroll container makes all controls available when the screen is short.
    return (int(math.floor(values[0])) + 24, int(math.floor(values[1])) + 24,
            min(440, int(math.floor(values[2])) - 64),
            min(690, int(math.floor(values[3])) - 96))


def open_panel(doc):
    global _panel
    if _panel is not None:
        _panel.BringToFront()
        return status(doc)
    import Eto.Forms as forms
    import Eto.Drawing as drawing
    Rhino = _sdk()
    form = forms.Form(); form.Title = u'ArchJIA · 三维局部编辑'
    form.Padding = drawing.Padding(18)
    form.BackgroundColor = drawing.Color.FromArgb(18, 18, 18)
    message = forms.TextArea(); message.ReadOnly = True; message.Height = 115
    message.Text = u'先在 Rhino 中选择完整构件，再冻结范围。其他构件变化会使预览失效。'
    prompt = forms.TextArea(); prompt.Height = 95
    prompt.Text = u'将我选中的构件……'
    entries = []
    for value in ('0, 0, 0', '1, 1, 1', '0', ''):
        box = forms.TextBox(); box.Text = value; entries.append(box)
    def current():
        active = Rhino.RhinoDoc.ActiveDoc
        if active is None or int(active.RuntimeSerialNumber) != int(doc.RuntimeSerialNumber):
            fail('DOCUMENT_CHANGED', 'Return to the document that owns this workbench panel.')
        return active
    def invoke(action):
        try:
            target = current()
            if action == 'freeze':
                response = freeze(target)
            elif action == 'preview':
                changes = _panel_inputs([entry.Text for entry in entries])
                response = preview(target, {'scope_id': status(target)['scope_id'], 'changes': changes})
            elif action == 'apply':
                response = _panel_apply(target, [entry.Text for entry in entries])
            elif action == 'cancel':
                response = cancel(target)
            elif action == 'submit':
                response = submit(target, prompt.Text)
            else:
                response = status(target)
            view = response.get('workbench', response)
            summary = [u'当前文档：' + str(target.Name or target.Path or u'未命名'),
                       u'冻结构件：' + str(len(view.get('selected_ids', [])))]
            phase = view.get('plan_state')
            if phase == 'preview': summary.append(u'预览已显示，正式模型尚未改动。')
            elif phase == 'applied': summary.append(u'局部修改已应用，范围外的对象检查通过。需要时使用 Rhino 原生撤销。')
            if action == 'submit': summary.append(u'要求已保存。请在 Codex 中说：读取 Rhino 工作台的要求，生成局部预览。')
            if response.get('ok') is False: summary.append(str(response.get('error', u'操作失败，请先检查结果。')))
            if not view.get('write_readiness', {}).get('allowed', True): summary.append(str(view['write_readiness']['reason']))
            message.Text = '\n\n'.join(summary)
        except Exception as error:
            message.Text = str(getattr(error, 'code', 'ERROR')) + ': ' + str(error)
    def button(title, action):
        item = forms.Button(); item.Text = title
        item.Click += lambda sender, event: invoke(action)
        return item
    layout = forms.DynamicLayout(); layout.Spacing = drawing.Size(8, 8)
    title = forms.Label(); title.Text = u'局部范围 → 预览 → 接受'
    title.TextColor = drawing.Color.FromArgb(221, 193, 139)
    layout.AddRow(title)
    # Keep one control per row: mixed spanning/sibling DynamicLayout cells can
    # otherwise retain a wide first column and clip native buttons on the right.
    layout.AddRow(button(u'冻结当前选择', 'freeze'))
    layout.AddRow(button(u'刷新状态', 'status'))
    layout.AddRow(prompt)
    layout.AddRow(button(u'保存要求，由 Codex 读取', 'submit'))
    for label, box in zip((u'平移 mm（X,Y,Z）', u'缩放（X,Y,Z）', u'Z轴旋转角度', u'对象颜色（可留空，不改共享材质）'), entries):
        text = forms.Label(); text.Text = label; text.TextColor = title.TextColor
        layout.AddRow(text); layout.AddRow(box)
    layout.AddRow(button(u'预览变化', 'preview'))
    layout.AddRow(button(u'接受并应用', 'apply'))
    layout.AddRow(button(u'取消预览', 'cancel'))
    layout.AddRow(message)
    footer = forms.Label(); footer.Text = u'本地收件箱不会自动发送到聊天。接受后可用 Rhino 自身撤销。'; footer.Wrap = forms.WrapMode.Word
    footer.TextColor = title.TextColor; layout.AddRow(footer)
    scroll = forms.Scrollable(); scroll.Content = layout
    scroll.ExpandContentWidth = True
    form.Content = scroll
    def closed(sender, event):
        global _panel
        _hide_preview()
        if _state is not None:
            for geometry in _state['preview_geometry'].values(): _dispose(geometry)
            _state['preview_geometry'] = {}
            if _state['plan'] is not None and not _state['plan']['attempted']:
                _state['plan'] = None
        _panel = None
    form.Closed += closed
    form.Owner = Rhino.UI.RhinoEtoApp.MainWindowForDocument(doc)
    screen = form.Owner.Screen if form.Owner is not None else forms.Screen.PrimaryScreen
    if screen is None:
        screen = forms.Screen.PrimaryScreen
    if screen is None:
        fail('PANEL_SCREEN_UNAVAILABLE', 'No native screen is available for this workbench.')
    x, y, width, height = _panel_geometry(screen.WorkingArea)
    form.ClientSize = drawing.Size(width, height)
    form.Location = drawing.Point(x, y)
    form.Show(); _panel = form
    return status(doc)


def canvas_url(value):
    match = re.match(r'\Ahttp://127\.0\.0\.1:([0-9]{4,5})/#token=([0-9a-f]{64})\Z', value) if isinstance(value, (type(''), type(u''))) else None
    if match is None or not 1024 <= int(match.group(1)) <= 65535:
        fail('CANVAS_URL_INVALID', 'Use the authenticated local ArchJIA canvas service.')
    return value


def open_design_canvas(doc, params):
    global _canvas_panel, _canvas_view, _canvas_url
    url = canvas_url(params.get('url'))
    import System
    import Eto.Forms as forms
    import Eto.Drawing as drawing
    Rhino = _sdk()
    if _canvas_panel is not None:
        if _canvas_url != url:
            _canvas_view.Url = System.Uri(url)
            _canvas_url = url
        _canvas_panel.BringToFront()
    else:
        form = forms.Form(); form.Title = u'ArchJIA · 设计画布'
        form.Owner = Rhino.UI.RhinoEtoApp.MainWindowForDocument(doc)
        screen = form.Owner.Screen if form.Owner is not None else forms.Screen.PrimaryScreen
        if screen is None: screen = forms.Screen.PrimaryScreen
        if screen is None: fail('PANEL_SCREEN_UNAVAILABLE', 'No native screen is available for this canvas.')
        area = screen.WorkingArea
        width = min(1180, max(300, int(area.Width) - 40))
        height = min(800, max(300, int(area.Height) - 70))
        form.ClientSize = drawing.Size(width, height)
        form.Location = drawing.Point(int(area.X) + max(0, (int(area.Width) - width) // 2), int(area.Y) + 20)
        browser = forms.WebView(); browser.Url = System.Uri(url)
        form.Content = browser
        def closed(sender, event):
            global _canvas_panel, _canvas_view, _canvas_url
            _canvas_panel = None; _canvas_view = None; _canvas_url = None
        form.Closed += closed
        _canvas_panel = form; _canvas_view = browser; _canvas_url = url
        try: form.Show()
        except Exception:
            _canvas_panel = None; _canvas_view = None; _canvas_url = None
            raise
    return {'ok': True, 'application': 'rhino', 'canvas_panel_open': True, 'window_kind': 'Eto WebView',
            'identity': _identity(doc), 'source_sha256': SOURCE_SHA256, 'model_geometry_changed': False}


def handle(method, params):
    doc = _doc()
    if method not in ('workbench_open', 'workbench_status', 'workbench_freeze', 'workbench_preview', 'workbench_apply', 'workbench_cancel', 'workbench_submit', 'workbench_canvas_open'):
        fail('METHOD_UNSUPPORTED', 'Unknown workbench method.')
    if method != 'workbench_status' and params.get('confirmed') is not True:
        fail('CONFIRMATION_REQUIRED', 'Confirm the requested workbench operation.')
    if method == 'workbench_canvas_open':
        return open_design_canvas(doc, params)
    if method == 'workbench_open':
        return open_panel(doc)
    if method == 'workbench_status':
        return status(doc)
    if method == 'workbench_freeze':
        return freeze(doc)
    if method == 'workbench_preview':
        return preview(doc, params)
    if method == 'workbench_apply':
        return apply(doc, params)
    if method == 'workbench_cancel':
        return cancel(doc)
    return submit(doc, params.get('prompt'))
