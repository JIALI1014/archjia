"""Read-only CAD COM/install diagnosis. Never launches, registers or repairs CAD.

An accessible process, a valid CoreConsole and an installer are separate from
an authenticated current-document read. Repair recommendations are plans only.
"""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]
import cad_vendors
from core.native import NativeClient, NativeError


def server_executable(command):
    """Parse a LocalServer32 value as data; never execute its arguments."""
    if not isinstance(command, str) or '\x00' in command:
        return None
    quoted = re.match(r'^\s*"([^"\r\n]+\.exe)"(?:\s|$)', command, re.I)
    plain = re.match(r'^\s*([^"\r\n]+?\.exe)(?:\s|$)', command, re.I)
    match = quoted or plain
    return match.group(1) if match else None


def registrations():
    if os.name != 'nt':
        return []
    import winreg
    rows = []
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, '', 0, winreg.KEY_READ|view) as classes:
            for index in range(winreg.QueryInfoKey(classes)[0]):
                progid = winreg.EnumKey(classes, index)
                vendor = cad_vendors.vendor_for_progid(progid)
                if not vendor:
                    continue
                try:
                    with winreg.OpenKey(classes, progid+'\\CLSID') as key:
                        clsid = winreg.QueryValueEx(key, '')[0]
                    with winreg.OpenKey(classes, 'CLSID\\'+clsid+'\\LocalServer32') as key:
                        command = winreg.QueryValueEx(key, '')[0]
                except OSError:
                    command = None
                path = server_executable(command)
                rows.append({'vendor':vendor,'progid':progid,'registry_view':64 if view==winreg.KEY_WOW64_64KEY else 32,
                             'server_command':command,'server_path':path,
                             'server_exists':bool(path and Path(path).is_file())})
    return rows


