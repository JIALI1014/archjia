#! python 2
# -*- coding: utf-8 -*-
"""Explicit legacy-engine option; never selected silently after a failed write."""
from __future__ import absolute_import
import os
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
path = os.path.join(ROOT, 'bridges', 'rhino', 'bootstrap.py')
module = types.ModuleType('archjia_rhino_bootstrap')
module.__file__ = path
with open(path, 'rb') as source:
    eval(compile(source.read().decode('utf-8-sig'), path, 'exec'), module.__dict__, module.__dict__)
print(module.load(ROOT))
