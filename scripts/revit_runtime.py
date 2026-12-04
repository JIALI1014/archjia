"""Inspect installed Revit file metadata; never launch or load its application.

Runtime configuration is authoritative. Product-version fallback covers the
documented .NET 10 transition at 2025.5/2026.5 when runtimeconfig is absent.
"""
from __future__ import annotations
import ctypes,json,os,re
from pathlib import Path

SUPPORTED_YEARS=tuple(range(2018,2028))

def file_version(path):
    """Read VERSIONINFO resource bytes without loading executable/DLL code."""
    if os.name!='nt':return None
    from ctypes import wintypes
    api=ctypes.WinDLL('version',use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype=wintypes.DWORD
    api.GetFileVersionInfoW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID]
    api.VerQueryValueW.argtypes=[wintypes.LPCVOID,wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.UINT)]
    size=api.GetFileVersionInfoSizeW(str(path),None)
    if not size or size>16*1024*1024:return None
    buffer=ctypes.create_string_buffer(size);pointer=ctypes.c_void_p();length=wintypes.UINT()
    if not api.GetFileVersionInfoW(str(path),0,size,buffer):return None
    # ProductVersion may include a release label; fixed numeric metadata is
    # used so locale/marketing text cannot be confused with a year.
    if not api.VerQueryValueW(buffer,'\\',ctypes.byref(pointer),ctypes.byref(length)) or length.value<52:return None
    info=ctypes.cast(pointer,ctypes.POINTER(wintypes.DWORD))
    if info[0]!=0xFEEF04BD:return None
    return '.'.join(str(v) for v in (info[4]>>16,info[4]&0xffff,info[5]>>16,info[5]&0xffff))

def _parts(version):
    match=re.fullmatch(r'\s*(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?\s*',str(version))
    if not match:raise ValueError('REVIT_PRODUCT_VERSION_UNKNOWN: exact numeric product version is required')
    return tuple(int(x or 0) for x in match.groups())

def _year(version):
    major=_parts(version)[0];year=2000+major if 18<=major<=27 else major
    if year not in SUPPORTED_YEARS:raise ValueError('REVIT_VERSION_UNSUPPORTED: matching 2018..2027 content is required')
    return year

def runtime_profile(year,product_version,configuration=None):
    """Pure selection used by inspection/tests; explicit unknown config fails."""
    year=int(year);parts=_parts(product_version)
    if year!=_year(product_version):raise ValueError('REVIT_VERSION_CONFLICT: product version and selected year disagree')
    declared=set()
    if configuration is not None:
        options=configuration.get('runtimeOptions') if isinstance(configuration,dict) else None
        if not isinstance(options,dict):raise ValueError('REVIT_RUNTIME_CONFIG_INVALID: runtimeOptions is required')
        tfm=options.get('tfm')
        if tfm is not None:
            match=re.fullmatch(r'net(8|10)\.0(?:-windows(?:\d+(?:\.\d+)*)?)?',str(tfm))
            if not match:raise ValueError('REVIT_RUNTIME_UNSUPPORTED: unsupported target framework')
            declared.add('net'+match.group(1)+'.0')
        frameworks=options.get('frameworks',[])
        if not isinstance(frameworks,list):raise ValueError('REVIT_RUNTIME_CONFIG_INVALID: frameworks must be an array')
        if options.get('framework') is not None:frameworks=frameworks+[options['framework']]
        for framework in frameworks:
            if not isinstance(framework,dict):raise ValueError('REVIT_RUNTIME_CONFIG_INVALID: invalid framework entry')
            if framework.get('name') not in ('Microsoft.NETCore.App','Microsoft.WindowsDesktop.App'):continue
            version=framework.get('version');match=re.fullmatch(r'(8|10)\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?',str(version))
            if not match:raise ValueError('REVIT_RUNTIME_UNSUPPORTED: unsupported host framework version')
            declared.add('net'+match.group(1)+'.0')
        if len(declared)!=1:raise ValueError('REVIT_RUNTIME_CONFLICT: runtime configuration has no single supported host runtime')
        value=next(iter(declared))
        if year<=2024:raise ValueError('REVIT_RUNTIME_CONFLICT: Framework-era host declares a modern runtime')
        return value,'runtimeconfig'
    if year<2024:return 'netframework','product-version'
    if year==2024:return 'net48','product-version'
    minor=parts[1]
    return ('net10.0' if year==2027 or minor>=5 else 'net8.0'),'product-version'

def inspect_installation(executable,product_version=None,require_api=True):
    """Return a bounded status record, preserving unknown/inconsistent installs."""
    exe=Path(executable).resolve();record={'ok':False,'executable':str(exe),'application_started':False,'profile_changed':False,'live_connection_verified':False}
    try:
        if exe.name.casefold()!='revit.exe' or not exe.is_file():raise ValueError('REVIT_EXECUTABLE_MISSING: choose an existing full Revit executable')
        version=product_version if product_version is not None else file_version(exe)
        if version is None:raise ValueError('REVIT_PRODUCT_VERSION_UNKNOWN: executable VERSIONINFO is unavailable')
        year=_year(version);record.update(year=year,product_version=str(version))
        api_versions={}
        for name in ('RevitAPI.dll','RevitAPIUI.dll'):
            path=exe.parent/name
            if not path.is_file():
                if require_api:raise ValueError('REVIT_SDK_MISSING: full matching API/UI files are required; Revit LT is not selected')
                continue
            value=file_version(path);api_versions[name]=value
            if value is None:
                if require_api:raise ValueError('REVIT_SDK_METADATA_MISSING: cannot establish API/UI version')
            elif _year(value)!=year:raise ValueError('REVIT_SDK_VERSION_CONFLICT: API/UI major does not match the executable')
        record['api_versions']=api_versions
        path=exe.with_name('Revit.runtimeconfig.json');config=None
        if path.is_file():
            if path.stat().st_size>1024*1024:raise ValueError('REVIT_RUNTIME_CONFIG_INVALID: runtimeconfig exceeds 1 MiB')
            try:config=json.loads(path.read_text(encoding='utf-8-sig'))
            except (ValueError,UnicodeError) as error:raise ValueError('REVIT_RUNTIME_CONFIG_INVALID: unreadable runtimeconfig') from error
        runtime,source=runtime_profile(year,version,config)
        record.update(ok=True,runtime=runtime,runtime_source=source,runtimeconfig=str(path) if path.is_file() else None,api_metadata_verified=len(api_versions)==2 and all(api_versions.values()))
    except (OSError,ValueError) as error:
        message=str(error);record.update(code=message.split(':',1)[0],message=message)
    return record
