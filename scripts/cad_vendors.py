"""Declarative CAD vendor discovery; never activate COM or launch a host."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]

def catalog(root=ROOT):
    data = json.loads((Path(root)/'core/cad-vendors.json').read_text(encoding='utf-8-sig'))
    if data.get('schema_version') != 'archjia-cad-vendors/1':
        raise ValueError('CAD_VENDOR_CATALOG_INVALID')
    return data['vendors']

def vendor_for_executable(path, vendors=None):
    name = str(path).replace('\\','/').rsplit('/',1)[-1].casefold()
    return next((v['id'] for v in (catalog() if vendors is None else vendors) if name in [x.casefold() for x in v['executables']]), None)

def vendor_for_display_name(name, vendors=None):
    return next((v['id'] for v in (catalog() if vendors is None else vendors) if any(x.casefold() in str(name).casefold() for x in v['display_names'])), None)

def vendor_for_progid(value, vendors=None):
    return next((v['id'] for v in (catalog() if vendors is None else vendors) if any(re.fullmatch(re.escape(prefix)+r'(?:\.\d+)*',value,re.I) for prefix in v['progid_prefixes'])), None)

def selection(config, root=ROOT):
    if not isinstance(config,dict):raise ValueError('CAD_SELECTION_INVALID: configuration must be an object')
    vendor = config.get('cad_vendor','auto')
    progid = config.get('cad_progid')
    # Auto without a ProgID needs no Python-side vendor table lookup. The
    # actual worker always validates its own root's catalog before attachment.
    vendors=catalog(root) if vendor!='auto' or progid is not None else []
    if vendor not in ['auto',*(v['id'] for v in vendors)]:
        raise ValueError('CAD_SELECTION_INVALID: unknown cad_vendor')
    result = {'vendor':vendor}
    pid = config.get('cad_process_id')
    if pid is not None:
        if type(pid) is not int or pid <= 0:
            raise ValueError('CAD_SELECTION_INVALID: cad_process_id must be a positive integer')
        result['process_id'] = pid
    if progid is not None:
        if not isinstance(progid,str) or vendor_for_progid(progid,vendors) is None:
            raise ValueError('CAD_SELECTION_INVALID: cad_progid is outside the vendor allowlist')
        if vendor != 'auto' and vendor_for_progid(progid,vendors) != vendor:
            raise ValueError('CAD_SELECTION_INVALID: cad_progid conflicts with cad_vendor')
        result['progid'] = progid
    return result