def signature(path):
    path = Path(path).absolute()
    result = {'path':str(path),'exists':path.is_file(),'executed':False}
    if not path.is_file():
        return dict(result, status='FILE_MISSING')
    result.update(bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if os.name != 'nt':
        return dict(result,status='PLATFORM_UNSUPPORTED')
    # Encoded PowerShell source and literal quoting preserve spaces/Unicode.
    # It only reads file metadata/signature; no shell policy/registry is changed.
    literal="'"+str(path).replace("'","''")+"'"
    source="""[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding
$ErrorActionPreference='Stop'
$p=PATH_LITERAL
$s=Get-AuthenticodeSignature -LiteralPath $p
$v=(Get-Item -LiteralPath $p).VersionInfo
@{status=[string]$s.Status;signer=$s.SignerCertificate.Subject;file_version=$v.FileVersion;product=$v.ProductName} | ConvertTo-Json -Compress
""".replace('PATH_LITERAL', literal)
    shell=Path(os.environ.get('WINDIR','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        done=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-EncodedCommand',
                             base64.b64encode(source.encode('utf-16-le')).decode('ascii')],
                            capture_output=True,timeout=25,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if done.returncode:
            return dict(result,status='SIGNATURE_QUERY_FAILED')
        result.update(json.loads(done.stdout.decode('utf-8-sig')))
    except (OSError,ValueError,subprocess.TimeoutExpired):
        result['status']='SIGNATURE_QUERY_FAILED'
    return result


def com_document(client, timeout_seconds=30):
    result={'bridge_status':{'ok':False,'checked':False},'document_read':{'ok':False,'checked':False}}
    for key, method in [('bridge_status','bridge_status'),('document_read','get_document_info')]:
        try:
            result[key]=dict(client.call(method,{'timeout_seconds':timeout_seconds}),checked=True)
        except NativeError as error:
            result[key]={'ok':False,'checked':True,'code':error.code,'message':str(error)}
            break
    return result


def assess(registry, binaries, processes, probe):
    problems=[]
    for record in registry:
        # The worker is 64-bit Windows PowerShell. An absent 32-bit server is
        # recorded in inventory, but does not invalidate a 64-bit installation.
        if record.get('registry_view',64)!=64:
            continue
        if not record['server_exists']:
            problems.append({'code':'CAD_REGISTERED_SERVER_MISSING','progid':record['progid'],
                             'path':record.get('server_path'),
                             'action':'Restore registration using the matching vendor installer; this tool does not overwrite LocalServer32.'})
    for record in binaries:
        if record.get('status')!='Valid':
            problems.append({'code':'CAD_GUI_BINARY_NOT_VERIFIED','path':record['path'],
                             'signature_status':record.get('status'),
                             'action':'Restore the matching vendor-signed GUI installation. Do not copy a different product/version executable or use CoreConsole as COM proof.'})
    bridge=probe.get('bridge_status',{});document=probe.get('document_read',{})
    b=bridge.get('result',{});d=document.get('result',{})
    document_ready=bool(bridge.get('ok') and document.get('ok') and b.get('protocol')=='archjia.bridge/1'
        and type(d.get('process_id')) is int and d['process_id']>0
        and re.fullmatch(r'[0-9a-fA-F]{64}',d.get('document_key',''))
        and b.get('process_id')==d['process_id'] and b.get('document_key')==d['document_key'])
    live=next((p for p in processes if p.get('process_id')==d.get('process_id')),None)
    live_path=live.get('path') if live else None
    matched=next((p for p in binaries if live_path and str(p['path']).casefold()==str(live_path).casefold()),None)
    binary_verified=bool(matched and matched.get('status')=='Valid')
    if not document_ready:
        problems.append({'code':'CAD_COM_DOCUMENT_UNAVAILABLE','action':'Preserve open work; obtain a healthy running CAD session and readable intended document at compatible process permissions, then check again.'})
    elif d.get('mutation_ready') is not True:
        problems.append({'code':'CAD_DOCUMENT_NOT_WRITABLE','blockers':d.get('mutation_blockers',[]),
                         'action':'The document can be read but is not ready for basic native editing. Inspect read-only state and the required API capabilities.'})
    elif not binary_verified:
        problems.append({'code':'CAD_CONNECTED_BINARY_UNVERIFIED','process_id':d.get('process_id'),
                         'action':'Verify the executable belonging to the connected PID before interactive acceptance.'})
    return {'com_document_ready':document_ready,'connected_binary_signature_verified':binary_verified,
            'modeling_ready':document_ready and d.get('mutation_ready') is True and binary_verified,'problems':problems,
            'native_geometry_save_reopen_acceptance':False}


def collect(root=ROOT, executables=(), installer=None):
    from connect_hosts import discover, processes
    from windows_process_access import compare
    inventory=processes(['cad'])
    process_access=[compare(p['process_id']) for p in inventory]
    observed=discover(root,process_inventory=inventory,hosts=['cad'])['hosts']['cad']
    registered=registrations()
    candidates=[*map(str,executables),*[p['path'] for p in observed['executables']],
                *[r['server_path'] for r in registered if r.get('server_path')]]
    paths={}
    for value in candidates:
        path=Path(value).absolute()
        if cad_vendors.vendor_for_executable(path):paths.setdefault(str(path).casefold(),path)
    binaries=[dict(signature(p),vendor=cad_vendors.vendor_for_executable(p)) for p in paths.values()]
    probe=com_document(NativeClient(root,'cad'))
    return {'schema_version':'archjia-cad-interactive-diagnostic/1','checked_at':datetime.now(timezone.utc).isoformat(),
            'read_only':True,'application_started':False,'registry_changed':False,'license_settings_changed':False,
            'default_backend_changed':False,'processes':inventory,'process_access':process_access,'registration':registered,'gui_binaries':binaries,
            'com_probe':probe,**assess(registered,binaries,inventory,probe),
            'installer_candidate':signature(installer) if installer else None,
            'repair_plan':[
                'Save and safeguard all CAD/Tianzheng work before any vendor reinstall; unknown or inaccessible documents are preserved.',
                'Use the matching official installer to restore GUI files and registration together, retaining valid licensing and third-party plugin configuration.',
                'Reopen the repaired CAD normally. Do not elevate or change permissions blindly to conceal an access mismatch.',
                'Refresh COM status and intended document identity; only then use a separate test DWG for native geometry, dimensions, PDF, save and reopen acceptance.',
            ],
            'official_install_recovery':'https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/How-to-reinstall-or-repair-your-Autodesk-product.html',
            'scope':'No launch/repair/registration edits. File-engine readiness does not establish an interactive document. Valid installer signature alone does not verify its full payload or license.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--executable',type=Path,action='append',default=[])
    parser.add_argument('--installer',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if any(not p.is_absolute() for p in [*args.executable,*([args.installer] if args.installer else [])]):
        parser.error('Use absolute executable/installer paths')
    if args.output and (not args.output.is_absolute() or not args.output.parent.is_dir() or args.output.exists()):
        parser.error('--output must be a new absolute path with an existing parent')
    result=collect(args.root,args.executable,args.installer)
    if args.output:
        with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['modeling_ready'] else 2


if __name__=='__main__':raise SystemExit(main())
