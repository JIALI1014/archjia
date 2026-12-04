#! python 2
# -*- coding: utf-8 -*-
"""Explicit read-only IronPython engine probe; does not start the bridge."""
from __future__ import absolute_import
import os
import types

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'probe.py')
module = types.ModuleType('archjia_rhino_readonly_probe')
module.__file__ = path
with open(path, 'rb') as source:
    eval(compile(source.read().decode('utf-8-sig'), path, 'exec'), module.__dict__, module.__dict__)
