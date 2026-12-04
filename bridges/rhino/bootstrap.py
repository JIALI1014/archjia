# -*- coding: utf-8 -*-
"""Rhino-owned bridge loading and bounded diagnostics (Python 2.7 / 3)."""
from __future__ import absolute_import
import json
import os
import re
import sys
import types

KEY = 'ArchJIA.Native.Rhino'


def _text(value):
    try:
        return unicode(value)
    except NameError:
        return str(value)


def error_chain(error):
    """Expose managed inner causes, without serializing configuration/credentials."""
    result = []
    seen = set()
    while error is not None and len(result) < 8 and id(error) not in seen:
        seen.add(id(error))
        message = re.sub(r'\b[0-9a-fA-F]{64}\b', '[redacted-hex]', _text(error))[:2000]
        result.append({'type': type(error).__name__, 'message': message})
        inner = getattr(error, 'InnerException', None)
        if inner is None:
            inner = getattr(error, '__cause__', None)
        error = inner
    return result


def runtime_info():
    result = {'process_id': os.getpid(), 'python_version': sys.version,
              'python_implementation': getattr(sys, 'subversion', ('unknown',))[0]}
    try:
        import platform
        result['python_implementation'] = platform.python_implementation()
    except Exception:
        pass
    try:
        import System
        result['managed_runtime_version'] = str(System.Environment.Version)
    except Exception as error:
        result['managed_runtime_error'] = error_chain(error)
    try:
        import Rhino
        result['host_version'] = str(Rhino.RhinoApp.Version)
        doc = Rhino.RhinoDoc.ActiveDoc
        result['document_read'] = doc is not None
        if doc is not None:
            result['document'] = {'runtime_serial': int(doc.RuntimeSerialNumber),
                                  'path': doc.Path or '', 'title': doc.Name or '',
                                  'modified': bool(doc.Modified),
                                  'objects':sum(1 for obj in doc.Objects.GetObjectList(Rhino.DocObjects.ObjectType.AnyObject) if not obj.IsDeleted)}
    except Exception as error:
        result['host_error'] = error_chain(error)
    return result


def write_diagnostic(root, kind, data):
    """Only project-private state; diagnostics failure must not stop host cleanup."""
    folder = os.path.join(root, 'state', 'native', 'diagnostics')
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, 'rhino-' + kind + '-' + str(os.getpid()) + '.json')
    payload = json.dumps(data, ensure_ascii=True, indent=2).encode('utf-8')
    with open(path, 'wb') as stream:
        stream.write(payload)
    return path


def load(root, config_path=None, sticky=None):
    """Keep one listener per host process; never silently reuse another root."""
    root = os.path.realpath(root)
    config_path = os.path.realpath(config_path or os.path.join(root, 'state', 'native', 'bridge.json'))
    if sticky is None:
        import scriptcontext
        sticky = scriptcontext.sticky
    existing = sticky.get(KEY)
    if existing is not None and getattr(existing, '_server', None) is not None and existing._server.running:
        previous = getattr(existing, '_archjia_config_path', None)
        # Pre-bootstrap modules have no recorded path. Refuse rather than
        # stopping/replacing a listener that might belong to another project.
        if previous is None or os.path.normcase(previous) != os.path.normcase(config_path):
            raise RuntimeError('RHINO_BRIDGE_ROOT_CONFLICT: existing listener preserved; inspect its project before switching')
        return existing.start(config_path)
    path = os.path.join(root, 'bridges', 'rhino', 'bridge.py')
    module = types.ModuleType('archjia_rhino_bridge')
    module.__file__ = path
    result = None
    had_bytecode_setting = hasattr(sys, 'dont_write_bytecode')
    previous_bytecode_setting = getattr(sys, 'dont_write_bytecode', False)
    try:
        sys.dont_write_bytecode = True
        with open(path, 'rb') as source:
            code = compile(source.read().decode('utf-8-sig'), path, 'exec')
        eval(code, module.__dict__, module.__dict__)
        module._archjia_config_path = config_path
        result = module.start(config_path)
        sticky[KEY] = module
        sys.modules[module.__name__] = module
        diagnostic = dict(runtime_info(), phase='BRIDGE_STARTED',
                          listener_started=True, config_path=config_path)
        try:
            result['diagnostic_path'] = write_diagnostic(root, 'start', diagnostic)
        except Exception as error:
            result['diagnostic_error'] = error_chain(error)
        return result
    except BaseException as error:
        # A failed startup must leave neither a live socket with no UI pump
        # nor a partially initialized sticky module claiming readiness.
        try:
            if callable(getattr(module, 'stop', None)):
                module.stop()
        except BaseException:
            pass
        if sticky.get(KEY) is module:
            del sticky[KEY]
        diagnostic = dict(runtime_info(), phase='START_FAILED', listener_started=False,
                          config_path=config_path, errors=error_chain(error))
        try:
            write_diagnostic(root, 'start', diagnostic)
        except Exception:
            pass
        raise
    finally:
        if had_bytecode_setting:
            sys.dont_write_bytecode = previous_bytecode_setting
        else:
            del sys.dont_write_bytecode
