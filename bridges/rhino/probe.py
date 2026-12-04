#! python 3
# -*- coding: utf-8 -*-
"""Read engine/document identity only; never starts a bridge or edits a model."""
from __future__ import absolute_import
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
path = os.path.join(ROOT, 'bridges', 'rhino', 'bootstrap.py')
module = types.ModuleType('archjia_rhino_probe_helpers')
module.__file__ = path
with open(path, 'rb') as source:
    eval(compile(source.read().decode('utf-8-sig'), path, 'exec'), module.__dict__, module.__dict__)
result = module.runtime_info()
result.update(phase='ENGINE_PROBE', bridge_started=False, model_changed=False)
result['diagnostic_path'] = module.write_diagnostic(ROOT, 'engine', result)
print(result)
